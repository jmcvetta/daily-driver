use super::{Client, Gap, Observation, Projection, Request, cache};
use graphql_parser::query::{Definition, OperationDefinition, parse_query};
use serde_json::{Value, json};
use std::collections::HashSet;
use ureq::http::HeaderMap;
use url::Url;

impl Client {
    pub(super) fn fetch(&self, request: &Request, generation: u64) -> Result<Observation, Gap> {
        let root = &self.access.endpoint;
        match request {
            Request::Graph {
                operation,
                query,
                variables,
                ..
            } => {
                validate_query(operation, query, variables)?;
                let url = root.join("graphql").map_err(|_| Gap::Invalid)?;
                let reply = self.transport.send(&self.access, request, &url, None)?;
                let mut envelope = reply.body.ok_or(Gap::Incomplete)?;
                if envelope
                    .get("errors")
                    .is_some_and(|e| !e.as_array().is_some_and(Vec::is_empty))
                    || !envelope["data"].is_object()
                {
                    return Err(Gap::Incomplete);
                }
                Ok(Observation {
                    pages: [envelope["data"].take()].into(),
                    reusable: cache::reusable(&reply.headers),
                })
            }
            Request::Get {
                repository,
                route,
                projection,
                ..
            } => {
                let valid = |name: &str| {
                    !matches!(name, "" | "." | "..")
                        && name
                            .bytes()
                            .all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))
                };
                if !repository
                    .split_once('/')
                    .is_some_and(|(owner, repo)| valid(owner) && valid(repo))
                {
                    return Err(Gap::Invalid);
                }
                let base = root
                    .join(&format!("repos/{repository}/"))
                    .map_err(|_| Gap::Invalid)?;
                let url = base.join(route).map_err(|_| Gap::Invalid)?;
                if !url.as_str().starts_with(base.as_str()) || url.fragment().is_some() {
                    return Err(Gap::Invalid);
                }
                self.collection(request, *projection, url, generation)
            }
        }
    }

    fn collection(
        &self,
        request: &Request,
        projection: Projection,
        mut url: Url,
        generation: u64,
    ) -> Result<Observation, Gap> {
        let mut pages = Vec::new();
        let mut reusable = true;
        let mut seen = HashSet::new();
        let mut ids = HashSet::new();
        loop {
            if pages.len() >= 100 || !seen.insert(url.clone()) {
                return Err(Gap::Incomplete);
            }
            let Page { facts, next, share } =
                self.read_page(request, projection, &url, generation)?;
            reusable &= share;
            if projection == Projection::Comments {
                let rows = facts.as_array().ok_or(Gap::Incomplete)?;
                if (rows.is_empty() && (!pages.is_empty() || next.is_some()))
                    || rows
                        .iter()
                        .any(|row| !ids.insert(row["id"].as_u64().unwrap()))
                {
                    return Err(Gap::Incomplete);
                }
            }
            pages.push(facts);
            let Some(link) = next else { break };
            url = link;
        }
        Ok(Observation {
            pages: pages.into(),
            reusable,
        })
    }

    fn read_page(
        &self,
        request: &Request,
        projection: Projection,
        url: &Url,
        generation: u64,
    ) -> Result<Page, Gap> {
        let key = cache::key(&self.access, request, url.as_str());
        let saved = key
            .as_ref()
            .and_then(|key| self.cache.load(key))
            .filter(|e| {
                validate(projection, &e.facts)
                    && e.next.is_none_or(|n| page(url).checked_add(1) == Some(n))
            });
        let tag = saved.as_ref().map(|e| e.tag.as_str());
        let reply = self.revalidate(request, url, tag)?;
        let allowed = cache::storable(&reply.headers);
        let replaced = reply.body.is_some();
        let link = successor(url, &reply.headers)?;
        let (facts, next, validated) = if let Some(body) = reply.body {
            (project(projection, body)?, link, None)
        } else {
            // An unrelated Link does not establish that a saved later page vanished.
            let entry = saved.ok_or(Gap::Incomplete)?;
            let next = link.or_else(|| entry.next.map(|n| with_page(url, n)));
            (entry.facts, next, Some(entry.tag))
        };
        if projection == Projection::Tip && next.is_some() {
            return Err(Gap::Incomplete);
        }
        if let Some(key) = key {
            let writes = self.writes.lock().unwrap();
            if writes.generation != generation {
                return Err(Gap::Invalidated);
            }
            // A changed Link on 304 applies now, but must not overwrite a concurrent
            // replacement or retain the earlier pagination for a later validation.
            if replaced || !allowed || reply.headers.contains_key("link") {
                let canonical = next
                    .as_ref()
                    .is_none_or(|link| with_page(url, page(link)) == *link);
                let entry = cache::validator(&reply.headers)
                    .filter(|_| replaced && allowed && canonical)
                    .map(|s| (s, &facts, next.as_ref().map(page)));
                self.cache.replace(&key, entry, validated.as_deref());
            }
        }
        Ok(Page {
            facts,
            next,
            share: cache::reusable(&reply.headers),
        })
    }

    fn revalidate(
        &self,
        request: &Request,
        url: &Url,
        tag: Option<&str>,
    ) -> Result<super::transport::Reply, Gap> {
        let send = |tag| self.transport.send(&self.access, request, url, tag);
        let reply = send(tag)?;
        if reply.body.is_some()
            || (tag.is_some()
                && (!reply.headers.contains_key("etag") || cache::validator(&reply.headers) == tag))
        {
            return Ok(reply);
        }
        let retry = send(None)?;
        retry.body.is_some().then_some(retry).ok_or(Gap::Incomplete)
    }
}

