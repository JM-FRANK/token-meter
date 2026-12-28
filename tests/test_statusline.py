"""Smoke-test the installed executable with a private synthetic HOME and ledger."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import time
import unittest

from token_meter import ROOT
from token_meter.statusline import install, patch


class StatusLineTest(unittest.TestCase):
    @unittest.skipUnless((ROOT/'claude-sample').is_file(), 'build claude-sample with make build')
    def test_isolated_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root/'statusline.sh'
            helper = root/'claude-sample'
            shutil.copy2(ROOT/'claude-sample', helper)
            # Never load or run a real user's shell configuration in tests.
            text = """#!/usr/bin/env bash
input=$(cat)
printf '%s' "$input" > "$HOME/forwarded"
printf 'Demo | ctx 42%%'
"""
            script.write_text(text)
            script.chmod(0o755)
            (root/'.claude.json').write_text(json.dumps({'oauthAccount': {
                'accountUuid':'demo', 'organizationRateLimitTier':'default_claude_max_5x'}}))
            db = sqlite3.connect(root/'ledger.sqlite')
            self.addCleanup(db.close)
            db.executescript((ROOT/'collector/src/schema.sql').read_text())
            db.execute("INSERT INTO identities VALUES('Claude','demo-session','demo')")
            db.commit()
            t = int(time.time())
            raw = json.dumps({'session_id':'demo-session','model':{'display_name':'Demo'},
                'rate_limits':{'five_hour':{'used_percentage':13.5,'resets_at':t+1000},
                               'seven_day':{'used_percentage':27,'resets_at':t+20000}},
                'context_window':{'used_percentage':42,'total_input_tokens':60,'context_window_size':200},
                'workspace':{'current_dir':tmp},'unused':'PRIVATE-NOT-RECORDED'}).encode()

            def run():
                return subprocess.run([script], input=raw, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, check=True, cwd=root, timeout=4,
                    env={'HOME':tmp, 'PATH':'/usr/bin:/bin'})

            before = run()
            install(script, helper)
            install(script, helper)
            for _ in range(2):
                after = run()
                self.assertEqual((before.stdout,before.stderr), (after.stdout,after.stderr))
            self.assertIn(b'Demo', after.stdout)
            self.assertEqual((root/'forwarded').read_bytes(), raw)
            self.assertEqual(db.execute('SELECT period,used,reset,plan FROM samples ORDER BY used').fetchall(),
                [('5 小时',13.5,t+1000,'max_5x'),('每周',27,t+20000,'max_5x')])
            self.assertNotIn('PRIVATE-NOT-RECORDED', '\n'.join(db.iterdump()))
            helper.unlink()
            self.assertEqual(run().stdout,before.stdout)
            install(script,helper,True)
            self.assertEqual(script.read_text(),text)

    def test_no_guessing(self):
        with self.assertRaises(ValueError):
            patch('#!/bin/bash\ncat\n',ROOT/'claude-sample')
