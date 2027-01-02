mod ministration;
use rmb::epic::EpicSnapshot;
use rmb::examination::{
    BranchCurrencyFacts, BranchCurrencyQuery, CiAssessment, CiStatusQuery, NativePayload,
    PrFeedbackQuery, PrLifecycle, SubjectQuery, VariantFacts, examine_subject, numbered_pr, verify_tip,
};
use rmb::github::{Client, Reads};
use rmb::obligations::{
    Attention, Authority, Event, Failure, Inspection, Outcome, PrEvidence, Scope, Store,
    intonation::Ticket,
    schedule::{Consumer, Decision, Examination, Output},
};
use serde::Serialize;
use sha2::{Digest, Sha256};
use std::time::{SystemTime, UNIX_EPOCH};
use uuid::Uuid;

/// Epic and child coverage consumer for one shared native pass.
pub mod epic;

type EpicNoticePlan = (Uuid, u64, Vec<u64>, Vec<u64>, bool);

/// One live pass owns a shared set of reads, never a shared decision or authority.
pub(crate) struct Live<'a> {
    client: Option<&'a Client>,
    reads: Option<Reads<'a>>,
    pub(crate) gaps: usize,
    gap_details: Vec<String>,
    read_only_updates: Vec<String>,
    pub(crate) tickets: Vec<Ticket>,
    pub(crate) native: Option<NativePayload>,
    pub(crate) store: Option<Store<'a>>,
    pub(crate) epic_cache: std::collections::BTreeMap<String, EpicSnapshot>,
    pub(crate) epic_notice_plan: Option<EpicNoticePlan>,
    pub(crate) notices: Vec<rmb::obligations::Notice>,
    submitted: Option<Uuid>,
}

impl<'a> Live<'a> {
    pub(crate) fn new(client: Option<&'a Client>) -> Self {
        Self {
            client, reads: client.map(Client::considerance), gaps: 0, gap_details: Vec::new(),
            read_only_updates: Vec::new(),
            tickets: Vec::new(), native: None, store: None, epic_cache: Default::default(),
            epic_notice_plan: None, notices: Vec::new(), submitted: None,
        }
    }

    pub(crate) fn with_store(mut self, store: Store<'a>) -> Self {
        self.store = Some(store);
        self
    }

    pub(crate) fn with_native(mut self, native: NativePayload) -> Self {
        self.native = Some(native);
        self
    }

    pub(crate) fn notice(&self) -> Option<String> {
        let mut parts = Vec::new();
        if self.gaps > 0 {
            parts.push(format!("examination coverage unavailable for {} obligation(s): {}",
                self.gaps, self.gap_details.join("; ")));
        }
        if !self.read_only_updates.is_empty() {
            parts.push(format!("GitHub CLI access is read-only; branch updates unavailable for {}",
                self.read_only_updates.join(", ")));
        }
        (!parts.is_empty()).then(|| format!("Remembrancer: {}", parts.join("; ")))
    }

    fn inspect_pr(&self, work: &Inspection<'_>) -> Result<PrEvidence, Failure> {
        let (subject, number) = work.run.subject();
        let (host, repository) = subject.split_once('/').ok_or(Failure::Incomplete)?;
        let reads = self.reads.as_ref().ok_or(Failure::Denied)?;
        if !reads.serves(host) {
            return Err(Failure::Denied);
        }
        let pr = numbered_pr(reads, repository, number, work.responsibility == Scope::Currency)?;
        let source = pr.source_repository.as_ref().filter(|repo| repo.eq_ignore_ascii_case(repository))
            .map(|_| pr.source_branch.clone());
        let currency = if pr.state == PrLifecycle::Open && work.responsibility == Scope::Currency {
            let query = BranchCurrencyQuery { repository: repository.into(), number, revision: Some(work.record.revision) };
            Some(rmb::examination::update_currency(reads, &query, &pr)?)
        } else { None };
        let mut result = PrEvidence {
            state: pr.state, draft: pr.draft, head: pr.head_sha, base: pr.target_branch, source,
            currency, ci: None, ci_digest: None, feedback: None, unresolved_threads: None, matter: None,
        };
        if result.state == PrLifecycle::Open {
            let source = PullRequest { reads, repository, number, revision: work.record.revision, now: self.now() };
            source.inspect_open(work, &mut result)?;
        }
        let after = numbered_pr(reads, repository, number, true)?;
        if after.state != result.state || after.head_sha != result.head || after.target_branch != result.base
            || after.draft != result.draft || after.source_branch != pr.source_branch
            || after.source_repository != pr.source_repository {
            return Err(Failure::Incomplete);
        }
        if let Some(currency) = &result.currency {
            if work.responsibility == Scope::Currency && (pr.mergeable != after.mergeable
                || after.mergeable != Some(!currency.merge_conflict)) {
                return Err(Failure::Incomplete);
            }
            verify_tip(reads, repository, &result.base, &currency.base_tip)?;
        }
        Ok(result)
    }

