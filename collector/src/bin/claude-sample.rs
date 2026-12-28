// One short-lived invocation per Claude status line. Never store the input JSON.
use rusqlite::{Connection, OpenFlags, OptionalExtension, params};
use serde::Deserialize;
use serde_json::Value;
use std::{
    env, fs,
    io::{self, Read},
    path::Path,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

#[derive(Deserialize)]
struct Status {
    session_id: String,
    rate_limits: Option<Value>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Profile {
    oauth_account: Option<Account>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Account {
    account_uuid: String,
    organization_rate_limit_tier: Option<String>,
}

fn record(db: &Connection, status: Status, account: Account, now: f64) -> Result<()> {
    let Some(limits) = status.rate_limits else {
        return Ok(());
    };
    let uid = account.account_uuid;
    if uid.is_empty() || status.session_id.is_empty() {
        return Ok(());
    }
    // Never infer ownership from the globally selected profile alone. Old sessions
    // may remain open after a switch, even between accounts with the same plan.
    let owner: Option<String> = db
        .query_row(
            "SELECT min(account) FROM identities WHERE tool='Claude' AND sid=? HAVING count(*)=1",
            [&status.session_id],
            |r| r.get(0),
        )
        .optional()?;
    if owner.as_deref() != Some(&uid) {
        return Ok(());
    }
    let tier = account.organization_rate_limit_tier.unwrap_or_default();
    let plan = tier.trim_start_matches("default_claude_");
    let tx = db.unchecked_transaction()?;
    for (key, period) in [("five_hour", "5 小时"), ("seven_day", "每周")] {
        let window = &limits[key];
        let (Some(used), Some(reset)) = (
            window["used_percentage"].as_f64(),
            window["resets_at"].as_f64(),
        ) else {
            continue;
        };
        if !(0.0..=100.0).contains(&used) || reset <= now || reset > now + 8.0 * 86400.0 {
            continue;
        }
        let last:Option<(f64,f64,Option<f64>)>=tx.query_row(
            "SELECT ts,used,reset FROM samples WHERE tool='Claude' AND account=? AND period=? ORDER BY ts DESC LIMIT 1",
            params![uid,period],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional()?;
        if let Some((ts, old, Some(end))) = last {
            // Redraws repeat the same response. Ignore obsolete responses from
            // another session and coalesce unchanged readings for 30 seconds.
            if reset < end - 90.0
                || ((reset - end).abs() <= 90.0 && (used < old || (used == old && now - ts < 30.0)))
            {
                continue;
            }
        }
        tx.execute(
            "INSERT OR IGNORE INTO samples VALUES('Claude',?,?,?,?,?,?)",
            params![uid, period, now, used, reset, plan],
        )?;
    }
    tx.commit()?;
    Ok(())
}

fn run() -> Result<()> {
    let mut bytes = Vec::new();
    io::stdin().lock().take(262145).read_to_end(&mut bytes)?;
    if bytes.len() > 262144 {
        return Ok(());
    }
    let status: Status = serde_json::from_slice(&bytes)?;
    if status.rate_limits.is_none() {
        return Ok(());
    }
    let profile = match env::var_os("CLAUDE_CONFIG_DIR").filter(|s| !s.is_empty()) {
        Some(dir) => Path::new(&dir).join(".claude.json"),
        None => Path::new(&env::var_os("HOME").ok_or("no home")?).join(".claude.json"),
    };
    let profile: Profile = serde_json::from_slice(&fs::read(profile)?)?;
    let Some(account) = profile.oauth_account else {
        return Ok(());
    };
    let path = env::current_exe()?.with_file_name("ledger.sqlite");
    let db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_WRITE)?;
    db.busy_timeout(Duration::from_millis(30))?;
    record(
        &db,
        status,
        account,
        SystemTime::now().duration_since(UNIX_EPOCH)?.as_secs_f64(),
    )
}

fn main() {
    // No diagnostic output on Claude's display stream.
    if run().is_err() {
        std::process::exit(1)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    fn fixture() -> Connection {
        let db = Connection::open_in_memory().unwrap();
        db.execute_batch(include_str!("../schema.sql")).unwrap();
        db.execute("INSERT INTO identities VALUES('Claude','s','alice')", [])
            .unwrap();
        db
    }
    fn submit(db: &Connection, uid: &str, t: f64, limits: Value) {
        let status = Status {
            session_id: "s".into(),
            rate_limits: Some(limits),
        };
        let account = Account {
            account_uuid: uid.into(),
            organization_rate_limit_tier: Some("default_claude_max_5x".into()),
        };
        record(db, status, account, t).unwrap();
    }
    fn count(db: &Connection) -> i64 {
        db.query_row("SELECT count(*) FROM samples", [], |r| r.get(0))
            .unwrap()
    }
    #[test]
    fn independent_windows_redraw_and_stale() {
        let db = fixture();
        let both = json!({"five_hour":{"used_percentage":0,"resets_at":15000},"seven_day":{"used_percentage":12.5,"resets_at":550000}});
        submit(&db, "alice", 100., both.clone());
        submit(&db, "alice", 102., both.clone());
        assert_eq!(count(&db), 2);
        submit(
            &db,
            "alice",
            103.,
            json!({"five_hour":{"used_percentage":1.25,"resets_at":15000}}),
        );
        submit(&db, "alice", 104., both);
        assert_eq!(count(&db), 3);
        submit(
            &db,
            "alice",
            15100.,
            json!({"five_hour":{"used_percentage":0,"resets_at":33100}}),
        );
        assert_eq!(count(&db), 4);
        assert_eq!(
            db.query_row(
                "SELECT used FROM samples WHERE plan='max_5x' AND period='每周'",
                [],
                |r| r.get::<_, f64>(0)
            )
            .unwrap(),
            12.5
        );
    }
    #[test]
    fn mismatched_and_ambiguous_owners() {
        let db = fixture();
        let v = json!({"five_hour":{"used_percentage":14,"resets_at":18000}});
        submit(&db, "bob", 10., v.clone());
        db.execute("INSERT INTO identities VALUES('Claude','s','bob')", [])
            .unwrap();
        submit(&db, "alice", 11., v.clone());
        db.execute("DELETE FROM identities", []).unwrap();
        submit(&db, "alice", 12., v);
        assert_eq!(count(&db), 0);
    }
    #[test]
    fn invalid_expired_and_missing() {
        let db = fixture();
        submit(
            &db,
            "alice",
            10.,
            json!({"five_hour":{"used_percentage":101,"resets_at":101},"seven_day":{"used_percentage":80,"resets_at":9}}),
        );
        submit(
            &db,
            "alice",
            11.,
            json!({"five_hour":{"used_percentage":20},"seven_day":{"resets_at":1000}}),
        );
        assert_eq!(count(&db), 0);
    }
}
