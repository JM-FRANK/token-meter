import base64
import io
import json
import os
import sqlite3
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import agy
import i18n
import meter
import sources


def jsonl(path, events):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(''.join(json.dumps(e) + '\n' for e in events))


def count(plan, cumulative, timestamp, percent):
    usage = {'input_tokens': 10, 'cached_input_tokens': 6, 'output_tokens': 3,
             'reasoning_output_tokens': 1, 'total_tokens': 13}
    return {'type': 'event_msg', 'timestamp': timestamp, 'payload': {
        'type': 'token_count', 'info': {'total_token_usage': {'total_tokens': cumulative},
                                       'last_token_usage': usage},
        'rate_limits': {'plan_type': plan, 'primary': {
            'window_minutes': 10080, 'used_percent': percent, 'resets_at': 1798400000}}}}


class UsageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = meter.cache(':memory:')
        self.addCleanup(self.db.close)
        self.warnings = Counter()

    def scan(self, tool, settings=None):
        meter.sync(self.db, tool, self.root, self.warnings)
        data = meter.report(self.db, settings or {}, {(tool, str(self.root)): ''}, {}, self.warnings)
        self.assertFalse(data['warnings'])
        return data

    def test_switch_duplicate_reset_and_timezone(self):
        early, late = '2026-12-01T08:59:59+09:00', '2026-12-01T00:00:00Z'
        path = self.root / 'sessions/a.jsonl'
        jsonl(path, [
            {'type': 'session_meta', 'payload': {'id': 'a', 'creator_account_id': 'first'}},
            {'type': 'session_meta', 'payload': {'id': 'parent', 'creator_account_id': 'other'}},
            count('plus', 13, early, 1), count('plus', 13, early, 2),
            count('prolite', 26, late, 3), count('plus', 13, late, 4)])
        data = self.scan('Codex')
        self.assertEqual(data['rows'], [['2026-11-30', 0, 4, 6, 0, 3], ['2026-12-01', 1, 8, 12, 0, 6]])
        self.assertEqual(data['accounts'][0]['name'], 'first')
        self.assertEqual(data['accounts'][0]['windows']['每周'][0], 2)
        self.assertTrue(data['accounts'][1]['unknown'])
        self.assertEqual(self.scan('Codex')['rows'], data['rows'])
        self.assertEqual(data['timezone'], 'UTC')
        self.assertEqual(sum(meter.monthly_totals(data, '2026-11').values()), 13)
        self.assertEqual(sum(meter.monthly_totals(data, '2026-12').values()), 26)

    def test_codex_masked_current_and_saved_accounts(self):
        def profile(uid, email):
            data = {'iss': 'https://auth.openai.com', 'email': email, 'email_verified': True,
                    'https://api.openai.com/auth': {'chatgpt_account_id': uid}}
            payload = base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip('=')
            return {'tokens': {'account_id': uid, 'id_token': f'test.{payload}.test'}}

        current = profile('account-1', 'alice@example.org')
        saved = profile('account-2', 'bobby@example.org')
        self.assertIsNone(sources.codex_identity('account-1', saved['tokens']['id_token']))
        self.assertIsNone(sources.codex_identity('account-1', 'invalid'))
        for uid in ('account-1', 'account-2'):
            jsonl(self.root / 'sessions' / (uid + '.jsonl'), [
                {'type': 'session_meta', 'payload': {'id': uid, 'creator_account_id': uid}},
                count('plus', 13, '2026-12-01T00:00:00Z', 10)])
        auth = self.root / 'auth.json'
        auth.write_text(json.dumps(current))
        switch = self.root / '.cc-switch/cc-switch.db'
        switch.parent.mkdir()
        conn = sqlite3.connect(switch)
        conn.execute('CREATE TABLE providers(app_type, category, settings_config)')
        conn.execute("INSERT INTO providers VALUES('codex','official',?)",
                     (json.dumps({'auth': saved}),))
        conn.commit()
        conn.close()
        with patch.object(meter, 'HOME', self.root), patch.object(meter, 'TOOLS', {'Codex': self.root}), \
             patch.dict('os.environ', {'CODEX_HOME': str(self.root)}):
            data = meter.collect(self.db, {})
            self.assertEqual([a['name'] for a in data['accounts']], ['al••ce@example.org', 'bo••by@example.org'])
            for secret in ('alice@example.org', 'bobby@example.org', saved['tokens']['id_token']):
                self.assertNotIn(secret, meter.render_html(data))
                self.assertNotIn(secret, '\n'.join(self.db.iterdump()))
            auth.unlink()
            switch.unlink()
            self.assertEqual(meter.collect(self.db, {})['accounts'], data['accounts'])

    def test_claude_subagents_collision_dedup_and_retention(self):
        for session in ['s1','s2']:
            folder = self.root / 'projects/p'
            jsonl(folder / (session+'.jsonl'), [{'type':'session-owner','sessionId':session,'accountUuid':session}])
            event = {'type':'assistant','timestamp':'2026-12-02T00:00:00Z','sessionId':session,
                     'requestId':session, 'message': {'id':session,'usage': {
                         'input_tokens':2,'output_tokens':1,'cache_creation_input_tokens':3,
                         'cache_read_input_tokens':5}}}
            path = folder / session / 'subagents/agent-identical.jsonl'
            jsonl(path, [event,event])
        data = self.scan('Claude')
        self.assertEqual([a['name'] for a in data['accounts']], ['s1','s2'])
        self.assertEqual([r[2:] for r in data['rows']], [[2,5,3,1]]*2)
        path.unlink()
        self.assertEqual(self.scan('Claude')['rows'],data['rows'])

    def test_quota_cache_owner_and_expired_reading(self):
        file = self.root / 'profile'
        file.write_text(json.dumps({'oauthAccount': {'accountUuid':'current'},
            'cachedUsageUtilization': {'accountUuid':'previous','fetchedAtMs':10000,
            'utilization': {'five_hour': {'utilization':8,'utilization_precise':7.7,
                                         'resets_at':'2000-01-01T02:30:00+09:00'}}}}))
        _, quota = sources.claude_quota(file)
        meter.snapshot(self.db, 'Claude', *quota)
        meter.snapshot(self.db, 'Claude', 'previous', '', 9, {'每周':[5, 200]})
        data = meter.report(self.db, {}, {}, {}, self.warnings)
        self.assertEqual(data['accounts'][0]['name'], 'previous')
        buf = io.StringIO()
        with redirect_stdout(buf), patch.dict(os.environ, TOKEN_METER_LANG='zh'):
            meter.cli(data, '2026-12')
        self.assertIn('7.7%', buf.getvalue())
        self.assertIn('12-31 17:30 重置', buf.getvalue())
        self.assertIn('UTC', buf.getvalue())
        self.assertIn('已过期', buf.getvalue())
        buf = io.StringIO()
        with redirect_stdout(buf), patch.dict(os.environ, TOKEN_METER_LANG='en'):
            meter.cli(data, '2026-12')
        self.assertIn('5-hour: 7.7% used at the time', buf.getvalue())
        self.assertIn('resets 12-31 17:30 (expired)', buf.getvalue())
        self.assertNotRegex(buf.getvalue(), '[\u4e00-\u9fff]')

    def test_language_choice(self):
        for env, expected in (({}, 'en'), ({'LANG':'C.UTF-8'}, 'en'), ({'LANG':'zh_CN.UTF-8'}, 'zh'),
                              ({'LANG':'zh_CN.UTF-8','LC_ALL':'en_US.UTF-8'}, 'en'),
                              ({'LANG':'en_US.UTF-8','TOKEN_METER_LANG':'zh'}, 'zh')):
            with patch.dict(os.environ, env, clear=True):
                self.assertEqual(i18n.say('en','zh'), expected)

    def test_stored_messages_have_english_text(self):
        for text in ('Codex 跳过 2 行格式异常的记录 × 1', 'agy 读取失败 (SQLite) × 3',
                     '自动归档失败，请检查磁盘和 Python 环境 × 1', '持续采集未运行，显示已入库记录',
                     'agy 额度返回时无法确定账号', 'agy 查询失败，沿用上次快照',
                     '每周 sonnet', '5 小时', '90 分钟', '未归属'):
            self.assertNotRegex(i18n.english(text), '[\u3000-\u9fff\uff00-\uffef]')

    def test_agy_step_usage_and_login(self):
        folder = self.root / 'conversations'
        folder.mkdir()
        sid = '12345678-0000-0000-0000-123456789012'
        db = sqlite3.connect(folder / (sid+'.db'))
        db.execute('CREATE TABLE steps(idx INTEGER, metadata BLOB)')
        usage = bytes([16,10,24,6,32,2,40,4,72,3,58,2,65,66])
        step = bytes([10,2,8,100,74,len(usage)]) + usage
        db.executemany('INSERT INTO steps VALUES(?,?)',[(1,step),(2,step)])
        db.commit()
        db.close()
        (self.root/'log').mkdir()
        (self.root/'log/cli-test.log').write_text(
            'server_oauth.go:123] applyAuthResult: email=local@example.org, authMethod=consumer\n'
            'log] Created conversation '+sid+'\n')
        meter.agy_profiles(self.db,self.root,self.warnings)
        data = self.scan('agy')
        self.assertEqual(data['rows'][0][2:], [10,4,2,6])
        self.assertFalse(data['accounts'][0]['unknown'])
        self.assertNotIn('local@example.org', json.dumps(data))
        with self.assertRaises(ValueError):
            list(agy.fields(b'\x0a\x09\x02'))

    def test_agy_remaining_and_multi_window(self):
        buckets = [{'id':'gemini-5h','remaining_fraction':0.85,'reset_time':'1970-01-01T01:00:00'},
                   {'id':'gemini-weekly','remaining_fraction':0}]
        self.assertEqual(agy.parse_quota({'command':{'data':{'groups':[{'buckets':buckets}]}}}),
                         {'gemini-5h':[15,3600],'gemini-weekly':[100,None]})


if __name__ == '__main__':
    unittest.main()
