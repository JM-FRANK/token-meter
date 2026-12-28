"""Merge a read-only v1 index into the current ledger. Run after the first meterd once."""
import argparse
import json
import os
import sqlite3
import zlib

from . import ROOT
from .i18n import say


def snapshots(db, tool, uid, plan, ts, windows):
    if uid and ts:
        db.executemany('INSERT OR IGNORE INTO samples VALUES(?,?,?,?,?,?,?)',
                       [(tool, uid, key, ts, used, reset, plan)
                        for key, (used, reset) in windows.items()])


def merge(db, old):
    db.execute('CREATE TABLE IF NOT EXISTS labels(tool,account,label,PRIMARY KEY(tool,account))')
    db.execute('CREATE TABLE IF NOT EXISTS imported(version INTEGER PRIMARY KEY)')
    if db.execute('SELECT 1 FROM imported WHERE version=1').fetchone():
        return 0
    # The v1 Codex records lack the event key, so a previously archived
    # request cannot be matched reliably against its compact identity.
    if (db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='archived_ids'").fetchone()
            and db.execute('SELECT 1 FROM archived_ids LIMIT 1').fetchone()):
        raise ValueError('Archived records cannot be matched against the old index. Migrate in a copy that has not been archived yet.')
    # v1 has no cumulative counters. Match the precise time and all four fields.
    db.execute('CREATE TEMP TABLE seen AS SELECT round(ts*1000000) t,plain,cached,written,output '
               "FROM events WHERE tool='Codex'")
    db.execute('CREATE INDEX temp.lookup ON seen(t,plain,cached,written,output)')
    db.executemany("INSERT OR IGNORE INTO labels VALUES('Codex',?,?)",
                   old.execute('SELECT * FROM codex_labels'))
    db.executemany("INSERT OR IGNORE INTO identities VALUES('agy',?,?)",
                   old.execute('SELECT * FROM owners'))
    for tool, uid, plan, ts, windows in old.execute('SELECT * FROM quotas'):
        snapshots(db, tool, uid, plan, ts, json.loads(windows))

    inserted = 0
    def keep(key, session, account, stamp, counts):
        nonlocal inserted
        inserted += db.execute("INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,'',?,?,?,?,?,0)",
                               (tool, key, root, session, account, stamp, *counts)).rowcount

    for tool, root, sid, blob in old.execute('SELECT tool,root,sid,data FROM files'):
        data = json.loads(zlib.decompress(blob))
        if tool == 'Codex':
            _, _, rows, quotas = data
            for uid, plan, ts, windows in quotas:
                snapshots(db, tool, uid, plan, ts, windows)
            for ts, uid, _, *counts in rows:
                key = round(ts*1e6)
                if not db.execute('SELECT 1 FROM seen WHERE t=? AND plain=? AND cached=? AND written=? AND output=?',
                                  (key, *counts)).fetchone():
                    keep(f'legacy:{key}:{counts}', sid, uid, ts, counts)
        elif tool == 'Claude':
            owners, rows = data
            db.executemany("INSERT OR IGNORE INTO identities VALUES('Claude',?,?)", owners)
            for mid, rid, ts, session, uid, *counts in rows:
                keep(f'{mid}:{rid or ""}', session, uid, ts, counts)
        else:
            for key, ts, *counts in data:
                keep(key, sid, '', ts, counts)
    db.execute('INSERT INTO imported VALUES(1)')
    return inserted


def main():
    argparse.ArgumentParser(description=say('Import usage.sqlite, an index from before 0.1.0.',
                                            '导入 0.1.0 之前的索引 usage.sqlite。')).parse_args()
    os.umask(0o077)
    with sqlite3.connect((ROOT/'usage.sqlite').as_uri()+'?mode=ro', uri=True) as old, \
            sqlite3.connect((ROOT/'ledger.sqlite').as_uri()+'?mode=rw', uri=True) as db:
        db.execute('BEGIN IMMEDIATE')
        print('Recovered records:', merge(db, old))
