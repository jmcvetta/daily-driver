//! Native-only cutover protocol. No tool command accepts these facts.
//! Prepare reserves a subject but publishes no scheduled rows. Activation
//! re-reads the sources under the host's exclusive retirement fence.
use super::*;
use journal::Watch;
use rusqlite::{OptionalExtension,Transaction,TransactionBehavior,params};
use serde_json::{Value,json};
use sha2::{Digest,Sha256};
use sources::Managed;
use std::path::PathBuf;
mod journal;
mod sources;
/// Reads the legacy PR pending state while retaining its lock guard for the caller's transaction.
pub(super) fn legacy_pr_pending(common:&std::path::Path, identity:&str) -> Result<(Option<String>, Option<std::fs::File>), Error> {
    sources::pending(common, identity)
}

#[derive(Deserialize,Serialize)]
#[serde(deny_unknown_fields)]
struct Source {
    key:String, session:String, owner:Agent, common:PathBuf, supervisor:Option<PathBuf>, journal:Vec<Value>,
    #[serde(default)] off_branch:Vec<Value>,
    native_id: String,
    parent: Option<String>,
}

#[derive(Deserialize)]
#[serde(rename_all="lowercase",deny_unknown_fields)]
enum Phase {
    Inspect,
    Reserved,
    Prepare,
    Refresh{receipt:String},
    Activate{receipt:String,legacy:String,services:String,turn:String,queue:String,lease:String},
    #[serde(rename="import-stopped")]
    ImportStopped{receipt:String,services:Vec<StoppedService>,queue:String},
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct StoppedService {
    name:Option<String>,
    cwd:Option<PathBuf>,
    owner:Option<String>,
    state:Option<String>,
}

/// One verified Omp registration history and its associated legacy stores.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Migration {source:Source,phase:Phase}

#[derive(Serialize)]
struct Snapshot {
    session:String,
    run:Run, watch:Watch, managed:Option<Managed>, expected_head:Option<String>,
    stopped:bool,due:u64,revision:u64,
}

fn digest(value:&impl Serialize)->Result<String,Error>{
    Ok(hex_digest(&serde_json::to_vec(value)?))
}

fn hex_digest(bytes:&[u8])->String{
    Sha256::digest(bytes).iter().map(|b|format!("{b:02x}")).collect()
}

fn identity(run:&Run)->String {
    let kind=if run.is_pr(){"pr"}else{"epic"};
    format!("{kind}:{}/{}",run.repository,run.subject)
}

impl Migration {
    /// Returns an inert diagnostic for unreadable sources. The original
    /// values, paths and instructions must never appear in an error.
    pub fn apply(self,store:&Store<'_>)->Value {
        match self.read(store){
            Ok(result)=>result,
            Err(error)=>json!({"status":"blocked","recovery":match error {
                Error::UpgradeRequired => "Keep version 1 fenced. Obtain an explicit offline upgrade of the managed store before retrying.",
                Error::Fenced=>"Verify the original native owner, role and exclusive handoff; reconcile competing registrations.",
                Error::StorageFenced=>"A private database sidecar prevents safe storage access. Inspect the store and any active SQLite users before retrying; do not remove files automatically.",
                Error::Stale=>"Inspect the reserved revision and refresh with its receipt before activation.",
                Error::Busy=>"Drain the legacy service, activation, queue and running turn; obtain positive termination evidence.",
                _=>"Repair the incomplete or unsupported journal, currency file or supervisor snapshot and inspect again."
            }})
        }
    }

