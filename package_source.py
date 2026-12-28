"""Assemble only explicitly selected source files, even in a live installation."""
import gzip
from io import BytesIO
from pathlib import Path
import re
import tarfile
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parent
FILES = """
.github/workflows/ci.yml .gitignore LICENSE README.md README.zh-CN.md CONTRIBUTING.md CONTRIBUTING.zh-CN.md
SECURITY.md SECURITY.zh-CN.md Makefile token-meter RELEASE.md docs/portable.md docs/portable.zh-CN.md
accounts.example.json docs/usage.md docs/usage.zh-CN.md docs/dependencies.md docs/demo.png docs/demo.zh-CN.png
agy.py claude_statusline.py demo.py i18n.py ledger.py meter.py migrate.py package_source.py package_release.py test_release.py
pricing.py retention.py report.template.html sources.py subscriptions.py timestamps.py web.py
test_dashboard.cjs test_meter.py test_public.py test_retention.py test_statusline.py test_ledger.py
collector/build-release.sh collector/Cargo.toml collector/Cargo.lock collector/src/agy.rs collector/src/logs.rs
collector/src/main.rs collector/src/schema.sql collector/src/watch.rs
collector/src/bin/claude-sample.rs collector/tests/ingest.rs
""".split()


def build(root=ROOT):
    for name in FILES:
        path = root / name
        if not path.is_file() or path.resolve() != path:
            raise ValueError(f'Expected a regular source file: {name}')
    package = tomllib.loads((root/'collector/Cargo.toml').read_text())['package']
    if not re.fullmatch(r'\d+\.\d+\.\d+', package['version']):
        raise ValueError('Expected a three-part version')
    prefix = 'token-meter-' + package['version']
    out = root/'dist'
    if out.is_symlink():
        raise ValueError('dist must be a local directory')
    out.mkdir(exist_ok=True)
    dest = out/(prefix + '.tar.gz')
    # No filesystem owners, build paths or modification timestamps in the archive.
    with tempfile.TemporaryDirectory(dir=out) as scratch:
        tmp = Path(scratch)/'archive'
        with tmp.open('wb') as stream, gzip.GzipFile(fileobj=stream, mode='wb', filename='', mtime=0) as gz, \
                tarfile.open(fileobj=gz, mode='w|') as archive:
            for name in sorted(FILES):
                content = (root/name).read_bytes()
                entry = tarfile.TarInfo(f'{prefix}/{name}')
                entry.mode = 0o755 if name in ('meter.py','token-meter','collector/build-release.sh') else 0o644
                entry.size = len(content)
                archive.addfile(entry, BytesIO(content))
        tmp.replace(dest)
    return dest


if __name__ == '__main__':
    print(build())
