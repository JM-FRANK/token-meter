PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA cache_size=-512;
PRAGMA wal_autocheckpoint=256;
CREATE TABLE IF NOT EXISTS events(
 tool TEXT, event TEXT, root TEXT, sid TEXT, account TEXT, model TEXT, ts REAL,
 plain INTEGER, cached INTEGER, written INTEGER, output INTEGER, long_write INTEGER,
 PRIMARY KEY(tool,event)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS samples(
 tool TEXT, account TEXT, period TEXT, ts REAL, used REAL, reset REAL, plan TEXT,
 PRIMARY KEY(tool,account,period,ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS progress(
 path TEXT PRIMARY KEY, inode INTEGER, offset INTEGER, modified INTEGER, state TEXT);
CREATE TABLE IF NOT EXISTS identities(
 tool TEXT, sid TEXT, account TEXT, PRIMARY KEY(tool,sid,account)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS issues(path TEXT PRIMARY KEY, reason TEXT);
CREATE TABLE IF NOT EXISTS archived_ids(id BLOB PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS daily(
 day TEXT, tool TEXT, account TEXT, model TEXT,
 plain INTEGER, cached INTEGER, written INTEGER, output INTEGER, cost REAL, unpriced INTEGER,
 PRIMARY KEY(day,tool,account,model)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS quota_history(
 tool TEXT, account TEXT, period TEXT, state TEXT NOT NULL,
 PRIMARY KEY(tool,account,period)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS retention(
 id INTEGER PRIMARY KEY CHECK(id=1), cutoff INTEGER NOT NULL, compacted INTEGER NOT NULL,
 pending INTEGER NOT NULL DEFAULT 0);
-- Samples for closed history cannot be reapplied after rotation or cursor loss.
CREATE TRIGGER IF NOT EXISTS skip_archived_samples BEFORE INSERT ON samples
 WHEN NEW.ts < (SELECT cutoff FROM retention WHERE id=1)
 BEGIN SELECT RAISE(IGNORE); END;
