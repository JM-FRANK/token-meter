"""Test the actual release tarball with synthetic logs and no user profiles."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tarfile
import tempfile
import time
import tomllib
import unittest
from urllib.request import urlopen

from package_release import ROOT, PLATFORM, RUNTIME, BUNDLE

VERSION = tomllib.loads((ROOT/'collector/Cargo.toml').read_text())['package']['version']
OUT = ROOT/'dist'/('release-'+VERSION)
ARCHIVE = OUT/f'token-meter-{VERSION}-{PLATFORM}.tar.gz'


def unpack(dest):
    prefix = 'token-meter-'+PLATFORM
    with tarfile.open(ARCHIVE) as archive:
        expected = {prefix+'/'+name for name in (*RUNTIME,*BUNDLE,'README.md','README.zh-CN.md')}
        if set(archive.getnames()) != expected or len(archive.getmembers()) != len(expected):
            raise ValueError('Unexpected release files')
        for item in archive:
            if not item.isfile() or item.uid or item.gid or item.uname or item.gname:
                raise ValueError('Unexpected release entry')
            path = dest/item.name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(archive.extractfile(item).read())
            path.chmod(item.mode)
    return dest/prefix


@unittest.skipUnless(ARCHIVE.is_file(),'run make release to build the portable archive')
class ReleaseTests(unittest.TestCase):
    def test_checksums(self):
        sums = (OUT/'SHA256SUMS').read_text().splitlines()
        self.assertEqual(len(sums), 2)
        for line in sums:
            digest, name = line.split('  ')
            self.assertEqual(digest,hashlib.sha256((OUT/name).read_bytes()).hexdigest())

    def test_empty_first_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            root = unpack(parent)
            home = parent/'home'
            home.mkdir()
            env = {'HOME':str(home), 'PATH':os.environ['PATH']}
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0))
                port = sock.getsockname()[1]
            proc = subprocess.Popen([root/'token-meter','--port',str(port)], cwd=parent,env=env,
                                    stdout=subprocess.DEVNULL)
            try:
                for _ in range(120):
                    self.assertIsNone(proc.poll())
                    try:
                        with urlopen(f'http://127.0.0.1:{port}/',timeout=2) as res:
                            page=res.read().decode()
                        break
                    except OSError:
                        time.sleep(.05)
                else:
                    self.fail('Empty first start failed')
                data=json.loads(page.split('const data=')[1].split(';\nconst $=')[0])
                self.assertEqual(data['rows'],[])
                self.assertFalse(data['warnings'])
                self.assertEqual((root/'ledger.sqlite').stat().st_mode & 0o077,0)
            finally:
                proc.terminate()
                proc.wait(timeout=8)
            self.assertEqual(proc.returncode,0)
            status=subprocess.run([root/'meterd','ready'],cwd=root,env=env,capture_output=True)
            self.assertNotEqual(status.returncode,0)

    def test_portable(self):
        with tempfile.TemporaryDirectory(prefix='token meter ') as tmp:
            parent = Path(tmp)
            home = parent/'home'
            home.mkdir()
            tools = parent/'bin'
            tools.mkdir()
            (tools/'python3').symlink_to(shutil.which('python3'))
            env = {'HOME':str(home), 'PATH':str(tools),'LANG':'C.UTF-8'}
            root = unpack(parent)
            entry = root/'token-meter'
            def run(*args):
                return subprocess.run([entry,*args],env=env,cwd=parent,timeout=15,
                                      capture_output=True,text=True,check=True).stdout
            self.assertEqual(run('--version').strip(), 'Token Meter '+VERSION)
            run('demo')
            self.assertTrue((root/'demo.html').exists())
            self.assertFalse((root/'ledger.sqlite').exists())
            log = home/'.claude/projects/mock/a.jsonl'
            log.parent.mkdir(parents=True)
            def event(mid):
                data = dict(type='assistant', timestamp='2026-10-30T09:00:00Z',
                            sessionId='a',message=dict(id=mid,model='claude-opus-5-6',
                            usage=dict(input_tokens=17,output_tokens=3)))
                return json.dumps(data)+'\n'
            log.write_text(event('one'))
            self.assertEqual(sum(json.loads(run('report','--json'))['rows'][0][2:]),20)
            (root/'accounts.json').write_text('{"aliases":{}}')
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0))
                port=sock.getsockname()[1]
            proc = subprocess.Popen([entry,'--port',str(port)],cwd=parent,env=env,
                                    stdout=subprocess.DEVNULL)
            try:
                addr=f'http://127.0.0.1:{port}/'
                for _ in range(120):
                    self.assertIsNone(proc.poll())
                    try:
                        with urlopen(addr+'health',timeout=1) as res:
                            self.assertEqual(res.status,200)
                        break
                    except OSError:
                        time.sleep(.05)
                else:
                    self.fail('No health response')
                with log.open('a') as stream:
                    stream.write(event('two'))
                for _ in range(60):
                    with urlopen(addr,timeout=2) as res:
                        page=res.read().decode()
                    data=json.loads(page.split('const data=')[1].split(';\nconst $=')[0])
                    if sum(data['rows'][0][2:])==40:
                        break
                    time.sleep(.1)
                self.assertEqual(sum(data['rows'][0][2:]),40)
                self.assertFalse(data['warnings'])
            finally:
                proc.terminate()
                proc.wait(timeout=8)
            self.assertEqual(proc.returncode,0)
            log.unlink()
            unpack(parent)
            self.assertEqual((root/'accounts.json').read_text(),'{"aliases":{}}')
            self.assertEqual(sum(json.loads(run('report','--json'))['rows'][0][2:]),40)
            self.assertFalse((parent/'ledger.sqlite').exists())


if __name__=='__main__':
    if not ARCHIVE.is_file():
        raise SystemExit('Build the archive with package_release.py first')
    unittest.main(verbosity=2)
