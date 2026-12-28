use rusqlite::Connection;
use std::{
    fs::{self, File},
    io::Write,
    path::{Path, PathBuf},
    process::Command,
    time::{Duration, Instant},
};
struct Fixture(PathBuf);
impl Fixture {
    fn new(name: &str) -> Self {
        let p = std::env::temp_dir().join(format!("meter-{}-{name}", std::process::id()));
        fs::create_dir(&p).unwrap();
        Self(p)
    }
    fn write(&self, file: &str, text: &str) {
        let path = self.0.join(file);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        File::options()
            .append(true)
            .create(true)
            .open(path)
            .unwrap()
            .write_all(text.as_bytes())
            .unwrap();
    }
    fn cmd(&self) -> Command {
        let mut c = Command::new(env!("CARGO_BIN_EXE_meterd"));
        c.current_dir(&self.0)
            .env("HOME", &self.0)
            .env_remove("CODEX_HOME")
            .env_remove("CLAUDE_CONFIG_DIR");
        c
    }
    fn once(&self) {
        assert!(self.cmd().arg("once").status().unwrap().success())
    }
    fn db(&self) -> Connection {
        Connection::open(self.0.join("ledger.sqlite")).unwrap()
    }
    fn count(&self, sql: &str) -> i64 {
        self.db().query_row(sql, [], |r| r.get(0)).unwrap()
    }
}
impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}
const META: &str = r#"{"type":"session_meta","payload":{"creator_account_id":"alpha"}}
{"type":"turn_context","payload":{"model":"gpt-6.2-sol"}}
"#;
fn count(total: i64, plan: &str) -> String {
    serde_json::json!({"type":"event_msg","timestamp":format!("2026-12-01T08:59:{total:02}+09:00"),"payload":{"type":"token_count",
 "rate_limits":{"primary":{"used_percent":10,"window_minutes":10080,"resets_at":1800000000},"plan_type":plan},
 "info":{"total_token_usage":{"total_tokens":total},"last_token_usage":{"input_tokens":10,"cached_input_tokens":6,"output_tokens":3,"reasoning_output_tokens":1,"cache_write_input_tokens":2}}}}).to_string()+"\n"
}
#[test]
fn restart_truncation_switch() {
    let f = Fixture::new("rotate");
    let p = ".codex/sessions/a.jsonl";
    let a = count(13, "plus");
    f.write(p, META);
    f.write(p, &a);
    f.write(p, &a);
    f.write(p, "{");
    f.once();
    f.once();
    assert_eq!(
        f.count("select sum(plain+cached+written+output) from events"),
        13
    );
    f.write(p, &count(26, "prolite")[1..]);
    f.once();
    assert_eq!(f.count("select count(*) from events where account=''"), 1);
    assert_eq!(
        f.count("select count(*) from samples where period='每周'"),
        1
    );
    assert_eq!(f.count("select count(*) from events where model='gpt-6.2-sol' and plain=2 and written=2 and date(ts,'unixepoch')='2026-11-30'"),2);
    fs::write(f.0.join(p), format!("{META}{}", count(39, "plus"))).unwrap();
    f.once();
    fs::remove_file(f.0.join(p)).unwrap();
    f.once();
    assert_eq!(f.count("select count(*) from events"), 3);
}
#[test]
fn claude_stream() {
    let f = Fixture::new("claude");
    let path = ".claude/projects/test/a.jsonl";
    f.write(
        path,
        "{\"type\":\"session-owner\",\"sessionId\":\"s\",\"accountUuid\":\"abc\"}\n",
    );
    for i in [1, 3, 2] {
        let data = serde_json::json!({"sessionId":"s","type":"assistant","timestamp":"2026-12-12T14:30:00Z","requestId":"r","message":{"id":"id","model":"claude-opus-5-6","content":"PRIVATE".repeat(100000),"usage":{"input_tokens":10,"cache_read_input_tokens":5,"cache_creation_input_tokens":2,"cache_creation":{"ephemeral_1h_input_tokens":2},"output_tokens":i}}});
        f.write(path, &format!("{data}\n"));
    }
    f.write(".claude.json",r#"{"cachedUsageUtilization":{"accountUuid":"abc","fetchedAtMs":100000,"utilization":{"five_hour":{"utilization_precise":4.5,"resets_at":"2026-12-12T12:34:00Z"}}}}"#);
    f.once();
    assert_eq!(
        f.count("select sum(output) from events where account='abc' and long_write=2"),
        3
    );
    assert_eq!(f.count("select count(*) from samples where used=4.5"), 1);
    assert!(
        !fs::read(f.0.join("ledger.sqlite"))
            .unwrap()
            .windows(7)
            .any(|s| s == b"PRIVATE")
    );
}
#[test]
fn agy_step() {
    let f = Fixture::new("agy");
    let sid = "11111111-aaaa-bbbb-cccc-111111111111";
    f.write(".gemini/antigravity-cli/log/cli-a.log",&format!("server_oauth.go:123] applyAuthResult: email=x@example.org, method=user\nlog] Created conversation {sid}\n"));
    let p = format!(".gemini/antigravity-cli/conversations/{sid}.db");
    f.write(&p, "");
    let db = Connection::open(f.0.join(p)).unwrap();
    db.execute_batch("CREATE TABLE steps(idx integer primary key,metadata blob); INSERT INTO steps VALUES(0,x'0a0208644a0c100a1806200228043a024142');").unwrap();
    f.once();
    f.once();
    assert_eq!(
        f.count("select sum(plain+cached+written+output) from events"),
        22
    );
    assert_eq!(f.count("select count(*) from identities"), 1);
}
fn metrics(p: &Path) -> (f64, u64, u64) {
    let stat = fs::read_to_string(p.join("stat")).unwrap();
    let fields = stat.split_whitespace().collect::<Vec<_>>();
    let ticks = fields[13].parse::<u64>().unwrap() + fields[14].parse::<u64>().unwrap();
    let rss = fs::read_to_string(p.join("status"))
        .unwrap()
        .lines()
        .find(|l| l.starts_with("VmRSS:"))
        .unwrap()
        .split_whitespace()
        .nth(1)
        .unwrap()
        .parse()
        .unwrap();
    let reads = fs::read_to_string(p.join("io"))
        .unwrap()
        .lines()
        .next()
        .unwrap()
        .split_whitespace()
        .nth(1)
        .unwrap()
        .parse()
        .unwrap();
    (
        ticks as f64 / unsafe { libc::sysconf(libc::_SC_CLK_TCK) } as f64,
        rss,
        reads,
    )
}
#[test]
#[ignore]
fn budget() {
    let f = Fixture::new("budget");
    for i in 0..1500 {
        f.write(&format!(".codex/sessions/{}/s{i}.jsonl", i / 3), META)
    }
    let wal_path = ".gemini/antigravity-cli/conversations/wal.db";
    f.write(wal_path, "");
    let writer = Connection::open(f.0.join(wal_path)).unwrap();
    writer
        .execute_batch(
            "PRAGMA journal_mode=WAL; CREATE TABLE steps(idx integer primary key,metadata blob);",
        )
        .unwrap();
    let mut child = f.cmd().arg("watch").spawn().unwrap();
    let p = PathBuf::from(format!("/proc/{}", child.id()));
    let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        let start = Instant::now();
        while !f.cmd().arg("ready").output().unwrap().status.success() {
            assert!(start.elapsed().as_secs() < 10);
            std::thread::sleep(Duration::from_millis(50))
        }
        writer
            .execute_batch("INSERT INTO steps VALUES(0,x'0a0208644a0c100a1806200228043a024142');")
            .unwrap();
        while f.count("select count(*) from events where tool='agy'") != 1 {
            assert!(start.elapsed().as_secs() < 10);
            std::thread::sleep(Duration::from_millis(30))
        }
        std::thread::sleep(Duration::from_millis(800));
        let a = metrics(&p);
        std::thread::sleep(Duration::from_secs(4));
        let b = metrics(&p);
        let begin = Instant::now();
        let mut peak = b.1;
        let mut delay = 0;
        let path = ".codex/sessions/new/sub/file.jsonl";
        for i in 1..=20 {
            let at = Instant::now();
            if i == 1 {
                f.write(path, META)
            }
            f.write(
                path,
                &format!(
                    "{{\"type\":\"response_item\",\"payload\":\"{}\"}}\n{}",
                    "x".repeat(65536),
                    count(i, "plus")
                ),
            );
            while f.count("select count(*) from events where tool='Codex'") != i {
                assert!(at.elapsed().as_secs() < 10);
                peak = peak.max(metrics(&p).1);
                std::thread::sleep(Duration::from_millis(10));
            }
            delay = delay.max(at.elapsed().as_millis());
            std::thread::sleep(Duration::from_millis(300));
        }
        let end = metrics(&p);
        let cpu = (end.0 - b.0) / begin.elapsed().as_secs_f64() * 100.;
        println!(
            "idle_kib={} idle_cpu_seconds={} idle_read_bytes={} active_peak_kib={} cpu_pct={:.3} max_ms={} post_kib={}",
            b.1,
            b.0 - a.0,
            b.2 - a.2,
            peak,
            cpu,
            delay,
            end.1
        );
        assert!(
            b.1 <= 4882
                && end.1 <= 4882
                && peak <= 19531
                && cpu <= 1.
                && delay <= 10000
                && b.2 == a.2
        );
    }));
    let _ = child.kill();
    let _ = child.wait();
    result.unwrap();
}

#[test]
fn archived_replay() {
    use sha2::{Digest, Sha256};
    let f = Fixture::new("archived-replay");
    let p = ".codex/sessions/a.jsonl";
    f.write(p, META);
    f.write(p, &count(13, "plus"));
    f.once();
    let db = f.db();
    let event: String = db
        .query_row("SELECT event FROM events", [], |r| r.get(0))
        .unwrap();
    let digest = Sha256::digest(format!("Codex\0{event}").as_bytes());
    db.execute("INSERT INTO archived_ids VALUES(?)", [&digest[..16]])
        .unwrap();
    db.execute_batch("INSERT INTO retention VALUES(1,1800000000,0,0); DELETE FROM events; DELETE FROM samples; DELETE FROM progress;").unwrap();
    f.write(p, &count(26, "plus"));
    f.once();
    assert_eq!(f.count("SELECT count(*) FROM events"), 1);
    assert_eq!(f.count("SELECT count(*) FROM samples"), 0);
}
