"""Assemble only explicitly selected source files, even in a live installation."""
import gzip
from io import BytesIO
from pathlib import Path
import re
import tarfile
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parent.parent
FILES = """
.github/workflows/ci.yml .gitignore LICENSE Makefile README.md README.zh-CN.md accounts.example.json token-meter
token_meter/__init__.py token_meter/agy.py token_meter/demo.py token_meter/i18n.py token_meter/ledger.py
token_meter/meter.py token_meter/migrate.py token_meter/pricing.py token_meter/report.template.html
token_meter/retention.py token_meter/sources.py token_meter/statusline.py token_meter/subscriptions.py
token_meter/timestamps.py token_meter/web.py
collector/build-release.sh collector/Cargo.toml collector/Cargo.lock collector/src/agy.rs collector/src/logs.rs
collector/src/main.rs collector/src/schema.sql collector/src/watch.rs
collector/src/bin/claude-sample.rs collector/tests/ingest.rs
docs/CONTRIBUTING.md docs/CONTRIBUTING.zh-CN.md docs/RELEASE.md docs/SECURITY.md docs/SECURITY.zh-CN.md
docs/dependencies.md docs/portable.md docs/portable.zh-CN.md docs/usage.md docs/usage.zh-CN.md
docs/images/demo.png docs/images/demo.zh-CN.png
scripts/package_release.py scripts/package_source.py
tests/test_dashboard.cjs tests/test_ledger.py tests/test_meter.py tests/test_public.py
tests/test_release.py tests/test_retention.py tests/test_statusline.py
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
                entry.mode = 0o755 if name in ('token-meter','collector/build-release.sh') else 0o644
                entry.size = len(content)
                archive.addfile(entry, BytesIO(content))
        tmp.replace(dest)
    return dest


if __name__ == '__main__':
    print(build())
