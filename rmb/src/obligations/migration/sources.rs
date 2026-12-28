use super::*;
use crate::privacy::{private_directory,private_file};
use rusqlite::{Connection,OpenFlags,OptionalExtension};
use std::{fs::{self,File},os::unix::fs::MetadataExt,path::Path};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Pending { version:u8, identity:String, pending_head:String }

// The original directory lives inside Git. Validate this read-only exception
// separately from the private, outside-Git destination policy.
pub(super) fn pending(common:&Path,identity:&str)->Result<(Option<String>,Option<File>),Error>{
    if !common.is_absolute() || common.canonicalize()? != common || !common.is_dir(){return Err(Error::Invalid)}
    let directory=common.join("daily-driver-pr-currency");
    if !present(&directory)?{return Ok((None,None))}
    let meta=directory.symlink_metadata()?;
    if !meta.is_dir() || meta.uid()!=rustix::process::geteuid().as_raw() || meta.mode() & 0o077 != 0 {return Err(Error::Invalid)}
    let digest=hex_digest(identity.as_bytes());
    let lock=directory.join(format!("lock-{digest}"));
    let guard=if present(&lock)? {
        private_file(&lock,false)?;
        let file=File::open(lock)?;
        file.try_lock().map_err(|_|Error::Busy)?;
        Some(file)
    }else{None};
    let path=directory.join(format!("pending-{digest}.json"));
    if !present(&path)? {return Ok((None,guard))}
    private_file(&path,false)?;
    if path.metadata()?.len()>4096{return Err(Error::Invalid)}
    let data:Pending=serde_json::from_slice(&fs::read(path)?)?;
    if data.version!=1 || data.identity!=identity {return Err(Error::Invalid)}
    Ok((Some(head(data.pending_head)?),guard))
}

fn present(path:&Path)->Result<bool,Error>{
    match path.symlink_metadata(){
        Ok(_)=>Ok(true),Err(e) if e.kind()==std::io::ErrorKind::NotFound=>Ok(false),Err(e)=>Err(e.into())
    }
}

fn head(value:String)->Result<String,Error>{
    if !matches!(value.len(),40|64) || !value.bytes().all(|c|c.is_ascii_hexdigit()){return Err(Error::Invalid)}
    Ok(value.to_ascii_lowercase())
}

#[derive(Serialize,Default)]
pub(super) struct Managed {
    pub active:bool,
    pub stopped:bool,
    pub held:bool,
    pub due:u64,
    pub revision:u32,
    pub epoch:u32,
    pub generation:u32,
    pub attempts:u32,
    pub legacy_attempts:u32,
    pub state:Option<String>,
    pub pending:Option<String>,
    pub drain:Option<String>,
    pub activity:Activity,
}

#[derive(Serialize,Default)]
pub(super) struct Activity{
    pub busy:bool,
}

pub(super) fn supervisor(path:&Path,identity:&str,source:&Source)->Result<(Managed,Connection),Error>{
    let session = source.session.as_str();
    private_directory(path.parent().ok_or(Error::Invalid)?,false)?;
    Store::check_database(path,false)?;
    let db=Connection::open_with_flags(path,OpenFlags::SQLITE_OPEN_READ_ONLY|OpenFlags::SQLITE_OPEN_NOFOLLOW)?;
    // Keep the read snapshot through the destination commit. No recovery,
    // schema upgrade or lease mutation is performed on the old store.
    db.execute_batch("PRAGMA trusted_schema=OFF; BEGIN")?;
    let version:u32=db.query_row("PRAGMA user_version",[],|r|r.get(0))?;
    let mut result=match version {
        // A v1 shadow ledger has only records. Older managed ledgers also
        // report version 1; reading them as shadow would drop actor fences.
        1 => {
            let controlled: bool = db.query_row(
                "SELECT EXISTS(SELECT 1 FROM sqlite_schema WHERE type='table'
                 AND lower(name) IN ('authorities','obligations','activations','deliveries','handoffs'))",
                [], |row| row.get(0),
            )?;
            if controlled {
                return Err(Error::UpgradeRequired);
            }
            Managed::default()
        }
        2=>managed(&db,identity,session)?,
        _=>return Err(Error::Invalid),
    };
    let (owner,stopped,held,due,leased):(String,bool,bool,f64,bool)=db.query_row(
        "SELECT json_extract(context,'$.session'),stopped IS NOT NULL,held IS NOT NULL,next_due,lease_owner IS NOT NULL FROM records WHERE identity=? AND mode='shadow'",
        [identity],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?)))?;
    if owner!=session || !due.is_finite() || due<0.0 {return Err(Error::Fenced)}
    if result.active {
        let binding: String = db.query_row("SELECT agent FROM owners WHERE session=?", [session], |r| r.get(0))?;
        let saved: Value = serde_json::from_str(&binding)?;
        if saved["kind"] != json!(source.owner.role) || saved["id"] != source.native_id
            || saved["parentId"] != json!(source.parent) {
            return Err(Error::Fenced);
        }
    }
    result.stopped|=stopped;
    result.held|=held;
    result.activity.busy|=leased;
    result.due=(due*1000.0) as u64;
    Ok((result,db))
}

fn managed(db:&Connection,id:&str,session:&str)->Result<Managed,Error>{
    let mut m=db.query_row("SELECT state,epoch,update_head,control_drain,legacy_attempts,
        legacy_running<>0 OR legacy_active IS NOT NULL OR legacy_delivery IS NOT NULL
        OR EXISTS(SELECT 1 FROM activations WHERE session=?2)
        OR EXISTS(SELECT 1 FROM handoff_effects WHERE identity=?1 AND state<>'complete')
        FROM authorities WHERE identity=?1 AND state IN ('shadow','active')",[id,session],|r|Ok(Managed{
            active:r.get::<_,String>(0)?=="active", epoch:r.get(1)?, pending:r.get(2)?, drain:r.get(3)?,
            legacy_attempts:r.get(4)?,activity:Activity{busy:r.get(5)?},..Managed::default()
        }))?;
    m.pending=m.pending.map(head).transpose()?;
    if m.active {
        let (owner,revision,state):(String,u32,String)=db.query_row("SELECT session,revision,state FROM obligations WHERE identity=?",[id],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?)))?;
        if owner!=session || revision==0 || !matches!(state.as_str(),"actionable"|"waiting"|"stopped"|"terminal"){return Err(Error::Fenced)}
        m.revision=revision;
        m.stopped=matches!(state.as_str(),"stopped"|"terminal");
    }
    let delivery=db.query_row("SELECT session,generation,status,attempts,held IS NOT NULL,running IS NOT NULL FROM deliveries WHERE identity=?",[id],
        |r|Ok((r.get::<_,String>(0)?,r.get(1)?,r.get::<_,String>(2)?,r.get(3)?,r.get::<_,bool>(4)?,r.get::<_,bool>(5)?))).optional()?;
    if let Some((owner,generation,status,attempts,held,running))=delivery{
        if owner!=session {return Err(Error::Fenced)}
        m.generation=generation; m.attempts=attempts; m.held|=held;
        m.activity.busy|=running || !matches!(status.as_str(),"received"|"stopped");
        m.state=Some(status);
    }
    Ok(m)
}