    fn read(&self,store:&Store<'_>)->Result<Value,Error>{
        let s=&self.source;
        if s.session.is_empty() || s.native_id.is_empty() || s.owner.lineage != store.agent.lineage
            || !matches!((&s.owner.role, &store.agent.role, &s.parent),
                (Role::Main, Role::Main, None) | (Role::Sub, Role::Sub, Some(_)))
            || s.parent.as_ref().is_some_and(String::is_empty) {
            return Err(Error::Fenced);
        }
        if matches!(self.phase, Phase::Reserved) {
            return Reservation::inspect(store, &Run::parse(&s.key)?);
        }
        let watch=Watch::read(s)?;
        let run=if s.key.contains(":run:"){Run::parse(&s.key)?}else{
            Run::parse(&format!("{}:run:{}",s.key,watch.registration.ok_or(Error::Invalid)?))?
        };
        let id=format!("{}/{}",run.repository,run.subject);
        let (pending,_guard)=if run.is_pr(){sources::pending(&s.common,&id)?}else{(None,None)};
        let supervisor = s.supervisor.as_ref()
            .filter(|_| run.is_pr())
            .map(|path| sources::supervisor(path, &id, s)).transpose()?;
        let (managed,_db)=supervisor.unzip();
        let snapshot=Snapshot::combine(s.session.clone(),run,watch,managed,pending)?;
        let receipt=digest(&(s,&snapshot))?;
        snapshot.transfer(store,&self.phase,&receipt)
    }
}

struct Reservation {
    owner:String, receipt:String, imported:bool, snapshot:String, stopped_import:bool,
}

impl Reservation {
    fn inspect(store: &Store<'_>, run: &Run) -> Result<Value, Error> {
        let db = store.open(false, true)?;
        if !store.attach_updates(&db, true)? { return Err(Error::Missing); }
        let row = Self::read(&db, &identity(run))?.ok_or(Error::Missing)?;
        if row.owner != serde_json::to_string(store.agent)? { return Err(Error::Fenced); }
        let mut result: Value = serde_json::from_str(&row.snapshot)?;
        if result["run"] != json!(run) { return Err(Error::Missing); }
        result["receipt"] = json!(row.receipt);
        result["status"] = json!(if row.imported { if row.stopped_import { "stopped" } else { "imported" } } else { "prepared" });
        Ok(result)
    }

    fn read(tx:&rusqlite::Connection,subject:&str)->Result<Option<Self>,Error>{
        let row: Option<(String,String,bool,String)> = tx.query_row(
            "SELECT owner,receipt,imported,snapshot FROM updates.handoffs WHERE subject=?",[subject],
            |r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))).optional()?;
        row.map(|(owner,receipt,imported,snapshot)| {
            let stopped_import = serde_json::from_str::<Value>(&snapshot).map(|value| value["stopped_import"] == true).unwrap_or(false);
            Ok(Self { owner, receipt, imported, snapshot, stopped_import })
        }).transpose()
    }

    fn reconcile(&self,request:&Snapshot,phase:&Phase,owner:&str,receipt:&str,result:&mut Value)->Result<bool,Error>{
        if self.owner!=owner{return Err(Error::Fenced)}
        if self.receipt==receipt {
            if self.imported { result["status"]=json!(if self.stopped_import { "stopped" } else { "imported" }); }
            return Ok(self.imported)
        }
        if matches!(phase,Phase::Inspect) {
            result["reserved"]=serde_json::from_str(&self.snapshot)?;
            result["reserved_receipt"]=json!(self.receipt);
            result["status"]=json!("changed");
            return Ok(true)
        }
        if self.imported || !matches!(phase,Phase::Refresh{receipt:old} if *old==self.receipt){return Err(Error::Stale)}
        request.check_refresh(&self.snapshot)?;
        Ok(false)
    }
}

impl Snapshot {
    fn combine(session:String,run:Run,watch:Watch,managed:Option<Managed>,pending:Option<String>)->Result<Self,Error>{
        if managed.is_some() && run.workflow!="pr" {return Err(Error::Invalid)}
        let active=managed.as_ref().filter(|m|m.active);
        if watch.registration.is_none() && active.is_none(){return Err(Error::Fenced)}
        let stopped=watch.stopped || managed.as_ref().is_some_and(|m|m.stopped);
        let revision=watch.revision.max(active.map_or(0,|m|u64::from(m.revision)));
        let due=watch.due.into_iter().chain(active.map(|m|m.due)).min().unwrap_or(0);
        let remote=managed.as_ref().and_then(|m|m.pending.clone());
        if pending.is_some() && remote.is_some(){return Err(Error::Fenced)}
        let expected_head=pending.or(remote);
        if expected_head.is_some() && run.workflow!="pr" {return Err(Error::Fenced)}
        Ok(Self{session,run,watch,managed,expected_head,stopped,due,revision})
    }

