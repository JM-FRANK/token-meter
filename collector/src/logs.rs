use super::*;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::io::{BufRead, BufReader, Read, Seek, SeekFrom};
use time::{OffsetDateTime, format_description::well_known::Rfc3339};

#[derive(Default, Deserialize, Serialize)]
#[serde(default)]
pub struct State {
    owner: String,
    seen_meta: bool,
    plan: String,
    switched: bool,
    model: String,
    previous: Option<[i64; 5]>,
    pub gen_idx: i64,
    bad: u32,
}

fn stamp(raw: &str) -> Result<f64> {
    let t = OffsetDateTime::parse(raw, &Rfc3339)
        .or_else(|_| OffsetDateTime::parse(&format!("{raw}Z"), &Rfc3339))?;
    Ok(t.unix_timestamp_nanos() as f64 / 1e9)
}
fn s(v: &Value) -> &str {
    v.as_str().unwrap_or_default()
}
fn n(v: &Value) -> i64 {
    v.as_i64().unwrap_or(0).max(0)
}
fn usage(v: &Value) -> [i64; 5] {
    [
        n(&v["input_tokens"]),
        n(&v["cached_input_tokens"]),
        n(&v["cache_write_input_tokens"]),
        n(&v["output_tokens"]),
        n(&v["total_tokens"]),
    ]
}

#[derive(Deserialize, Default)]
#[serde(default, rename_all = "camelCase")]
struct Line {
    #[serde(rename = "type")]
    kind: String,
    session_id: Option<String>,
    account_uuid: Option<String>,
    request_id: Option<String>,
    uuid: Option<String>,
    timestamp: Option<String>,
    message: Option<Message>,
    payload: Option<Payload>,
}
#[derive(Deserialize, Default)]
#[serde(default)]
struct Message {
    id: Option<String>,
    model: Option<String>,
    usage: Value,
}
#[derive(Deserialize, Default)]
#[serde(default)]
struct Payload {
    #[serde(rename = "type")]
    kind: Option<String>,
    creator_account_id: Option<String>,
    model: Option<String>,
    info: Value,
    rate_limits: Value,
}

fn codex(src: &Source, db: &Connection, st: &mut State, e: Line) -> Result<()> {
    let Some(p) = e.payload else { return Ok(()) };
    match e.kind.as_str() {
        "session_meta" if !st.seen_meta => {
            st.seen_meta = true;
            st.owner = p.creator_account_id.unwrap_or_default();
        }
        "turn_context" => st.model = p.model.unwrap_or_default(),
        "event_msg" if p.kind.as_deref() == Some("token_count") => {}
        _ => return Ok(()),
    }
    if e.kind != "event_msg" {
        return Ok(());
    }
    let ts = stamp(e.timestamp.as_deref().unwrap_or(""))?;
    let rate = p.rate_limits;
    let plan = s(&rate["plan_type"]);
    if !plan.is_empty() {
        if st.plan.is_empty() {
            st.plan = plan.into()
        }
        st.switched |= st.plan != plan;
    }
    let uid = if st.switched { "" } else { &st.owner };
    if matches!(s(&rate["limit_id"]), "" | "codex") {
        for slot in ["primary", "secondary"] {
            let w = &rate[slot];
            let Some(used) = w["used_percent"].as_f64() else {
                continue;
            };
            let period = match n(&w["window_minutes"]) {
                300 => "5 小时".into(),
                10080 => "每周".into(),
                0 => slot.into(),
                x => format!("{x} 分钟"),
            };
            sample(
                db,
                src.tool,
                uid,
                &period,
                ts,
                used,
                w["resets_at"].as_f64(),
                &st.plan,
            )?;
        }
    }
    let total = &p.info["total_token_usage"];
    let last = &p.info["last_token_usage"];
    let mut vals = usage(last);
    let cumulative = usage(total);
    if total.as_object().is_some_and(|o| !o.is_empty()) {
        let prev = st.previous.replace(cumulative);
        if prev == Some(cumulative) {
            return Ok(());
        }
        if !last.as_object().is_some_and(|o| !o.is_empty()) {
            if let Some(old) = prev {
                if cumulative[4] < old[4] {
                    return Ok(());
                }
                vals = std::array::from_fn(|i| (cumulative[i] - old[i]).max(0));
            } else {
                vals = cumulative
            }
        }
    }
    let [input, read, write, out, _] = vals;
    let read = read.min(input);
    let write = write.min(input - read);
    if input + out > 0 {
        let key = format!(
            "{}:{:?}:{:?}",
            e.timestamp.unwrap_or_default(),
            cumulative,
            vals
        );
        src.insert(
            db,
            &key,
            &src.sid,
            uid,
            &st.model,
            ts,
            [input - read - write, read, write, out],
            0,
        )?;
    }
    Ok(())
}

