# Token Meter

English | [简体中文](README.zh-CN.md)

**See where your Claude Code, Codex and Antigravity CLI tokens go.**

If you switch between coding agents, or between accounts, it's hard to say how much you've used this month. Token Meter reads the logs these tools already keep on your computer and puts everything on one local dashboard. There's nothing to sign up for, and your usage data stays on your machine.

![Token Meter dashboard with sample data: daily usage, subscription limits and a per-account breakdown](docs/images/demo.png)

With it you can:

- compare usage across accounts and models for any date range
- see how much of your input came from cache
- find out what the same usage would have cost at public API prices
- check your latest recorded subscription limits and when they reset
- keep your history even after the original logs are deleted

The dashboard is available in English and Chinese. Use the controls at the top to change the language or choose a light, dark or system theme.

## Get started

You'll need x86-64 Linux or WSL2 with glibc 2.39 or newer (Ubuntu 24.04, for example) and Python 3.11 or newer. There are no Python packages to install.

Download `token-meter-0.1.2-linux-x86_64.tar.gz` from the Releases page, then run:

```sh
tar -xzf token-meter-0.1.2-linux-x86_64.tar.gz
cd token-meter-linux-x86_64
./token-meter
```

Open <http://127.0.0.1:18731/> and you should see your usage. The first start can take a moment if you have a lot of history. Press Ctrl+C to stop.

Just curious? `./token-meter demo` creates a `demo.html` filled with made-up data, without touching your logs.

It's fine if you only use one of the three tools. Token Meter picks up whatever it finds.

## Everyday use

| Command | What it does |
| --- | --- |
| `./token-meter` | Collects usage and opens the dashboard server |
| `./token-meter watch` | Only collects, with no web page |
| `./token-meter web` | Only serves the dashboard |
| `./token-meter report` | Saves an offline report as `report.html` |
| `./token-meter --port 18732` | Uses another port if 18731 is taken |

You can leave the collector running. It sits idle until a log file changes and uses about 4 MB of memory. [How we measured that](docs/CONTRIBUTING.md#resource-tests)

Detailed records are kept for 90 days. Older ones are rolled up into daily totals, so your monthly reports stay intact.

You can also [name your accounts, add more log folders](docs/usage.md#multiple-accounts) or [get fresher Claude limits from your status line](docs/usage.md#claude-status-line).

## Your data

Token Meter doesn't upload anything, and it doesn't save your conversations or login tokens. It does read local account files so it can show a masked email next to each account. The only command that goes online is `./token-meter report --refresh-agy`, which asks the official Antigravity CLI for your current limits.

The dashboard is only reachable from your own computer, but it has no password, so please don't expose it to the internet. Your database and reports contain personal details such as account identifiers and usage patterns. Keep them out of bug reports and public repos. [More on privacy](docs/SECURITY.md)

## Reading the numbers

- **Tokens** are counted from your local logs. If we can't tell which account a request belongs to, it's listed as unassigned and still included in the total.
- **API cost** is a comparison, not a bill. It shows what your usage would cost at public API prices.
- **Subscription limits** come from the providers and may include usage on your other devices.
- **This computer's share** of a limit is an estimate. Click the confidence rating to see how much data supports it.

Days and months follow UTC. [How everything is calculated](docs/usage.md)

## Build from source

You'll need a recent stable Rust toolchain, a C compiler, GNU Make and Python 3.11 or newer.

```sh
make build
./token-meter
```

Run `make test` to check your changes. The [contributing guide](docs/CONTRIBUTING.md) covers the rest.

## License

[Apache License 2.0](LICENSE). Rust dependencies are [listed here](docs/dependencies.md). Token Meter is an independent project and isn't affiliated with Anthropic, OpenAI or Google.
