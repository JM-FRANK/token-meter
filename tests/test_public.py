"""Check the public first-run paths without reading any client profiles."""
from contextlib import closing
from pathlib import Path
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from token_meter import ROOT, demo, meter

sys.path.insert(0, str(ROOT/'scripts'))
import package_source as package


class PublicTests(unittest.TestCase):
    def test_demo_is_isolated(self):
        with patch('token_meter.ledger.load', side_effect=AssertionError('read the live database')), \
             patch('token_meter.sources.codex_profiles', side_effect=AssertionError('read user profiles')):
            data = demo.build()
        self.assertTrue(data['demo'])
        self.assertEqual({a['tool'] for a in data['accounts']}, {'Codex', 'Claude', 'agy'})
        self.assertTrue(all(a['unknown'] or '••' in a['name'] for a in data['accounts']))
        self.assertNotIn('writer@example.org', meter.render_html(data))
        self.assertEqual(data, demo.build())

    def test_first_run_help(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shutil.copy(ROOT/'token-meter', root)
            shutil.copytree(ROOT/'token_meter', root/'token_meter')
            (root/'collector').mkdir()
            shutil.copy(ROOT/'collector/Cargo.toml', root/'collector')
            for args in ([], ['watch'], ['web'], ['report']):
                run = subprocess.run([sys.executable, '-B', 'token-meter', *args], cwd=root, env={'HOME':folder},
                                     capture_output=True, text=True, timeout=5)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn('make build', run.stderr)
                self.assertNotIn('Traceback', run.stderr)

    @unittest.skipUnless((ROOT/'meterd').is_file(), 'build meterd with make build')
    def test_first_import_with_mock_home(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            home = root/'home'
            log = home/'.claude/projects/demo/sample.jsonl'
            log.parent.mkdir(parents=True)
            event = dict(type='assistant', timestamp='2026-10-30T23:59:00Z', sessionId='sample',
                         message=dict(id='id', model='claude-opus-5-6',
                                      usage=dict(input_tokens=20, cache_read_input_tokens=80, output_tokens=7)))
            log.write_text(json.dumps(event)+'\n')
            env = dict(HOME=str(home), PATH=os.defpath)
            for _ in range(2):
                subprocess.run([ROOT/'meterd','once'],check=True,cwd=root,
                               env=env,capture_output=True,timeout=10)
                log.unlink(missing_ok=True)
            with closing(sqlite3.connect(root/'ledger.sqlite')) as db:
                row = db.execute('SELECT count(*),sum(plain+cached+written+output) FROM events').fetchone()
                self.assertEqual(row, (1,107))


class CommandTests(unittest.TestCase):
    def test_every_command_has_help(self):
        with tempfile.TemporaryDirectory() as folder:
            for args in ([], ['web'], ['report'], ['demo'], ['retention'], ['statusline'], ['migrate']):
                run = subprocess.run([ROOT/'token-meter', *args, '--help'], cwd=folder, env={'HOME':folder,'PATH':os.environ['PATH']},
                                     capture_output=True, text=True, timeout=5)
                self.assertEqual((run.returncode, run.stderr), (0, ''))
                self.assertIn(' '.join(['usage: token-meter', *args]), run.stdout)


class ArchiveTests(unittest.TestCase):
    def test_allowlist_and_symlink(self):
        import tarfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for name in package.FILES:
                (root/name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(package.ROOT/name, root/name)
            marker = f'private-{root.name}'
            for name in ('accounts.json', 'report.html', 'ledger.sqlite', '.env', 'notes.txt'):
                (root/name).write_text(marker)
            with tarfile.open(package.build(root)) as archive:
                self.assertEqual({name.split('/', 1)[1] for name in archive.getnames()}, set(package.FILES))
                for entry in archive:
                    self.assertTrue(entry.isfile())
                    self.assertFalse(entry.uname or entry.gname)
                    self.assertNotIn(marker.encode(), archive.extractfile(entry).read())
            (root/'README.md').unlink()
            (root/'README.md').symlink_to(root/'notes.txt')
            with self.assertRaises(ValueError):
                package.build(root)