fn claude(src: &Source, db: &Connection, st: &mut State, e: Line) -> Result<()> {
    let sid = e.session_id.as_deref().unwrap_or(&src.sid);
    if e.kind == "session-owner" {
        st.owner = e.account_uuid.unwrap_or_default();
        src.owner(db, sid, &st.owner)?;
    }
    if e.kind != "assistant" {
        return Ok(());
    }
    let Some(msg) = e.message else { return Ok(()) };
    let model = msg.model.unwrap_or_default();
    if model == "<synthetic>" {
        return Ok(());
    }
    let Some(id) = msg.id.or(e.uuid) else {
        return Ok(());
    };
    let key = format!("{}:{}", id, e.request_id.unwrap_or_default());
    let u = msg.usage;
    let vals = [
        n(&u["input_tokens"]),
        n(&u["cache_read_input_tokens"]),
        n(&u["cache_creation_input_tokens"]),
        n(&u["output_tokens"]),
    ];
    if vals.iter().any(|&x| x > 0) {
        let ts = stamp(e.timestamp.as_deref().unwrap_or(""))?;
        let long = n(&u["cache_creation"]["ephemeral_1h_input_tokens"]).min(vals[2]);
        src.insert(db, &key, sid, &st.owner, &model, ts, vals, long)?;
    }
    Ok(())
}

pub fn profile(src: &Source, db: &Connection) -> Result<()> {
    #[derive(Deserialize)]
    #[serde(rename_all = "camelCase")]
    struct Profile {
        cached_usage_utilization: Option<Value>,
        oauth_account: Option<Value>,
    }
    let profile: Profile = serde_json::from_reader(BufReader::new(File::open(&src.path)?))?;
    let Some(data) = profile.cached_usage_utilization else {
        return Ok(());
    };
    let uid = s(&data["accountUuid"]);
    let ts = n(&data["fetchedAtMs"]) as f64 / 1000.;
    let acct = profile.oauth_account.unwrap_or_default();
    let plan = if uid == s(&acct["accountUuid"]) {
        s(&acct["organizationRateLimitTier"]).trim_start_matches("default_claude_")
    } else {
        ""
    };
    if let Some(obj) = data["utilization"].as_object() {
        for (key, w) in obj {
            if !(key.starts_with("five_hour") || key.starts_with("seven_day")) {
                continue;
            }
            if let Some(used) = w["utilization_precise"]
                .as_f64()
                .or(w["utilization"].as_f64())
            {
                let period = key
                    .replace("five_hour", "5 小时")
                    .replace("seven_day", "每周")
                    .replace('_', " ");
                sample(
                    db,
                    "Claude",
                    uid,
                    &period,
                    ts,
                    used,
                    stamp(s(&w["resets_at"])).ok(),
                    plan,
                )?;
            }
        }
    }
    Ok(())
}

