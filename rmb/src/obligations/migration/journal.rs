use super::*;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Deserialize)]
#[serde(rename_all="camelCase")]
struct Entry {
    schema:u8, session_id:String, registration_id:Uuid, key:String, revision:u64, lifecycle:String,
    stop_cause:Option<String>, #[serde(default)] tombstone:bool,
    deadline:Option<u64>, pending:Option<bool>, delay_seconds:Option<u64>,
    last_delivery_time:Option<u64>,last_delivery_error:Option<String>,state:Option<State>,
}

#[derive(Deserialize)]
#[serde(rename_all="camelCase")]
struct State {
    workflow:String,host:String,repository:String,number:u64,owner_issue:Option<u64>,
    #[serde(default)] worktree:Option<PathBuf>,
    workers:Vec<Worker>,holds:BTreeSet<Scope>,authority_refs:Vec<String>,services:Vec<String>,next_action:String,
}

#[derive(Deserialize)]
#[serde(rename_all="camelCase")]
struct Worker { issue:u64,job_id:String }

#[derive(Serialize,Default)]
pub(super) struct Watch {
    pub registration:Option<Uuid>, pub revision:u64,pub stopped:bool,pub due:Option<u64>,
    pub owner_issue:Option<u64>,pub holds:BTreeSet<Scope>,pub workers:BTreeMap<u64,String>,
    pub pending:bool,pub last_delivery:Option<u64>,pub failed:bool,
    pub stop_cause:Option<String>,pub worktree:Option<PathBuf>,pub services:BTreeSet<String>,
}

impl Watch {
    pub(super) fn has_delivery_history(&self) -> bool {
        self.pending || self.failed || self.last_delivery.is_some()
    }

    pub fn read(source:&Source)->Result<Self,Error>{
        let mut watch=Self::default();
        for raw in &source.journal {
            if !relevant(raw,&source.key)? {continue}
            let entry = parse_entry(raw)?;
            if entry.schema!=1 || entry.session_id!=source.session || entry.key!=source.key ||
                watch.registration.is_some_and(|id|id!=entry.registration_id) || entry.revision<=watch.revision || entry.revision>9_007_199_254_740_991 {return Err(Error::Invalid)}
            watch.revision=entry.revision;
            watch.registration=Some(entry.registration_id);
            watch.apply(entry)?;
        }
        for raw in &source.off_branch {
            if !relevant(raw,&source.key)? {continue}
            let entry = parse_entry(raw)?;
            if entry.session_id!=source.session || Some(entry.registration_id)!=watch.registration {return Err(Error::Fenced)}
            watch.last_delivery = watch.last_delivery.max(entry.last_delivery_time);
            if entry.lifecycle=="stopped"{watch.stopped=true;watch.stop_cause=entry.stop_cause;}
            else if entry.revision>=watch.revision{return Err(Error::Fenced)}
        }
        Ok(watch)
    }

    fn apply(&mut self,entry:Entry)->Result<(),Error>{
        self.stop_cause=entry.stop_cause.clone();
        match entry.lifecycle.as_str(){
            "stopped"=>self.stopped=true,
            "active" if !self.stopped && entry.stop_cause.is_none()=>(),
            _=>return Err(Error::Invalid),
        }
        if entry.tombstone {return if self.stopped {Ok(())}else{Err(Error::Invalid)}}
        if !matches!(entry.delay_seconds,Some(1..=86400)) {return Err(Error::Invalid)}
        self.due=Some(entry.deadline.ok_or(Error::Invalid)?);
        self.pending=entry.pending.ok_or(Error::Invalid)?;
        self.last_delivery = self.last_delivery.max(entry.last_delivery_time);
        self.failed=entry.last_delivery_error.is_some();
        self.state(entry.state.ok_or(Error::Invalid)?,&entry.key)
    }

    fn state(&mut self,state:State,key:&str)->Result<(),Error>{
        let expected=format!("{}:{}/{}#{}",state.workflow,state.host,state.repository,state.number);
        if !expected.eq_ignore_ascii_case(key.split(":run:").next().unwrap_or_default()) || state.owner_issue==Some(0)
            || state.next_action.trim().is_empty() || state.authority_refs.iter().chain(&state.services).any(|s|s.trim().is_empty()) {return Err(Error::Invalid)}
        self.holds=state.holds;
        self.owner_issue=state.owner_issue;
        self.worktree=state.worktree;
        if let Some(path)=&self.worktree {
            if !path.is_absolute() || path.to_string_lossy().chars().any(char::is_control) {return Err(Error::Invalid)}
        }
        self.services=state.services.iter().cloned().collect();
        if self.services.len()!=state.services.len() {return Err(Error::Invalid)}
        if state.workflow!="embark" && self.holds.contains(&Scope::Child){return Err(Error::Invalid)}
        self.workers.clear();
        for worker in state.workers {
            if state.workflow!="embark" || worker.issue==0 || worker.issue==state.number || worker.job_id.is_empty()
                || worker.job_id.len()>200 || worker.job_id.chars().any(|c|c.is_control()||c.is_whitespace())
                || self.workers.insert(worker.issue,worker.job_id).is_some(){return Err(Error::Invalid)}
        }
        Ok(())
    }
}

fn parse_entry(raw: &Value) -> Result<Entry, Error> {
    let entry: Entry = serde_json::from_value(raw.clone())?;
    if !entry.tombstone && (raw.get("lastDeliveryTime").is_none() || raw.get("lastDeliveryError").is_none()) {
        return Err(Error::Invalid);
    }
    Ok(entry)
}

fn relevant(raw:&Value,key:&str)->Result<bool,Error>{
    let candidate=raw["key"].as_str().ok_or(Error::Invalid)?;
    if candidate==key{return Ok(true)}
    let subject=|k:&str|k.split(":run:").next().unwrap_or_default().replace("review-cycle:","pr:");
    if subject(candidate).eq_ignore_ascii_case(&subject(key)){return Err(Error::Fenced)}
    Ok(false)
}
