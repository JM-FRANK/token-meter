# Token Meter for Linux

Run `./token-meter` in this folder, then open <http://127.0.0.1:18731/>. The first start can take a moment if you have a lot of history. Press Ctrl+C to stop both the collector and the dashboard. A Chinese guide is included as well.

You'll need x86-64 Linux or WSL2, glibc 2.39 or newer, libgcc_s, and Python 3.11 or newer with its standard `sqlite3` module. You don't need Rust, Node.js or any Python packages. There are no builds for native Windows, macOS, ARM or musl yet.

| Command | What it does |
| --- | --- |
| `./token-meter` | Collects usage and opens the dashboard server |
| `./token-meter --port 18732` | Does the same on another port |
| `./token-meter watch` | Only collects |
| `./token-meter web` | Only serves the dashboard |
| `./token-meter report` | Reads new records and saves `report.html` |
| `./token-meter report --json` | Prints masked statistics as JSON |
| `./token-meter retention` | Previews what would be archived next |
| `./token-meter statusline` | Connects the Claude status line, or disconnects it with `--remove` |
| `./token-meter demo` | Creates `demo.html` with sample data |
| `./token-meter --version` | Shows the version |

Use the controls at the top of the dashboard to change the language or theme. For the terminal, set `TOKEN_METER_LANG=en` or `TOKEN_METER_LANG=zh`.

## Settings and privacy

Keep Token Meter in a private folder that you can write to. On WSL2, your Linux home folder works best. The database, settings and reports stay in this folder, even if you start the program from somewhere else.

Token Meter only goes online when you run `./token-meter report --refresh-agy`, which asks agy for your current limits. The dashboard has no password and is only available on your own computer. Don't share your database, settings, login files or real reports. A report always contains every month, not only the one you selected.

See `docs/usage.md` for multiple accounts, the optional Claude status line and how older records are archived after 90 days.

## Installing for your user

You can run Token Meter from any folder you own. To use the `token-meter` command from anywhere, keep it in your home folder and add a link:

```sh
mkdir -p ~/.local/share/token-meter ~/.local/bin
tar -xzf token-meter-0.1.2-linux-x86_64.tar.gz -C ~/.local/share/token-meter --strip-components=1
ln -s ~/.local/share/token-meter/token-meter ~/.local/bin/token-meter
```

This needs `~/.local/bin` in your `PATH`. Your database and reports will be in `~/.local/share/token-meter`.

## Updating

1. Stop Token Meter, along with any collector, dashboard or connected status line that is still running. Back up the whole folder, or follow the backup steps in `docs/usage.md`.
2. Unpack the new version somewhere else. Copy the files inside `token-meter-linux-x86_64/` over the old ones and keep everything else. Don't use a sync command that deletes files.
3. Coming from 0.1.0? You can delete the `.py` files, `report.template.html`, `SECURITY.md` and `SECURITY.zh-CN.md` in the main folder. They have moved into `token_meter/` and `docs/`.
4. Run `./token-meter --version`, then `./token-meter`, and check that your history is still there.

If you want to move the folder and have connected the Claude status line, remove that step first and add it back after the move.

## Uninstalling

Stop Token Meter and remove the status line step if you added it. Your usage history is in this folder, so back it up before deleting anything you may want later.

The license is in `LICENSE`. Licenses for the included libraries are in `THIRD-PARTY-NOTICES.txt` and the compressed Rust library notice.
