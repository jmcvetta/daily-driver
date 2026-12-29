use serde::Serialize;
use serde_json::Value;
use std::time::SystemTime;
use url::Url;

pub(super) const GITHUB_COM_API: &str = "https://api.github.com/";

/// Direct credentials or delegated reads through the local GitHub CLI.
pub struct Access {
    pub(super) endpoint: Url,
    pub(super) credentials: Credentials,
}

pub(super) enum Credentials {
    Direct { identity: String, scope: String, token: String },
    Delegated,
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
        Ok(Self { endpoint, credentials: Credentials::Direct { identity, scope, token } })
    }

    /// Delegate read-only access to the CLI for the standard GitHub.com root.
    pub fn delegated(root: &str) -> Result<Self, Gap> {
        if root != GITHUB_COM_API {
            return Err(Gap::Invalid);
        }
        Ok(Self { endpoint: Url::parse(root).map_err(|_| Gap::Invalid)?, credentials: Credentials::Delegated })
    }

    pub(super) fn shareable(&self) -> bool {
        matches!(&self.credentials, Credentials::Direct { identity, scope, .. }
            if !identity.trim().is_empty() && !scope.trim().is_empty())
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
    Denied,
    Timeout,
    Transport,
    Http(u16),
    Incomplete,
    Limited(SystemTime),
    Invalidated,
}
