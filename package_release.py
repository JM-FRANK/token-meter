"""Create a portable Linux distribution from a tested Rust build and public files."""
import argparse
import gzip
import hashlib
from io import BytesIO
from pathlib import Path
import re
import shutil
import tarfile
import tempfile
import tomllib

import package_source

ROOT = package_source.ROOT
PLATFORM = 'linux-x86_64'
BINARIES = ('meterd', 'claude-sample')
BUNDLE = (*BINARIES, 'THIRD-PARTY-NOTICES.txt', 'RUST-LIBRARY-COPYRIGHT.html.gz', 'VERSION')
RUNTIME = """
LICENSE SECURITY.md SECURITY.zh-CN.md accounts.example.json
docs/usage.md docs/usage.zh-CN.md docs/dependencies.md
collector/Cargo.lock collector/src/schema.sql token-meter meter.py ledger.py
agy.py sources.py timestamps.py pricing.py subscriptions.py migrate.py
retention.py claude_statusline.py web.py demo.py i18n.py report.template.html
""".split()


def read(base, name):
    path = base/name
    if path.resolve() != path or not path.is_file() or not path.stat().st_size:
        raise ValueError(f'Missing or invalid release input: {name}')
    return path.read_bytes()


def build(bundle, root=ROOT):
    source = package_source.build(root)
    version = tomllib.loads((root/'collector/Cargo.toml').read_text())['package']['version']
    bundle = bundle.resolve()
    if read(bundle, 'VERSION').decode().strip() != version:
        raise ValueError('Rust build and source versions differ')
    files = {name:read(root, name) for name in RUNTIME}
    files.update({name:read(bundle, name) for name in BUNDLE})
    files['README.md'] = read(root,'docs/portable.md')
    files['README.zh-CN.md'] = read(root,'docs/portable.zh-CN.md')
    notes = read(root,'RELEASE.md')
    if not notes.startswith(f'# Token Meter {version}\n'.encode()):
        raise ValueError('Release notes version differs from Cargo.toml')
    for name in BINARIES:
        data = files[name]
        if data[:6] != b'\x7fELF\x02\x01' or data[18:20] != b'\x3e\0':
            raise ValueError(f'Expected an x86-64 Linux ELF file: {name}')
        if re.search(rb'/(?:home|Users)/[^/\x00]+/|/registry/src/', data):
            raise ValueError(f'Local build path detected in {name}')
    if not gzip.decompress(files['RUST-LIBRARY-COPYRIGHT.html.gz']):
        raise ValueError('Missing Rust library notices')
    dest = root/'dist'/('release-'+version)
    if dest.is_symlink():
        raise ValueError('Release output must be a local directory')
    dest.mkdir(exist_ok=True)
    artifact = f'token-meter-{version}-{PLATFORM}.tar.gz'
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        out = Path(tmp)
        with (out/artifact).open('wb') as stream, gzip.GzipFile(fileobj=stream, mode='wb', filename='', mtime=0) as gz, \
                tarfile.open(fileobj=gz, mode='w|') as archive:
            for name, data in sorted(files.items()):
                entry = tarfile.TarInfo(f'token-meter-{PLATFORM}/{name}')
                entry.mode = 0o755 if name in (*BINARIES,'token-meter','meter.py') else 0o644
                entry.size = len(data)
                archive.addfile(entry, BytesIO(data))
        shutil.copyfile(source,out/source.name)
        (out/'RELEASE.md').write_bytes(notes)
        # Only distributed archives need download-integrity checksums.
        with (out/'SHA256SUMS').open('w',encoding='ascii') as checks:
            for name in (artifact,source.name):
                print(hashlib.sha256((out/name).read_bytes()).hexdigest(),name,sep='  ',file=checks)
        for path in out.iterdir():
            path.replace(dest/path.name)
    return dest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle',type=Path,default=ROOT/'collector/target/bundle')
    print(build(parser.parse_args().bundle))