struct Page {
    facts: Value,
    next: Option<Url>,
    share: bool,
}

fn validate_query(operation: &str, query: &str, variables: &Value) -> Result<(), Gap> {
    // Do not let a mutation enter the read path, even via a second operation.
    let doc = parse_query::<&str>(query).map_err(|_| Gap::Invalid)?;
    let mut named = false;
    for definition in doc.definitions {
        match definition {
            Definition::Operation(OperationDefinition::Query(q)) => {
                named |= q.name == Some(operation)
            }
            Definition::Fragment(_) => (),
            _ => return Err(Gap::Invalid),
        }
    }
    if !named || !variables.is_object() {
        return Err(Gap::Invalid);
    }
    Ok(())
}

fn project(projection: Projection, body: Value) -> Result<Value, Gap> {
    let facts = match projection {
        Projection::Tip => body["commit"]["sha"].clone(),
        Projection::Comments => Value::Array(
            body.as_array()
                .ok_or(Gap::Incomplete)?
                .iter()
                .map(|row| json!({"id":row["id"], "updated_at":row["updated_at"]}))
                .collect(),
        ),
        Projection::Json => body,
    };
    validate(projection, &facts)
        .then_some(facts)
        .ok_or(Gap::Incomplete)
}

fn validate(projection: Projection, facts: &Value) -> bool {
    match projection {
        Projection::Tip => facts
            .as_str()
            .is_some_and(|s| s.len() == 40 && s.bytes().all(|b| b.is_ascii_hexdigit())),
        Projection::Comments => facts.as_array().is_some_and(|rows| {
            rows.iter().all(|row| {
                row.as_object().is_some_and(|o| o.len() == 2)
                    && row["id"].as_u64().is_some_and(|id| id > 0)
                    && row["updated_at"].as_str().is_some_and(timestamp)
            })
        }),
        Projection::Json => facts.is_array() || facts.is_object(),
    }
}

fn timestamp(value: &str) -> bool {
    value.len() == 20
        && value
            .bytes()
            .zip(b"0000-00-00T00:00:00Z")
            .all(|(byte, &pattern)| {
                if pattern == b'0' {
                    byte.is_ascii_digit()
                } else {
                    byte == pattern
                }
            })
}

fn page(url: &Url) -> u32 {
    url.query_pairs()
        .find(|(k, _)| k == "page")
        .map_or(1, |(_, v)| v.parse().unwrap_or(0))
}

fn with_page(url: &Url, number: u32) -> Url {
    let mut next = url.clone();
    next.query_pairs_mut()
        .clear()
        .extend_pairs(url.query_pairs().filter(|(k, _)| k != "page"))
        .append_pair("page", &number.to_string());
    next
}

type Position<'a> = (std::borrow::Cow<'a, str>, std::borrow::Cow<'a, str>);

fn pagination(url: &Url) -> Result<Option<Position<'_>>, Gap> {
    let mut fields = url
        .query_pairs()
        .filter(|(key, _)| matches!(key.as_ref(), "page" | "before" | "after" | "cursor"));
    let position = fields.next();
    if fields.next().is_some() {
        return Err(Gap::Incomplete);
    }
    Ok(position)
}

fn advances<'a>(current: &Url, url: &'a Url) -> Option<std::borrow::Cow<'a, str>> {
    let previous = pagination(current).ok()?;
    let (key, value) = pagination(url).ok()??;
    if value.is_empty()
        || previous
            .as_ref()
            .is_some_and(|(k, v)| *k != key || *v == value)
    {
        return None;
    }
    if key == "page" && (page(current) == 0 || page(current).checked_add(1) != Some(page(url))) {
        return None;
    }
    Some(key)
}

fn valid_next(current: &Url, url: &Url) -> bool {
    let Some(position) = advances(current, url) else {
        return false;
    };
    let filter = |(key, _): &Position<'_>| *key != position;
    url.origin() == current.origin()
        && url.username().is_empty()
        && url.password().is_none()
        && url.fragment().is_none()
        && url.path() == current.path()
        && current
            .query_pairs()
            .filter(filter)
            .eq(url.query_pairs().filter(filter))
}

fn link_target(current: &Url, link: &parse_link_header::Link) -> Result<Url, Gap> {
    if link.param_values("rel").count() != 1 || link.rels().next().is_none() {
        return Err(Gap::Incomplete);
    }
    current.join(&link.raw_uri).map_err(|_| Gap::Incomplete)
}

fn successor(current: &Url, headers: &HeaderMap) -> Result<Option<Url>, Gap> {
    let mut next = None;
    let mut more = false;
    for header in headers.get_all("link") {
        let links = parse_link_header::parse(header.to_str().map_err(|_| Gap::Incomplete)?)
            .map_err(|_| Gap::Incomplete)?;
        for link in links {
            let url = link_target(current, &link)?;
            more |=
                link.rels().any(|r| r.eq_ignore_ascii_case("last")) && page(&url) > page(current);
            if !link.rels().any(|r| r.eq_ignore_ascii_case("next")) {
                continue;
            }
            if next.is_some() || !valid_next(current, &url) {
                return Err(Gap::Incomplete);
            }
            next = Some(url);
        }
    }
    if more && next.is_none() {
        return Err(Gap::Incomplete);
    }
    Ok(next)
}
