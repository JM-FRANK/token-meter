# Contributing

English | [简体中文](CONTRIBUTING.zh-CN.md)

Found a number that looks wrong? Please include a made-up log record, the client version, what you expected and what you got. Don't upload real sessions or reports. If you add a parsing rule, add tests for normal requests, duplicates, missing fields and usage around midnight UTC.

## Finding your way around

```
token-meter     the command people run
token_meter/    Python: reports, dashboard and maintenance commands
collector/      Rust: the background collector and status line helper
tests/          Python and browser tests
scripts/        packaging
docs/           guides, release notes and screenshots
```

- `collector/` only depends on the Python code to run archiving, through `token-meter retention`. The collector only saves the fields needed for counting and assigning usage. Changes to the database must work with existing files.
- In `token_meter/`, `ledger.py` prepares the dashboard data, `pricing.py` calculates costs, and `subscriptions.py` estimates limit shares. When you update a price, link to the official page, note the date and test the long-input rate.
- `web.py` serves the dashboard. `report.template.html` is used for both the live page and offline reports. Run `./token-meter demo` and check filters, windows and costs on desktop and phone widths.
- `i18n.py` picks the language for terminal messages and translates stored text. Dashboard text is written in English, with the Chinese version in the `ZH` table in `report.template.html`. Please update both languages.

## Running the tests

```sh
make test
```

This builds the Rust programs and runs the Rust and Python tests with made-up data. You don't need any of the three clients. If you only changed Python, use `make test-python`. Tests that need the Rust programs are skipped if you haven't built them. The status line tests also need Bash.

The browser tests need Node.js, Playwright and Chromium:

```sh
npm install --no-save --package-lock=false playwright@1.66.1
npx playwright install chromium
make test-browser
```

## Resource tests

These numbers are for version 0.1.0 on x86-64 Linux, built with Rust 1.101.0 in release mode. The test reads `/proc`, so run it on its own while the computer is quiet:

```sh
cargo test --manifest-path collector/Cargo.toml --release --locked --test ingest budget -- --ignored --nocapture --test-threads=1
```

### Collector

The test creates 1,500 JSONL files and a SQLite database in WAL mode, then waits for the first import. After 4 idle seconds, it adds 20 batches. Each has about 64 KiB of unrelated content and one usage record, with a 300 ms pause after the record appears. SQLite is checked about every 10 ms.

| Measurement | Result |
| --- | ---: |
| Memory while idle | 4,124 KiB |
| CPU time and data read while idle | none measured |
| Highest memory sampled while collecting | 4,132 KiB |
| Average CPU while collecting | 0.103% of one core |
| Longest wait for a record to appear | 190 ms |

This is a short test of the collector only. Sampling can miss brief peaks, and results depend on your logs and computer. Archiving starts a separate, short-lived Python process that isn't included.

### Dashboard and disk space

The dashboard is a separate Python process. On WSL2, with 100,000 made-up records for one account and no limit readings, it used about 23.2 MiB after the health check, 48.7 MiB at its peak while making the first report, and 45.4 MiB afterwards. The browser isn't included. The test database was about 7.48 MiB.

The two programs, scripts and page template take about 3.24 MiB together. Run `make size` after `make build` to check your own build, and `du -sh collector/target` to see how much space the build files use.

## Making a source package

Run `make dist` and look through the archive in `dist/`. It only contains files listed in `scripts/package_source.py`, so add new files there. Unpack it in an empty folder, then run `make test` and `make demo`. Screenshots must only show sample data. Never package local folders, build files, account settings, databases or reports.

English documents are the originals. When you change one, update its `.zh-CN.md` version too.

Only submit work you have the right to license under Apache 2.0. Before sharing built programs, check the [dependency licenses](dependencies.md).

## Making a release

Run `make release` on a clean x86-64 Linux GNU machine. First check that the version matches in Cargo.toml, Cargo.lock, both READMEs and RELEASE.md. You'll need the `rust-docs` component for the standard library licenses. The build machine determines the oldest glibc that will work, so test every release on the systems you support.

- `collector/build-release.sh` builds and tests the Rust programs, collects licenses and removes build paths.
- `python3 scripts/package_release.py` packages the build with the public files. If you built on another machine, use `--bundle FOLDER` to point to its `collector/target/bundle`.
- `tests/test_release.py` unpacks the result and tests a clean first start, sample logs, reports, live updates and upgrading.

Upload the two archives and `SHA256SUMS` from `dist/release-VERSION/`, and use `RELEASE.md` as the release text. These commands don't create a repository, tag or release for you.
