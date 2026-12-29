use super::*;
use rmb::examination::incorporates;
use rmb::obligations::UpdateBasis;

impl Live<'_> {
    pub(super) fn currency_decision(&self, work: &Inspection<'_>) -> Option<Decision> {
        let record = &work.record;
        if work.responsibility != Scope::Currency || work.run.standalone_review()
            || record.authority != Authority::CleanBranchUpdate || !matches!(record.attention, Some(Attention::Behind)) {
            return None;
        }
        if work.unresolved.is_some() || record.ministration.as_ref().is_some_and(|m| {
            m.exhausted() || m.retry_at.is_some_and(|at| at > self.now())
        }) {
            return Some(Decision::Wait);
        }
        // Delegated or absent access cannot reserve a write. Fall through to the
        // existing on-change attention path instead of treating the read as failed.
        if !self.client.is_some_and(Client::can_update) {
            return None;
        }
        let basis = UpdateBasis::from_pr(record.last_pr.as_deref()?)?;
        Some(Decision::Update(fingerprint(&(work.agent, work.run, record.revision, basis))))
    }

    pub(super) fn submit_update(&mut self, work: &Inspection<'_>, id: Uuid) -> Outcome {
        let (subject, number) = work.run.subject();
        let Some((_, repository)) = subject.split_once('/') else { return Outcome::Rejected };
        let Some(basis) = work.record.ministration.as_ref().and_then(|m| m.basis.as_ref()) else {
            return Outcome::Rejected;
        };
        let Some(client) = self.client else { return Outcome::Rejected };
        if !client.can_update() {
            return Outcome::Rejected;
        }
        self.submitted = Some(id);
        client.update_branch(repository, number, &basis.head)
    }

    pub(super) fn reconcile_update(&self, work: &Inspection<'_>, id: Uuid) -> Examination {
        if self.submitted != Some(id) && let Some(client) = self.client {
            client.submitting();
        }
        let checked = self.inspect_pr(work).and_then(|facts| {
            self.proves_update(work, &facts).map(|verified| (facts, verified))
        });
        let (evidence, changed, reconciled) = match checked {
            Ok((facts, verified)) => {
                let (event, changed) = examined(work, facts);
                if verified && let Some(client) = self.client {
                    client.established();
                }
                (event, changed, verified.then_some((id, Outcome::Verified)))
            }
            Err(failure) => (self.gap(failure), false, None),
        };
        Examination { evidence, changed, earlier: None, reconciled }
    }

    fn proves_update(&self, work: &Inspection<'_>, facts: &PrEvidence) -> Result<bool, Failure> {
        let basis = work.record.ministration.as_ref().and_then(|m| m.basis.as_ref()).ok_or(Failure::Incomplete)?;
        if facts.head == basis.head || facts.base != basis.base || facts.source.as_ref() != Some(&basis.source) {
            return Ok(false);
        }
        let (subject, number) = work.run.subject();
        let (_, repository) = subject.split_once('/').ok_or(Failure::Incomplete)?;
        let reads = self.reads.as_ref().ok_or(Failure::Incomplete)?;
        let includes_tip = match &facts.currency {
            Some(c) if c.base_tip == basis.tip => c.includes_base,
            _ => incorporates(reads, repository, &basis.tip, &facts.head)?,
        };
        if !includes_tip || !incorporates(reads, repository, &basis.head, &facts.head)? {
            return Ok(false);
        }
        // Do not attribute a successful comparison to a head that moved during it.
        let after = numbered_pr(reads, repository, number, true)?;
        Ok(after.head_sha == facts.head && after.target_branch == basis.base && after.state == facts.state
            && after.source_branch == basis.source
            && after.source_repository.is_some_and(|repo| repo.eq_ignore_ascii_case(repository)))
    }
}