    fn recovery(&self)->Option<&'static str>{
        if let Some(m)=&self.managed {
            if m.activity.busy || m.drain.as_deref().is_some_and(|s|s!="complete") {
                return Some("Drain managed ownership, deliveries and activations; refresh from the settled ledger.")
            }
            if !self.stopped && (m.attempts>0 || m.legacy_attempts>0) {
                return Some("Reconcile the recorded delivery generation and spent attempts before transferring a new matter.")
            }
        }
        if !self.stopped && self.expected_head.is_some(){return Some("Verify the outstanding expected-head request against fresh remote evidence; never resubmit it.")}
        if !self.stopped && self.watch.has_delivery_history() {
            return Some("Reconcile legacy delivery and the remaining attempt budget before transfer.");
        }
        None
    }

    fn transfer(&self,store:&Store<'_>,phase:&Phase,receipt:&str)->Result<Value,Error>{
        let mut result=json!(self);
        result["receipt"]=json!(receipt);
        result["recovery"]=json!(match phase { Phase::ImportStopped{services,queue,..} => self.stopped_import_recovery(services, queue), _ => self.recovery(), });
        let readonly=matches!(phase,Phase::Inspect);
        let mut db=match store.open(!readonly,readonly){
            Err(Error::File(e)) if readonly && e.kind()==std::io::ErrorKind::NotFound=>{result["status"]=json!("source");return Ok(result)},
            other=>other?,
        };
        let attached=store.attach_run_updates(&mut db,&self.run,readonly)?;
        let tx=db.transaction_with_behavior(if readonly{TransactionBehavior::Deferred}else{TransactionBehavior::Immediate})?;
        if !attached || !tx.query_row("SELECT EXISTS(SELECT 1 FROM updates.sqlite_schema WHERE name='handoffs')",[],|r|r.get::<_,bool>(0))? {
            result["status"]=json!("source");return Ok(result)
        }
        let subject=identity(&self.run);
        let owner=serde_json::to_string(store.agent)?;
        let prior=Reservation::read(&tx,&subject)?;
        if let Some(saved)=&prior && saved.reconcile(self,phase,&owner,receipt,&mut result)? {
            return Ok(result)
        }
        result["status"]=json!(if prior.is_some(){"prepared"}else{"source"});
        if readonly{return Ok(result)}
        store::initialize(&tx)?;
        if let Phase::ImportStopped{receipt:expected,..}=phase && result["recovery"].is_string() {
            if prior.is_none() || expected!=receipt { return Err(Error::Stale); }
            self.check_destination(&tx,&subject)?;
            return Ok(result);
        }
        self.reserve(&tx,phase,&subject,&owner,receipt,prior.is_some())?;
        result["status"]=json!(match phase {
            Phase::ImportStopped { .. } => "stopped",
            Phase::Activate { .. } if self.recovery().is_none() => "imported",
            _ => "prepared",
        });
        self.index_published_epic(&tx, store.agent, phase)?;
        tx.commit()?;
        Ok(result)
    }

    fn index_published_epic(&self, tx: &Transaction<'_>, agent: &Agent, phase: &Phase) -> Result<(), Error> {
        let published = matches!(phase, Phase::ImportStopped { .. })
            || (matches!(phase, Phase::Activate { .. }) && self.recovery().is_none());
        if published && !self.stopped {
            store::lineage::check_epic_slot(tx, &self.run, Scope::Epic)?;
        }
        store::lineage::sync_epic_index(tx, &self.run, agent, Scope::Epic, false, self.stopped, published)
    }

    fn check_refresh(&self,prior:&str)->Result<(),Error>{
        let old:Value=serde_json::from_str(prior)?;
        let watch = json!(self.watch);
        if old["run"] != json!(self.run) || old["watch"]["registration"] != watch["registration"]
            || old["expected_head"] != json!(self.expected_head) || old["stopped"] == true && !self.stopped {
            return Err(Error::Stale);
        }
        if old["watch"]["last_delivery"].as_u64() > self.watch.last_delivery {
            return Err(Error::Stale);
        }
        if old["watch"] != watch && old["watch"]["revision"].as_u64() >= Some(self.watch.revision) {
            return Err(Error::Stale);
        }
        let managed = json!(self.managed);
        for field in ["revision", "epoch", "generation", "attempts", "legacy_attempts"] {
            if old["managed"][field].as_u64() > managed[field].as_u64() {
                return Err(Error::Stale);
            }
        }
        if old["managed"]["active"] != managed["active"] {
            return Err(Error::Fenced);
        }
        Ok(())
    }

    fn stopped_import_recovery(&self, services:&[StoppedService], queue:&str)->Option<&'static str>{
        if !self.stopped || self.watch.stop_cause.as_deref()!=Some("control") {
            return Some("Stop this lineage with an explicit control action, then refresh the migration snapshot.");
        }
        if queue!="empty" {
            return Some("Drain or account for the legacy queue; import-stopped requires an explicitly empty queue.");
        }
        if self.watch.has_delivery_history() {
            return Some("Reconcile delivery history and prove no delivery is ambiguous before importing the stopped lineage.");
        }
        let Some(cwd)=self.watch.worktree.as_ref() else {
            return Some("Confirm the stopped service inventory and worktree before importing the stopped lineage.");
        };
        let mut observed=BTreeSet::new();
        for service in services {
            let Some(service_cwd)=service.cwd.as_ref() else {
                return Some("Confirm every service's worktree, owner, name and terminal state before importing.");
            };
            if service_cwd != cwd { continue; }
            let (Some(name),Some(owner),Some(state))=(&service.name,&service.owner,&service.state) else {
                return Some("Confirm every service's worktree, owner, name and terminal state before importing.");
            };
            if owner != &self.session || !matches!(state.as_str(),"stopped"|"exited"|"failed"|"cancelled")
                || !self.watch.services.contains(name) || !observed.insert(name.clone()) {
                return Some("Confirm every lineage service is uniquely identified, owned by this session, and terminal.");
            }
        }
        if observed != self.watch.services {
            return Some("Confirm every lineage service is uniquely identified, owned by this session, and terminal.");
        }
        None
    }

    fn validate_stopped_import(&self, services:&[StoppedService], queue:&str)->Result<(),Error>{
        if !self.stopped || self.watch.stop_cause.as_deref()!=Some("control") || queue!="empty" || self.watch.has_delivery_history() {
            return Err(Error::Fenced);
        }
        let cwd=self.watch.worktree.as_ref().ok_or(Error::Fenced)?;
        let mut observed=BTreeSet::new();
        for service in services {
            let Some(service_cwd)=service.cwd.as_ref() else { return Err(Error::Fenced) };
            if service_cwd != cwd { continue; }
            let (Some(name),Some(owner),Some(state))=(&service.name,&service.owner,&service.state) else { return Err(Error::Fenced) };
            if owner != &self.session || !matches!(state.as_str(),"stopped"|"exited"|"failed"|"cancelled")
                || !self.watch.services.contains(name) || !observed.insert(name.clone()) {
                return Err(Error::Fenced);
            }
        }
        if observed != self.watch.services { return Err(Error::Busy); }
        Ok(())
    }

    fn reserve(&self,tx:&Transaction<'_>,phase:&Phase,subject:&str,owner:&str,receipt:&str,exists:bool)->Result<(),Error>{
        self.check_destination(tx,subject)?;
        if let Phase::ImportStopped{receipt:expected,services,queue}=phase {
            if !exists || expected!=receipt { return Err(Error::Stale); }
            return self.publish_stopped(tx, subject, owner, receipt, services, queue);
        }
        if matches!(phase, Phase::Activate{..}) {
            self.activate(tx, phase, subject, receipt, exists)?;
        }else{
            if !exists && !matches!(phase,Phase::Prepare){return Err(Error::Stale)}
            tx.execute("INSERT INTO updates.handoffs VALUES (?,?,?,?,0) ON CONFLICT(subject) DO UPDATE SET receipt=excluded.receipt,snapshot=excluded.snapshot",
                params![subject,owner,receipt,self.saved_snapshot()?])?;
        }
        Ok(())
    }

    fn activate(&self, tx:&Transaction<'_>, phase:&Phase, subject:&str, receipt:&str, exists:bool)->Result<(),Error>{
        let Phase::Activate{receipt:expected,legacy,services,turn,queue,lease}=phase else { return Err(Error::Invalid); };
        if !exists || expected!=receipt{return Err(Error::Stale)}
        if legacy!="retired" || services!="drained" || turn!="ended" || queue!="empty" || lease!="exclusive"{return Err(Error::Busy)}
        if self.recovery().is_some(){return Ok(())}
        self.publish(tx)?;
        tx.execute("UPDATE updates.handoffs SET imported=1 WHERE subject=?",[subject])?;
        Ok(())
    }

    fn publish_stopped(&self, tx:&Transaction<'_>, subject:&str, owner:&str, receipt:&str, services:&[StoppedService], queue:&str)->Result<(),Error>{
        self.validate_stopped_import(services, queue)?;
        self.publish(tx)?;
        let mut snapshot=json!(self);
        snapshot["recovery"]=json!(self.recovery());
        snapshot["stopped_import"]=json!(true);
        tx.execute("UPDATE updates.handoffs SET imported=1,snapshot=? WHERE subject=? AND owner=? AND receipt=?",
            params![serde_json::to_string(&snapshot)?,subject,owner,receipt])?;
        Ok(())
    }

    fn saved_snapshot(&self) -> Result<String, Error> {
        let mut snapshot = json!(self);
        snapshot["recovery"] = json!(self.recovery());
        Ok(serde_json::to_string(&snapshot)?)
    }

    fn check_destination(&self,tx:&Transaction<'_>,subject:&str)->Result<(),Error>{
        let collision:bool=tx.query_row("SELECT EXISTS(SELECT 1 FROM obligations WHERE json_extract(run,'$.run')=?1 OR
            (json_extract(run,'$.repository')=?2 AND json_extract(run,'$.subject')=?3 AND (json_extract(run,'$.workflow')='embark')=?4))
            OR EXISTS(SELECT 1 FROM stops WHERE json_extract(run,'$.run')=?1)
            OR EXISTS(SELECT 1 FROM updates.active WHERE repository=?2 AND subject=?3 AND NOT ?4)
            OR EXISTS(SELECT 1 FROM updates.registrations WHERE subject=?5)",
            params![self.run.run.to_string(),self.run.repository,i64::try_from(self.run.subject).map_err(|_|Error::Invalid)?,!self.run.is_pr(),subject],|r|r.get(0))?;
        if collision{return Err(Error::Fenced)}
        Ok(())
    }

    fn publish(&self,tx:&Transaction<'_>)->Result<(),Error>{
        if self.stopped{tx.execute("INSERT INTO stops VALUES (?)",[serde_json::to_string(&self.run)?])?;}
        let scopes:&[Scope]=match self.run.workflow.as_str(){
            // Only the CI scope reports check failures on a normal PR.
            // Standalone review, unlike PR review, reads its own CI evidence.
            "pr" => &[Scope::Currency, Scope::Ci, Scope::Review, Scope::Landing],
            "review-cycle"=>&[Scope::Review],
            _=>&[Scope::Epic],
        };
        for scope in scopes {self.insert(tx,&self.run,*scope,None)?;}
        for (number,job) in &self.watch.workers{self.insert(tx,&self.run.for_subject(*number),Scope::Child,Some(job.clone()))?;}
        Ok(())
    }

    fn insert(&self,tx:&Transaction<'_>,run:&Run,scope:Scope,job:Option<String>)->Result<(),Error>{
        // Free-text authority references cannot grant a clean-update capability.
        let authority=if scope==Scope::Currency && self.managed.as_ref().is_some_and(|m|m.active){Authority::CleanBranchUpdate}else{Authority::Observe};
        let mut record=Record::new(authority,Plan{next:Step::Reconcile,due:self.due});
        record.revision=self.revision;
        record.holds=self.watch.holds.clone();
        if self.managed.as_ref().is_some_and(|m|m.held){record.holds.extend([scope,Scope::Delivery]);}
        record.recheck.extend([scope,Scope::Delivery]);
        record.worker_job=job;
        if scope==Scope::Child{record.epic=Some(self.run.subject);}
        if scope==Scope::Currency && self.expected_head.is_some(){
            record.ministration=Some(Ministration{request:self.run.run,basis:None,submissions:1,checks:0,retry_at:None,display:None,verified_head:None,started:0,outcome:Outcome::Unknown,observed:None});
            ministration::coordinate(tx,run,scope,None,&record)?;
        }
        if run.is_pr(){ministration::invalidate(tx,run,scope,&mut record,true)?;}
        tx.execute("INSERT INTO obligations VALUES (?,?,?)",params![serde_json::to_string(run)?,serde_json::to_string(&scope)?,serde_json::to_string(&record)?])?;
        Ok(())
    }
}

