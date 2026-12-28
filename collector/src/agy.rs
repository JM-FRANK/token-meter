// Only decode wire types needed by CortexStepMetadata and ChatModelMetadata.
use super::*;
use rusqlite::OpenFlags;
fn varint(buf: &mut &[u8]) -> Option<u64> {
    let mut val = 0;
    for shift in (0..64).step_by(7) {
        let (&byte, rest) = buf.split_first()?;
        *buf = rest;
        val |= ((byte & 127) as u64) << shift;
        if byte < 128 {
            return Some(val);
        }
    }
    None
}
fn get(mut buf: &[u8], field: u64) -> Option<(&[u8], i64)> {
    while !buf.is_empty() {
        let tag = varint(&mut buf)?;
        let mut val = 0;
        let len = match tag & 7 {
            0 => {
                val = varint(&mut buf)? as i64;
                0
            }
            1 => 8,
            2 => varint(&mut buf)? as usize,
            5 => 4,
            _ => return None,
        };
        let (bytes, rest) = buf.split_at_checked(len)?;
        if tag >> 3 == field {
            return Some((bytes, val));
        }
        buf = rest;
    }
    None
}
fn bytes(buf: &[u8], field: u64) -> &[u8] {
    get(buf, field).map_or(&[], |x| x.0)
}
fn num(buf: &[u8], field: u64) -> i64 {
    get(buf, field).map_or(0, |x| x.1)
}
fn key(u: &[u8]) -> String {
    let id = match bytes(u, 7) {
        [] => bytes(u, 11),
        v => v,
    };
    id.iter().take(256).map(|x| format!("{x:02x}")).collect()
}
pub fn collect(
    src: &Source,
    db: &Connection,
    st: &mut logs::State,
    offset: &mut i64,
) -> Result<()> {
    let input = Connection::open_with_flags(&src.path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
    input.execute_batch("PRAGMA cache_size=-192; BEGIN;")?;
    let last: i64 = input.query_row("SELECT ifnull(max(idx),-1) FROM steps", [], |r| r.get(0))?;
    if last + 1 < *offset {
        *offset = 0;
        st.gen_idx = 0
    }
    // The last steps may be updated after their initial insert.
    let mut q =
        input.prepare("SELECT idx,metadata FROM steps WHERE idx>=? AND metadata IS NOT NULL")?;
    let mut rows = q.query([(*offset - 32).max(0)])?;
    while let Some(row) = rows.next()? {
        let idx: i64 = row.get(0)?;
        let m = row.get_ref(1)?.as_blob()?;
        let u = bytes(m, 9);
        let vals = [2, 5, 4, 3].map(|k| num(u, k));
        if !vals.iter().any(|&x| x > 0) {
            continue;
        }
        let ts = num(bytes(m, 1), 1);
        if ts <= 0 {
            continue;
        }
        let mut id = key(u);
        if id.is_empty() {
            id = format!("{}/{idx}", src.sid)
        }
        let model = format!("agy-{}", num(u, 1));
        src.insert(db, &id, &src.sid, "", &model, ts as f64, vals, 0)?;
    }
    *offset = last + 1;
    if input.table_exists(None, "gen_metadata")? {
        let mut q =
            input.prepare("SELECT idx,data FROM gen_metadata WHERE idx>=? AND data IS NOT NULL")?;
        let mut rows = q.query([(st.gen_idx - 16).max(0)])?;
        while let Some(row) = rows.next()? {
            st.gen_idx = st.gen_idx.max(row.get::<_, i64>(0)? + 1);
            let chat = bytes(row.get_ref(1)?.as_blob()?, 1);
            let model = std::str::from_utf8(bytes(chat, 19)).unwrap_or("");
            let id = key(bytes(chat, 4));
            if !id.is_empty() && valid_model(model) {
                db.execute(
                    "UPDATE events SET model=? WHERE tool='agy' AND event=? AND model<>?",
                    params![model, id, model],
                )?;
            }
        }
    }
    Ok(())
}