    fn gap(&self, failure: Failure) -> Event {
        let until = self.client.and_then(Client::retry_at)
            .and_then(|t| t.duration_since(UNIX_EPOCH).ok());
        match until {
            Some(delay) => Event::ReadLimited(delay.as_nanos().div_ceil(1_000_000) as u64),
            None => Event::Failed(failure),
        }
    }

    fn gap_detail(&self, work: &Inspection<'_>, reason: &Failure) -> &'static str {
        if *reason == Failure::Incomplete && self.capacity_gap(work) {
            " (native worker capacity unavailable)"
        } else if *reason == Failure::Denied && self.client.is_none() {
            " (GitHub access unavailable)"
        } else if *reason == Failure::Denied {
            " (GitHub access denied)"
        } else {
            ""
        }
    }
}

struct PullRequest<'a> {
    reads: &'a Reads<'a>,
    repository: &'a str,
    number: u64,
    revision: u64,
    now: u64,
}

impl PullRequest<'_> {
    fn inspect_open(&self, work: &Inspection<'_>, result: &mut PrEvidence) -> Result<(), Failure> {
        let currency = match result.currency.take() {
            Some(facts) => facts,
            None => self.currency()?,
        };
        if currency.head_sha != result.head || currency.base_ref != result.base {
            return Err(Failure::Incomplete);
        }
        result.currency = Some(currency);
        if matches!(work.responsibility, Scope::Ci | Scope::Landing) || work.run.standalone_review() {
            self.ci(result, &work.record.required_workflows)?;
        }
        if matches!(work.responsibility, Scope::Review | Scope::Landing) {
            self.feedback(result)?;
        }
        Ok(())
    }

    fn facts(&self, query: SubjectQuery) -> Result<VariantFacts, Failure> {
        let result = examine_subject(self.reads, &query, &NativePayload::default(), self.now);
        if !result.covers(Some(self.revision), None, None) {
            return Err(Failure::Incomplete);
        }
        match result.facts {
            Some(facts) => Ok(facts),
            None => match result.obligation_event() {
                Event::Failed(reason) => Err(reason),
                _ => Err(Failure::Incomplete),
            },
        }
    }

    fn currency(&self) -> Result<BranchCurrencyFacts, Failure> {
        let query = SubjectQuery::BranchCurrency(BranchCurrencyQuery {
            repository: self.repository.into(), number: self.number, revision: Some(self.revision),
        });
        match self.facts(query)? {
            VariantFacts::BranchCurrency(facts) => Ok(facts),
            _ => Err(Failure::Incomplete),
        }
    }

    fn ci(&self, result: &mut PrEvidence, required: &[String]) -> Result<(), Failure> {
        let query = SubjectQuery::CiStatus(CiStatusQuery {
            repository: self.repository.into(), head_sha: result.head.clone(),
            required_workflows: required.to_vec(), revision: Some(self.revision),
        });
        let VariantFacts::CiStatus(facts) = self.facts(query)? else { return Err(Failure::Incomplete) };
        if facts.head_sha != result.head {
            return Err(Failure::Incomplete);
        }
        result.ci = Some(facts.assessment);
        if !facts.failures.is_empty() {
            let mut failures: Vec<_> = facts.failures.iter().map(fingerprint).collect();
            failures.sort_unstable();
            result.ci_digest = Some(fingerprint(&failures));
        }
        Ok(())
    }

    fn feedback(&self, result: &mut PrEvidence) -> Result<(), Failure> {
        let query = SubjectQuery::PrFeedback(PrFeedbackQuery {
            repository: self.repository.into(), number: self.number, revision: Some(self.revision),
        });
        let VariantFacts::PrFeedback(facts) = self.facts(query)? else { return Err(Failure::Incomplete) };
        result.feedback = Some(fingerprint(&facts));
        result.unresolved_threads = Some(facts.unresolved_threads.len());
        Ok(())
    }
}

fn fingerprint(value: &impl Serialize) -> Uuid {
    struct Sink(Sha256);
    impl std::io::Write for Sink {
        fn write(&mut self, data: &[u8]) -> std::io::Result<usize> {
            self.0.update(data);
            Ok(data.len())
        }
        fn flush(&mut self) -> std::io::Result<()> { Ok(()) }
    }
    let mut digest = Sink(Sha256::new());
    serde_json::to_writer(&mut digest, value).expect("serializable typed evidence");
    Uuid::from_slice(&digest.0.finalize()[..16]).unwrap()
}

