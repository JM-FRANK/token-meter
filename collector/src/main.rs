mod agy;
mod logs;
mod watch;
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    env,
    fs::{self, File},
    os::unix::fs::MetadataExt,
    path::{Path, PathBuf},
};
type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;
struct Source {
    path: PathBuf,
    root: PathBuf,
    tool: &'static str,
    sid: String,
}
fn valid_model(m: &str) -> bool {
    !m.is_empty()
        && m.len() <= 120
        && m.bytes()
            .all(|x| x.is_ascii_alphanumeric() || b"-._:/".contains(&x))
}
fn sample(
    db: &Connection,
    tool: &str,
    account: &str,
    period: &str,
    ts: f64,
    used: f64,
    reset: Option<f64>,
    plan: &str,
) -> Result<()> {
    if !account.is_empty() && ts > 0. && used >= 0. {
        db.prepare_cached("INSERT OR IGNORE INTO samples VALUES(?,?,?,?,?,?,?)")?
            .execute(params![tool, account, period, ts, used, reset, plan])?;
    }
    Ok(())
}
impl Source {
    fn owner(&self, db: &Connection, sid: &str, uid: &str) -> Result<()> {
        if !uid.is_empty() {
            db.execute(
                "INSERT OR IGNORE INTO identities VALUES(?,?,?)",
                params![self.tool, sid, uid],
            )?;
        }
        Ok(())
    }
    fn insert(
        &self,
        db: &Connection,
        key: &str,
        sid: &str,
        account: &str,
        model: &str,
        ts: f64,
        v: [i64; 4],
        long: i64,
    ) -> Result<()> {
        // The raw Codex key includes counters. Keep only a compact identity
        // after rollup so that replay cannot credit the same usage twice.
        let digest = Sha256::new()
            .chain_update(self.tool.as_bytes())
            .chain_update([0])
            .chain_update(key.as_bytes())
            .finalize();
        if db
            .prepare_cached("SELECT 1 FROM archived_ids WHERE id=?")?
            .exists([&digest[..16]])?
        {
            return Ok(());
        }
        let model = if valid_model(model) { model } else { "" };
        db.prepare_cached(
            "INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(tool,event) DO UPDATE SET
          ts=excluded.ts,plain=excluded.plain,cached=excluded.cached,written=excluded.written,
          output=excluded.output,long_write=excluded.long_write,model=excluded.model,
          account=excluded.account,sid=excluded.sid,root=excluded.root
        WHERE excluded.plain+excluded.cached+excluded.written+excluded.output >
              events.plain+events.cached+events.written+events.output",
        )?
        .execute(params![
            self.tool,
            key,
            self.root.to_str(),
            sid,
            account,
            model,
            ts,
            v[0],
            v[1],
            v[2],
            v[3],
            long
        ])?;
        Ok(())
    }
    fn ingest(&self, db: &Connection) -> Result<()> {
        let meta = self.path.symlink_metadata()?;
        if !meta.is_file() {
            return Ok(());
        }
        let path = self.path.to_str().ok_or("Invalid path")?;
        let inode = meta.ino() as i64;
        let modified = meta.mtime() * 1000000000 + meta.mtime_nsec();
        let agy_db = self.tool == "agy" && path.ends_with(".db");
        let profile = self.tool == "Claude" && !path.ends_with(".jsonl");
        let saved = db
            .prepare_cached("SELECT inode,offset,modified,state FROM progress WHERE path=?")?
            .query_row([path], |r| {
                Ok((
                    r.get::<_, i64>(0)?,
                    r.get::<_, i64>(1)?,
                    r.get::<_, i64>(2)?,
                    r.get::<_, String>(3)?,
                ))
            })
            .optional()?;
        let (mut offset, mut st) = (0, logs::State::default());
        if let Some((ino, pos, mtime, state)) = saved
            && inode == ino
        {
            if !agy_db && meta.len() == pos as u64 && modified == mtime {
                return Ok(());
            }
            if agy_db || meta.len() > pos as u64 {
                offset = pos;
                st = serde_json::from_str(&state)?;
            }
        }
        let tx = db.unchecked_transaction()?;
        tx.execute("DELETE FROM issues WHERE path=?", [path])?;
        if agy_db {
            agy::collect(self, &tx, &mut st, &mut offset)?;
        } else if profile {
            logs::profile(self, &tx)?;
            offset = meta.len() as i64;
        } else {
            logs::read(self, &tx, File::open(&self.path)?, &mut st, &mut offset)?;
        }
        tx.execute(
            "INSERT OR REPLACE INTO progress VALUES(?,?,?,?,?)",
            params![path, inode, offset, modified, serde_json::to_string(&st)?],
        )?;
        tx.commit()?;
        Ok(())
    }
}
fn roots() -> Result<Vec<(&'static str, PathBuf)>> {
    let home = PathBuf::from(env::var("HOME")?);
    let mut dirs = Vec::new();
    let config: Value = if Path::new("accounts.json").exists() {
        serde_json::from_reader(File::open("accounts.json")?)?
    } else {
        Value::Null
    };
    for (tool, base, var) in [
        ("Claude", ".claude", "CLAUDE_CONFIG_DIR"),
        ("Codex", ".codex", "CODEX_HOME"),
        ("agy", ".gemini/antigravity-cli", ""),
    ] {
        let mut paths = vec![home.join(base)];
        if !var.is_empty()
            && let Ok(val) = env::var(var)
        {
            paths.push(PathBuf::from(val))
        }
        for path in config["extra_dirs"][tool]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
        {
            paths.push(if let Some(rest) = path.strip_prefix("~/") {
                home.join(rest)
            } else {
                path.into()
            });
        }
        for path in paths {
            let root = path.canonicalize().unwrap_or(path);
            if !dirs.contains(&(tool, root.clone())) {
                dirs.push((tool, root))
            }
        }
    }
    Ok(dirs)
}
fn main() -> Result<()> {
    unsafe {
        libc::umask(0o077);
    }
    let op = env::args().nth(1).unwrap_or_default();
    if op == "ready" {
        let guard = File::open("meterd.lock")?;
        if guard.try_lock().is_ok() || fs::read_to_string("meterd.lock")?.is_empty() {
            std::process::exit(1)
        }
        return Ok(());
    }
    if !matches!(op.as_str(), "once" | "watch") {
        return Err("use once, watch or ready".into());
    }
    let mut guard = File::options()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open("meterd.lock")?;
    guard.try_lock()?;
    guard.set_len(0)?;
    let db = Connection::open("ledger.sqlite")?;
    db.busy_timeout(std::time::Duration::from_secs(4))?;
    db.execute_batch(include_str!("schema.sql"))?;
    watch::run(db, roots()?, op == "watch", &mut guard)
}
