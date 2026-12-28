#!/usr/bin/env bash
# Build in the collector/ directory. Never copy the repository's local executables.
set -euo pipefail
cd "$(dirname -- "$0")"
host=$(rustc -vV | sed -n 's/^host: //p')
test "$host" = x86_64-unknown-linux-gnu || { echo 'Requires Linux x86_64 GNU' >&2; exit 1; }
export CARGO_TARGET_DIR="$PWD/target"
cargo_home=${CARGO_HOME:-"$HOME/.cargo"}
export RUSTFLAGS="--remap-path-prefix=$HOME=/build/home --remap-path-prefix=$cargo_home=/build/cargo --remap-path-prefix=$PWD=/build/collector"
# Registry directory names reveal which mirror the build machine uses.
cargo fetch --locked --quiet
for src in "$cargo_home"/registry/src/*/; do
    RUSTFLAGS+=" --remap-path-prefix=${src%/}=/build/crates"
done
export CFLAGS="-ffile-prefix-map=$HOME=/build/home -ffile-prefix-map=$PWD=/build/collector"
cargo build --release --locked -j 2 --quiet
cargo test --release --locked -j 2 --quiet -- --test-threads=1 --include-ignored --nocapture
out=target/bundle
mkdir -p "$out"
install -m 755 target/release/meterd target/release/claude-sample "$out/"
cargo metadata --locked --format-version 1 --filter-platform "$host" > target/dependencies.json
python3 - <<'NOTICES'
from pathlib import Path
import json
data=json.loads(Path("target/dependencies.json").read_text())
out=Path('target/bundle')
components = [p for p in data['packages'] if p['name'] != 'meterd']
with (out/'THIRD-PARTY-NOTICES.txt').open('w',encoding='utf-8') as f:
    print('Token Meter | Rust dependencies and license texts\nSQLite is bundled through libsqlite3-sys. https://sqlite.org/copyright.html',file=f)
    for p in sorted(components,key=lambda p:p['name']):
        root=Path(p['manifest_path']).parent
        print('\n'+'='*72, p['name']+' '+p['version'],p['license'],sep='\n',file=f)
        license_files=sorted(q for q in root.iterdir() if q.is_file() and q.name.upper().startswith(('LICENSE','NOTICE','COPYING','COPYRIGHT')))
        if not license_files:
            raise SystemExit('Missing license text for '+p['name'])
        for q in license_files:
            print(q.name, q.read_text(encoding='utf-8'),sep='\n',file=f)
version=next(p['version'] for p in data['packages'] if p['name']=='meterd')
(out/'VERSION').write_text(version+'\n')
NOTICES
gzip -cn "$(rustc --print sysroot)/share/doc/rust/COPYRIGHT-library.html" > "$out/RUST-LIBRARY-COPYRIGHT.html.gz"
for path in "$out/claude-sample" "$out/meterd"; do
    if grep -aFq -e "$HOME/" -e "$PWD/" -e /registry/src/ "$path"; then echo "Private build path in $path" >&2; exit 1; fi
done
ls -lh "$out"
