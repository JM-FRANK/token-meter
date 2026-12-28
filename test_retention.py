"""Tests for immutable usage summaries and the installed collector's daily trigger."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import time
import unittest

import ledger
import migrate
import retention
from timestamps import epoch

BASE = Path(__file__).resolve().parent
DAY = retention.DAY
EDGE = epoch('2026-10-01T00:00:00Z')
NOW = EDGE + 90 * DAY + 3600


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript((BASE/'collector/src/schema.sql').read_text())

    def event(self, key, ts, model='claude-opus-5-6', uid='a'):
        self.db.execute("""INSERT INTO events VALUES('Claude',?,'root','s',?,?,?,4,30,3,5,1)""",
                        (key,uid,model,ts))

    def sample(self, ts, used, end):
        self.db.execute("INSERT OR IGNORE INTO samples VALUES('Claude','a','5 小时',?,?,?,'max_5x')",
                        (ts,used,end))

    def report(self, settings=None):
        return ledger.report(self.db, settings or {}, {}, [], NOW)

    def test_boundary_cost_inheritance_and_late_import(self):
        self.db.execute("INSERT INTO identities VALUES('Claude','s','a')")
        self.event('0',EDGE-2,uid='')
        self.event('1',EDGE-1,'unknown')
        self.event('2',EDGE)
        self.event('3',EDGE+1)
        before = self.report()
        self.db.commit()
        first = retention.maintain(self.db,{},NOW)
        self.assertEqual(first['events'],2)
        self.assertTrue(first['compacted'])
        self.assertEqual(before,self.report())
        self.assertEqual(self.db.execute('SELECT min(ts) FROM events').fetchone()[0],EDGE)
        self.assertEqual(self.db.execute('SELECT sum(unpriced) FROM daily').fetchone()[0],42)
        self.assertEqual(self.db.execute('SELECT count(*) FROM archived_ids WHERE length(id)=16').fetchone()[0],2)
        self.assertTrue(retention.maintain(self.db,{},NOW,automatic=True)['skipped'])
        self.event('new',EDGE-100)
        self.db.commit()
        self.assertFalse(retention.maintain(self.db,{},NOW+DAY)['compacted'])
        self.assertEqual(sum(sum(row[2:]) for row in self.report()['rows']),5*42)
        self.assertTrue(retention.maintain(self.db,{},NOW+31*DAY)['compacted'])
        self.assertEqual(self.db.execute('SELECT count(*) FROM events').fetchone()[0],0)

    def test_crossing_month_cycle_early_reset_dormancy_and_resume(self):
        for i in range(10):
            ts = EDGE-40+10*i
            self.sample(ts,i,EDGE+4000)
            if i:
                self.event(str(i),ts)
        for i in range(6):
            ts = EDGE+200+10*i
            self.sample(ts,i,EDGE+18200)
            if i:
                self.event('next'+str(i),ts)
        self.db.commit()
        expected = self.report()
        for gap in (0,1,2,32):
            retention.maintain(self.db,{},NOW+gap*DAY)
            self.assertEqual(expected,self.report())
        self.assertEqual(self.db.execute('SELECT count(*) FROM samples').fetchone()[0],0)
        self.sample(EDGE-30,1,EDGE+4000)
        self.assertEqual(self.db.execute('SELECT count(*) FROM samples').fetchone()[0],0)
        self.sample(NOW-10,1,NOW+17990)
        self.event('fresh',NOW-10)
        now = self.report()['accounts'][0]['refs']['5 小时']
        self.assertEqual(len(now['history']),3)
        self.assertEqual(now['current']['tokens'],42)

    def test_rollback_on_failed_delete(self):
        self.event('x',EDGE-1)
        self.sample(EDGE-1,13,EDGE+9000)
        self.db.executescript("""CREATE TRIGGER fail_delete BEFORE DELETE ON samples
            BEGIN SELECT RAISE(ABORT,'simulated failure'); END;""")
        expected = self.report()
        with self.assertRaises(sqlite3.IntegrityError):
            retention.maintain(self.db,{},NOW)
        self.assertEqual(self.report(),expected)
        for table in ('archived_ids','daily','retention','quota_history'):
            self.assertEqual(self.db.execute(f'SELECT count(*) FROM {table}').fetchone()[0],0)

    def test_legacy_import_after_pruning_does_not_duplicate(self):
        self.event('old', EDGE-1)
        self.db.commit()
        retention.maintain(self.db,{},NOW)
        with self.assertRaises(ValueError):
            migrate.merge(self.db,None)
        self.assertEqual(self.db.execute('SELECT sum(plain) FROM daily').fetchone()[0],4)

    def test_previous_cutoff_cannot_go_backwards(self):
        retention.maintain(self.db,{},NOW)
        with self.assertRaises(ValueError):
            retention.maintain(self.db,{},NOW-DAY)

    @unittest.skipUnless((BASE/'meterd').is_file(), 'make build first')
    def test_installed_watch_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root/'home'
            log = home/'.claude/projects/demo/a.jsonl'
            log.parent.mkdir(parents=True)
            for name in ['meterd','retention.py','ledger.py','migrate.py','sources.py','agy.py',
                         'pricing.py','timestamps.py','subscriptions.py','i18n.py']:
                shutil.copy2(BASE/name, root/name)
            def event(mid):
                return json.dumps(dict(type='assistant',timestamp='2001-12-12T12:00:00Z',
                    sessionId='s',requestId='r',message=dict(id=mid,
                    model='claude-opus-5-6',usage={'input_tokens':10,'output_tokens':1})))+'\n'
            log.write_text(event('a'))
            env = dict(HOME=str(home),PATH=os.environ['PATH'])
            def cmd(mode):
                return subprocess.run([root/'meterd',mode],cwd=root,env=env,capture_output=True,timeout=5)
            child = subprocess.Popen([root/'meterd','watch'],cwd=root,env=env,stdout=subprocess.DEVNULL)
            try:
                start=time.monotonic()
                while cmd('ready').returncode:
                    self.assertLess(time.monotonic()-start,10)
                    time.sleep(.05)
            finally:
                child.terminate()
                child.wait(timeout=5)
            db=sqlite3.connect(root/'ledger.sqlite')
            self.addCleanup(db.close)
            self.assertEqual(db.execute('SELECT sum(plain) FROM daily').fetchone()[0],10)
            # Simulate loss of the cursor and a rotated copy containing one new old event.
            db.execute('DELETE FROM progress')
            db.commit()
            log.write_text(event('a')+event('b'))
            self.assertEqual(cmd('once').returncode,0)
            self.assertEqual(db.execute('SELECT event FROM events').fetchall(),[('b:r',)])
            self.assertEqual(db.execute('SELECT count(*) FROM archived_ids').fetchone()[0],1)
