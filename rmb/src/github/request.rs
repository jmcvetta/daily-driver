use serde::Serialize;
use serde_json::Value;
use std::time::SystemTime;
use url::Url;

/// Verified access for one client. Credentials never form part of the disk key.
pub struct Access {
    pub(super) endpoint: Url,
    pub(super) identity: String,
    pub(super) scope: String,
    pub(super) token: String,
}

impl Access {
    /// Accept an API root (including any enterprise prefix); HTTP is loopback-only.
    pub fn new(root: &str, identity: String, scope: String, token: String) -> Result<Self, Gap> {
        let endpoint = Url::parse(root).map_err(|_| Gap::Invalid)?;
        if !(endpoint.scheme() == "https"
            || (endpoint.scheme() == "http" && endpoint.host_str() == Some("127.0.0.1")))
            || !endpoint.username().is_empty()
            || endpoint.password().is_some()
            || endpoint.query().is_some()
            || endpoint.fragment().is_some()
            || !endpoint.path().ends_with('/')
            || token.trim().is_empty()
        {
            return Err(Gap::Invalid);
        }
        Ok(Self {
            endpoint,
            identity,
            scope,
            token,
        })
    }

    pub(super) fn shareable(&self) -> bool {
        !self.identity.trim().is_empty() && !self.scope.trim().is_empty()
    }
}

/// The only REST projections eligible for persistence are Tip and Comments.
#[derive(Clone, Copy, PartialEq, Eq, Hash, Serialize)]
pub enum Projection {
    /// Return the branch's commit SHA.
    Tip,
    /// Return only comment IDs and modification times across all pages.
    Comments,
    /// Return JSON pages for validation by the requesting Examination, in memory only.
    Json,
}

/// Exact read identity within a client's fixed host and access context.
#[derive(Clone, PartialEq, Eq, Hash, Serialize)]
pub enum Request {
    /// Repository-relative REST route including all filters and pagination parameters.
    Get {
        repository: String,
        route: String,
        version: String,
        accept: String,
        projection: Projection,
    },
    /// A named GraphQL query. Pagination cursors belong in variables or query text.
    Graph {
        repository: String,
        operation: String,
        query: String,
        variables: Value,
    },
}

/// No current evidence is available. A limited request must wait until the given instant.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Gap {
    Invalid,
    Transport,
    Http(u16),
    Incomplete,
    Limited(SystemTime),
    Invalidated,
}