fn attention(work: &Inspection<'_>, facts: &PrEvidence) -> Option<Attention> {
    let currency = facts.currency.as_ref()?;
    match work.responsibility {
        Scope::Currency if currency.includes_base => None,
        Scope::Currency if currency.merge_conflict => Some(Attention::Conflict),
        Scope::Currency if !currency.includes_base => Some(Attention::Behind),
        Scope::Ci | Scope::Review if facts.ci == Some(CiAssessment::Failing) => Some(Attention::CiFailure),
        Scope::Review if review_due(work, facts) => Some(Attention::Review),
        _ => None,
    }
}

fn review_due(work: &Inspection<'_>, facts: &PrEvidence) -> bool {
    if facts.unresolved_threads.is_some_and(|n| n > 0) {
        return true;
    }
    work.record.last_pr.as_ref().is_some_and(|prior| {
        prior.feedback != facts.feedback || prior.base != facts.base
            || (prior.head != facts.head && work.record.maintenance_head.as_deref() != Some(&facts.head))
            || (prior.matter.is_some() && prior.ci != Some(CiAssessment::Failing))
    })
}

fn examined(work: &Inspection<'_>, mut facts: PrEvidence) -> (Event, bool) {
    let prior = work.record.last_pr.as_deref();
    let reason = attention(work, &facts);
    facts.matter = reason.as_ref().map(|why| {
        let same = prior.filter(|old| old.head == facts.head && match why {
            Attention::CiFailure => old.ci == facts.ci && old.ci_digest == facts.ci_digest,
            Attention::Review => old.feedback == facts.feedback && old.base == facts.base && old.ci != Some(CiAssessment::Failing),
            _ => old.currency == facts.currency,
        });
        same.and_then(|old| old.matter).unwrap_or_else(|| fingerprint(&(work.run, work.responsibility, work.record.revision, why)))
    });
    let changed = prior != Some(&facts);
    (Event::PullRequest(Box::new(facts), reason), changed)
}

impl Consumer for Live<'_> {
    fn now(&self) -> u64 {
        SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_millis() as u64
    }

    fn examine(&mut self, work: &Inspection<'_>) -> Examination {
        if let Some(request) = work.unresolved {
            return self.reconcile_update(work, request);
        }
        match work.responsibility {
            Scope::Epic => return self.examine_epic(work),
            Scope::Child => return self.examine_child(work),
            _ => {}
        }
        let (evidence, changed) = if work.run.is_pr() {
            match self.inspect_pr(work) {
                Ok(facts) => examined(work, facts),
                Err(error) => (self.gap(error), false),
            }
        } else {
            (Event::Failed(Failure::Incomplete), false)
        };
        Examination { evidence, changed, earlier: None, reconciled: None }
    }

    fn decide(&mut self, work: &Inspection<'_>) -> Decision {
        match work.responsibility {
            Scope::Epic => return self.decide_epic(work),
            Scope::Child => return Decision::Wait,
            _ => {}
        }
        if let Some(decision) = self.currency_decision(work) {
            return decision;
        }
        match work.record.last_pr.as_ref().and_then(|facts| facts.matter) {
            Some(id) if work.unresolved.is_none() => Decision::Emit(Output::Remembrance(id)),
            _ => Decision::Wait,
        }
    }

    fn update(&mut self, work: &Inspection<'_>, request: Uuid) -> Outcome {
        self.submit_update(work, request)
    }

    fn emit(&mut self, work: &Inspection<'_>, output: Output) {
        match output {
            Output::Remembrance(id) => {
                if work.responsibility == Scope::Epic
                    && let Some(store) = &self.store
                    && let Some(plan) = self.epic_notice_plan.take().filter(|p| p.0 == id)
                {
                    let quiet = serde_json::to_string(work.run).ok()
                        .and_then(|key| self.epic_cache.get(&key))
                        .into_iter().flat_map(|snapshot| &snapshot.coverage)
                        .filter_map(|child| child.quiet_since.map(|last| (child.number, last)))
                        .collect();
                    let _ = store.commit_epic_notice(work.run, plan, quiet);
                }
                if work.responsibility == Scope::Currency && work.record.authority == Authority::CleanBranchUpdate
                    && work.record.attention == Some(Attention::Behind) && work.unresolved.is_none()
                    && self.client.is_some_and(|client| !client.can_update())
                {
                    let (repo, number) = work.run.subject();
                    self.read_only_updates.push(format!("{repo}#{number}"));
                }
                self.tickets.push(Ticket::new(work, id));
            }
            Output::CoverageGap => {
                self.gaps += 1;
                let (repo, number) = work.run.subject();
                if let Some((reason, _)) = &work.record.failure {
                    let detail = self.gap_detail(work, reason);
                    self.gap_details.push(format!("{repo}#{number} {:?}: {reason:?}{detail}; retry at {}",
                        work.responsibility, work.record.plan.due));
                }
            }
            Output::OperatorNotice => self.notices.extend(rmb::obligations::Notice::verified(work)),
        }
    }
}
