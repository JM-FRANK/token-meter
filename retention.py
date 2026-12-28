"""Compact closed UTC days and preserve lifetime usage, costs and quota results."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
from datetime import UTC, datetime

import ledger
import subscriptions
from i18n import say

BASE = Path(__file__).resolve().parent
DAY = 86400
DAYS = 90


def boundary(now):
    return (int(now)//DAY - DAYS) * DAY


def counts(db, cutoff):
    return {table:db.execute(f'SELECT count(*) FROM {table} WHERE ts < ?', (cutoff,)).fetchone()[0]
            for table in ('events','samples')}


def archived_id(tool, event):
    # Must match Source::insert. Never persist raw Codex counter keys in the archive.
    return hashlib.sha256(f'{tool}\0{event}'.encode()).digest()[:16]


def freeze(db, settings, cutoff, now):
    # Include the complete crossing week while its raw rows still exist.
    # Reading an extra day also covers small reset timestamp fluctuations.
    horizon = cutoff + 8*DAY
    last_reset = db.execute('SELECT max(reset) FROM samples WHERE ts<?', (cutoff,)).fetchone()[0]
    if last_reset and last_reset > horizon:
        horizon = last_reset + DAY
    if horizon >= now:
        raise ValueError('A long quota window is still open. Raw data was kept.')
    totals, local, _ = ledger.activity(db, settings, cutoff=cutoff, horizon=horizon)
    samples, archives = ledger.streams(db, horizon)
    for (tool, uid), streams in samples.items():
        for name, points in streams.items():
            if not points:
                continue
            old = archives.get((tool,uid,name), {})
            scope = (tool, uid, ledger.period_scope(tool, name))
            state = subscriptions.summarize(points, local[scope], now, name,
                                             archived=old, freeze_before=cutoff)
            last = next((p for p in reversed(points) if p[0] < cutoff), old.get('last'))
            if not last and not state['history']:
                continue
            # Keep one terminal reading per stream, including a dormant account
            # whose most recent quota will no longer be in the live table.
            state['last'] = last or points[0]
            db.execute('INSERT OR REPLACE INTO quota_history VALUES(?,?,?,?)',
                       (tool,uid,name,json.dumps(state,separators=(',',':'),allow_nan=False)))

    expected = db.execute('SELECT coalesce(sum(plain),0),coalesce(sum(cached),0),'
                          'coalesce(sum(written),0),coalesce(sum(output),0) FROM events WHERE ts<?',
                          (cutoff,)).fetchone()
    if expected != tuple(sum(row[i] for row in totals.values()) for i in range(4)):
        raise ValueError('Archived totals do not match')
    db.executemany('''INSERT INTO daily VALUES(?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(day,tool,account,model) DO UPDATE SET
        plain=plain+excluded.plain, cached=cached+excluded.cached,
        written=written+excluded.written, output=output+excluded.output,
        cost=cost+excluded.cost, unpriced=unpriced+excluded.unpriced''',
        ((day,tool,uid,model,*values) for (day,(tool,uid),model),values in totals.items()))
    ids = db.execute('SELECT tool,event FROM events WHERE ts<?', (cutoff,))
    db.executemany('INSERT INTO archived_ids VALUES(?)',
                   ((archived_id(tool,event),) for tool,event in ids))
    return len(totals)


def maintain(db, settings, now=None, *, automatic=False, compact=True):
    """Commit aggregates, dedup identities, cutoff and deletion atomically."""
    now = time.time() if now is None else now
    cutoff = boundary(now)
    if not ledger.has_archive(db):
        db.executescript((BASE/'collector/src/schema.sql').read_text())
    result = {'before_utc': datetime.fromtimestamp(cutoff, UTC).date().isoformat()}
    with db:
        db.execute('BEGIN IMMEDIATE')
        previous, last, pending = db.execute(
            'SELECT cutoff,compacted,pending FROM retention WHERE id=1').fetchone() or (0,0,0)
        if previous > cutoff:
            raise ValueError('The clock is behind the archive cutoff. Nothing was deleted.')
        if automatic and previous == cutoff:
            return {**result, 'skipped': True}
        expired = counts(db, cutoff)
        result.update(expired)
        if any(expired.values()):
            result['daily_groups'] = freeze(db, settings, cutoff, now)
            for table, n in expired.items():
                removed = db.execute(f'DELETE FROM {table} WHERE ts<?', (cutoff,)).rowcount
                if removed != n:
                    raise ValueError('Archived row counts do not match')
            pending = 1
        db.execute('INSERT OR REPLACE INTO retention VALUES(1,?,?,?)',(cutoff,last,pending))
        db.execute("DELETE FROM issues WHERE path=':retention:'")
    # VACUUM is intentionally outside the rollup transaction. A failed vacuum
    # leaves a valid ledger and a pending marker for the next maintenance run.
    result['compacted'] = False
    if compact and pending and now-last >= 30*DAY:
        db.execute('VACUUM')
        with db:
            db.execute('UPDATE retention SET compacted=?,pending=0 WHERE id=1', (int(now),))
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        result['compacted'] = True
    return result


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--apply', action='store_true', help=say('archive now instead of only previewing', '执行归档，默认只预览'))
    mode.add_argument('--auto', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    execute = args.apply or args.auto
    path = (BASE/'ledger.sqlite').as_uri() + ('?mode=rw' if execute else '?mode=ro')
    try:
        db = sqlite3.connect(path, uri=True, timeout=4)
        try:
            db.execute('PRAGMA cache_size=-512')
            if execute:
                config = BASE/'accounts.json'
                settings = json.loads(config.read_text()) if config.exists() else {}
                result = maintain(db, settings, automatic=args.auto)
            else:
                cutoff = boundary(time.time())
                result = dict(preview=True, before_utc=datetime.fromtimestamp(cutoff,UTC).date().isoformat(),
                              **counts(db, cutoff))
        finally:
            db.close()
    except (OSError, ValueError, sqlite3.Error, TypeError, AttributeError, OverflowError) as exc:
        parser.exit(1, say(
            f'Archiving did not finish ({type(exc).__name__}). Check the database, settings and free disk space.\n',
            f'归档或回收未完成 ({type(exc).__name__})，请检查数据库、配置与可用磁盘空间。\n'))
    print(json.dumps(result))


if __name__ == '__main__':
    main()