fn login(src: &Source, db: &Connection, st: &mut State, line: &[u8]) -> Result<()> {
    let line = String::from_utf8_lossy(line);
    if line.contains("server_oauth.go:")
        && let Some((_, user)) = line.split_once("] applyAuthResult: email=")
    {
        let user = user.split([',', ' ']).next().unwrap_or("");
        if user.contains('@') && user.len() < 256 {
            st.owner = user.to_lowercase()
        }
    }
    if let Some((_, id)) = line.split_once("] Created conversation ")
        && let Some(sid) = id.get(..36)
        && sid.bytes().all(|c| c.is_ascii_hexdigit() || c == b'-')
    {
        src.owner(db, sid, &st.owner)?;
    }
    Ok(())
}

pub fn read(
    src: &Source,
    db: &Connection,
    mut file: File,
    st: &mut State,
    offset: &mut i64,
) -> Result<()> {
    if *offset > 0 {
        file.seek(SeekFrom::Start((*offset - 1) as u64))?;
        let mut prev = [0];
        file.read_exact(&mut prev)?;
        if prev[0] != b'\n' {
            file.rewind()?;
            *offset = 0;
            *st = State::default();
        }
    }
    let mut buf = BufReader::with_capacity(65536, file);
    let mut line = Vec::new();
    loop {
        line.clear();
        // Stream oversized lines through serde, skipping payload text without buffering it.
        let start = *offset;
        let size = (&mut buf).take(524288).read_until(b'\n', &mut line)?;
        if size == 0 {
            break;
        }
        let complete = line.ends_with(b"\n");
        if !complete && size < 524288 {
            break;
        }
        *offset += size as i64;
        if src.tool == "agy" {
            if !complete {
                let len = file_line_tail(&mut buf)?;
                if len == 0 {
                    *offset = start;
                    break;
                }
                *offset += len as i64;
                continue;
            }
            login(src, db, st, &line)?;
            continue;
        }
        let head = &line[..line.len().min(384)];
        let wanted = if src.tool == "Codex" {
            [
                b"\"token_count\"".as_slice(),
                b"\"turn_context\"",
                b"\"session_meta\"",
            ]
            .iter()
            .any(|x| memchr::memmem::find(head, x).is_some())
        } else {
            !complete
                || memchr::memmem::find(&line, b"\"session-owner\"").is_some()
                || (memchr::memmem::find(&line, b"\"assistant\"").is_some()
                    && memchr::memmem::find(&line, b"\"usage\"").is_some())
        };
        let event: serde_json::Result<Line> = if !complete {
            let len = file_line_tail(&mut buf)?;
            if len == 0 {
                *offset = start;
                break;
            }
            *offset += len as i64;
            if !wanted {
                continue;
            }
            buf.seek(SeekFrom::Start(start as u64))?;
            serde_json::from_reader((&mut buf).take((*offset - start) as u64))
        } else if wanted {
            serde_json::from_slice(&line)
        } else {
            continue;
        };
        let event = match event {
            Ok(e) => e,
            Err(_) => {
                st.bad += 1;
                buf.seek(SeekFrom::Start(*offset as u64))?;
                continue;
            }
        };
        let result = if src.tool == "Codex" {
            codex(src, db, st, event)
        } else {
            claude(src, db, st, event)
        };
        if let Err(err) = result {
            if err.is::<time::error::Parse>() {
                st.bad += 1
            } else {
                return Err(err);
            }
        }
    }
    if st.bad > 0 {
        db.execute(
            "INSERT OR REPLACE INTO issues VALUES(?,?)",
            params![
                src.path.to_str(),
                format!("{} 跳过 {} 行格式异常的记录", src.tool, st.bad)
            ],
        )?;
    }
    Ok(())
}
fn file_line_tail(buf: &mut impl BufRead) -> std::io::Result<usize> {
    let mut total = 0;
    loop {
        let part = buf.fill_buf()?;
        if part.is_empty() {
            return Ok(0);
        }
        let end = memchr::memchr(b'\n', part);
        let size = end.map_or(part.len(), |i| i + 1);
        buf.consume(size);
        total += size;
        if end.is_some() {
            return Ok(total);
        }
    }
}