pub(super) fn check_registration(tx:&Transaction<'_>,run:&Run)->Result<(),Error>{
    let subject=identity(run);
    let owned:bool=tx.query_row("SELECT EXISTS(SELECT 1 FROM updates.handoffs WHERE subject=?)",[&subject],|r|r.get(0))?;
    if owned {return Err(Error::Fenced)}
    // Ordinary registrations remain independent. Only a migration needs
    // proof that no other lineage has already claimed this subject.
    tx.execute("INSERT OR IGNORE INTO updates.registrations VALUES (?)",[subject])?;
    Ok(())
}
/// Refuses new native admissions while a migration reservation owns the same subject.
pub(super) fn check_admission(tx:&Transaction<'_>,run:&Run)->Result<(),Error>{
    let subject=identity(run);
    let reserved:bool=tx.query_row("SELECT EXISTS(SELECT 1 FROM updates.handoffs WHERE subject=? AND imported=0)",[subject],|r|r.get(0))?;
    if reserved {return Err(Error::Fenced)}
    Ok(())
}
#[cfg(test)]
mod admission_tests {
    use super::*;

    #[test]
    fn unimported_handoff_fences_only_its_exact_subject() {
        let mut db=rusqlite::Connection::open_in_memory().unwrap();
        db.execute_batch("ATTACH DATABASE ':memory:' AS updates;
            CREATE TABLE updates.handoffs(subject TEXT PRIMARY KEY, imported INTEGER NOT NULL);
            INSERT INTO updates.handoffs VALUES ('pr:github.com/owner/repo/42',0);").unwrap();
        db.execute("INSERT INTO updates.handoffs VALUES ('epic:github.com/owner/repo/42',0)",[]).unwrap();
        let tx=db.transaction().unwrap();
        let matching_pr=Run::parse("pr:github.com/owner/repo#42:run:af31fa13-b172-4296-b327-006147783936").unwrap();
        let matching_epic=Run::parse("embark:github.com/owner/repo#42:run:af31fa13-b172-4296-b327-006147783936").unwrap();
        let different_repo=Run::parse("pr:github.com/other/repo#42:run:af31fa13-b172-4296-b327-006147783936").unwrap();
        let different_subject=Run::parse("pr:github.com/owner/repo#43:run:af31fa13-b172-4296-b327-006147783936").unwrap();
        assert!(matches!(check_admission(&tx,&matching_pr),Err(Error::Fenced)));
        assert!(matches!(check_admission(&tx,&matching_epic),Err(Error::Fenced)));
        assert!(check_admission(&tx,&different_repo).is_ok());
        assert!(check_admission(&tx,&different_subject).is_ok());
    }
}
