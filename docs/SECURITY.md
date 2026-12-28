# Privacy and security

English | [简体中文](SECURITY.zh-CN.md)

Token Meter is meant for one person on their own computer. Keep it in a private folder. The dashboard only listens on 127.0.0.1 and has no password, so other users of the same computer may be able to open it. Don't put it behind a public proxy.

## What to keep private

- **The database**, including WAL files, older versions and backups. It can contain account IDs, agy emails, local paths, session IDs and usage.
- **Reports and JSON.** Emails are masked, but domains, account names, short account IDs, models, times and usage can still be visible. Choosing a month only changes the view. The file always contains every month.
- **Everything else in your folder or client profiles**, such as `accounts.json`, client settings, status line input, raw logs and login files. Don't upload the whole folder to a code host or sync service.

Normal collection makes no network requests. `--refresh-agy` runs the official CLI, which contacts its own service. Installing build or test tools may also use the network.

## Reporting a problem

For ordinary bugs, use `./token-meter demo` or a small made-up example to show the problem.

If it involves personal data or unauthorized access, use the code host's private vulnerability reporting. If that isn't available, open a public issue that only asks for a private way to get in touch, without any sensitive details. Include the version, your platform, what you expected and steps with personal data removed.
