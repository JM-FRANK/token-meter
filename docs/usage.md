# Using Token Meter

English | [简体中文](usage.zh-CN.md)

## Language and appearance

The dashboard follows your browser's language. Use the link at the top right to switch between English and Chinese, and it will remember your choice.

The live dashboard and offline reports follow your system theme by default. Choose **Dark** or **Light** in the theme menu at the top of the page. Your browser remembers the selection. Choose **System** to switch automatically again.

Terminal messages follow your system locale. Set `TOKEN_METER_LANG=en` or `TOKEN_METER_LANG=zh` to choose one yourself.

Some values in the JSON output, such as `5 小时` (5-hour) and `每周` (weekly), are always in Chinese because that's how they are stored in the database.

## Date range

Use **By month** to switch to today, yesterday, the last 7 or 30 days, this week, this year, all records or a custom range. Dates use UTC at report generation time, include both endpoints and start the week on Monday. Choose the same start and end for a single day. The dashboard's Refresh button retains your filters.

Dates filter tokens, cost, cache hit rate and account and model details. For ranges longer than 92 days, the chart groups the selected days by month. Overlapping limit windows appear in full. Official limits always show the latest reading. The calendar summary appears only in the monthly view.

## Multiple accounts

Copy [accounts.example.json](../accounts.example.json) to `accounts.json` in the same folder as Token Meter. Every field is optional. The example below is made up, so replace the folders with your own. If `CODEX_HOME` or `CLAUDE_CONFIG_DIR` is set, that folder is included automatically.

```json
{
  "extra_dirs": {
    "Claude": ["~/.claude-work"],
    "Codex": ["~/.codex-work"],
    "agy": ["~/.gemini/agy-work"]
  },
  "aliases": {
    "12345678": "Work",
    "example@example.org": "Personal"
  },
  "directory_accounts": {
    "/home/example/.codex-work": "Work only"
  },
  "sessions": {
    "replace with a full session ID": "Personal"
  }
}
```

- `extra_dirs` adds more log folders. Don't add a folder that is a copy of another one.
- `aliases` only changes the name you see. Use the first eight characters of the account ID for Codex, the full email for agy, and the account UUID for Claude.
- `directory_accounts` assigns everything in a folder to one account. Use an absolute path, and only do this if the folder has always been used by that account.
- `sessions` assigns a single session. It takes priority over `directory_accounts`, and both override automatic detection. If you switched accounts during a session, leave it to automatic detection.

Restart the collector after changing folders. It reads environment variables only when it starts.

## Where the data comes from

- **Claude** usage comes from `~/.claude/projects`. Duplicate records are removed by message ID and request ID. A subtask without its own account is assigned to the session's account only if that session has exactly one. The 5-hour and weekly limits come from the [status line's `rate_limits` field](https://code.claude.com/docs/en/statusline) if you connect it, and otherwise from `~/.claude.json` and its local backups.
- **Codex** usage comes from `~/.codex/sessions` and `archived_sessions`. A session belongs to the account that created it. If the plan changes partway through, later usage in that session is listed as unassigned instead of being guessed from the plan name. Limits come from `rate_limits` in the session logs.
- **Codex emails** are looked up in `auth.json` and, if you use CC Switch, in its saved official Codex logins. They are matched by full account ID, and only the masked email is saved. If there's no clear match, you'll see a short account ID. Emails are only used as labels and never decide who usage belongs to.
- **agy** usage comes from the SQLite databases in `~/.gemini/antigravity-cli/conversations`. A conversation is assigned to an account only when the local logs show both the sign-in and the start of the conversation. If those logs have been rotated away, the account may stay unknown. `--refresh-agy` runs the official `agy usage --json` command. If it fails, the previous reading is kept.

Some cases can't be told apart: switching between accounts on the same plan within a session, carrying on with an old session after a switch, or logs that don't name the account for each request. Usage we can't assign still counts towards the total. Requests that left no local log can't be counted at all.

## Reading the numbers

- **Tokens** are the sum of regular input, cache reads, cache writes and output. Codex already includes cached tokens in input and reasoning in output, so these aren't counted twice. Totals can look very large because they include cache. Turn on "Exact numbers" to see every digit.
- **Cache hit rate** is cache reads divided by all three kinds of input. With no input, it's shown as unknown.
- **Cost at API prices** uses the standard text prices in `token_meter/pricing.py`, dated 2026-12-28 UTC. Every request is priced separately, including any higher rate for long input. If a cache write doesn't say how long it lasts, the short-term price is used. Tool calls, faster processing and other extras aren't included. Models without a known price count towards tokens but not cost. Archived usage keeps the cost calculated when it was archived.
- **Subscription limits** cover the whole account on all your devices. Token Meter shows the last reading it has and doesn't guess what's left after that reading expires. Claude and Codex readings are picked up from local files. agy is only checked when you ask.

All dates and reset times are in UTC. Log times with another offset are converted, and times without one are treated as UTC.

Prices come from [OpenAI](https://developers.openai.com/api/docs/pricing/) ([model details](https://developers.openai.com/api/docs/models/gpt-6.1-sol)), [Claude](https://platform.claude.com/docs/en/about-claude/pricing) ([Haiku tiers](https://platform.claude.com/docs/en/models/haiku-5-5/overview)) and [Gemini](https://ai.google.dev/gemini-api/docs/pricing).

### This computer's share

Say a limit is 100, the account has used 50, and Token Meter estimates that this computer used 30. That's 30% of the limit and 60% of what has been used.

Token Meter looks at consecutive increases in usage for the same account and window. Each stretch must end within 12 seconds of the last local request and cover at most 2 percentage points.

- With whole-number readings throughout a window, a stretch can last up to 30 minutes with gaps up to 180 seconds. Adjacent qualifying stretches form groups of 2–4 percentage points. Isolated points stay in the sample and failed stretches break the group. If fewer than three groups remain, the original stretches are used. The rate for each group is its total increase divided by its total tokens. Each percentage point gives that rate one vote in the percentiles.
- With fractional readings, stretches last up to 15 minutes with gaps up to 120 seconds. Each usable stretch has equal weight.

With at least three such stretches, Token Meter takes the 25th percentile of limit used per token. It starts over in every window. Other devices, a mix of models, rounded readings and account switches can all skew the result. If the estimate is higher than the account's own usage, you'll see a conflict instead of a percentage. The masked JSON keeps both values as `raw` and `official` under `refs`.

### Estimate confidence

Both shares use the same rating. Click a window's rating to see the sample count, coverage and spread. Coverage is the fraction of local tokens through the last reading that fall in usable stretches. Spread is the difference between the 75th and 25th percentiles of the per-token rates, divided by their median. These rules describe sample quality and cannot predict the probability that an estimate is correct.

| Rating | Percentage points (stretches for fractional readings) | Coverage | Spread |
| --- | --- | --- | --- |
| High | At least 10 | ≥ 80% | ≤ 25% |
| Medium | At least 5 | ≥ 50% | ≤ 50% |
| Low | All other usable estimates | | |

The highest rating meeting all three conditions gives the initial rating. Missing shares, conflicts and older archives without sampling details receive no rating.

Token Meter checks that rating against the last 12 closed windows for the same tool, account, plan and limit period. For each model it divides the sum of observed increases in single-model samples by their total cost at API prices. This gives an estimate in percentage points per dollar. API prices account for differences in input, cache and output costs. The provider's actual credit prices remain unknown.

Each model needs at least five groups (stretches for fractional readings) across at least three prior windows. Token Meter holds out each window in turn and predicts its increase from the others. The median absolute relative error must be at most 25%. A missing or changed plan resets the history. If any model in the current samples lacks prices, enough history or a stable rate, the initial rating stands.

For the current samples, Token Meter multiplies each model's API cost by its historical rate and adds the predictions. The absolute difference from the observed increase divided by that increase gives the relative error. Above 25% the rating is capped at medium and above 50% it is low. This check never raises a rating or changes either share.

Monthly confidence uses the median rating weighted by the local quota estimated for that month in each window. Ties favor the lower rating. Unrated tokens appear as a share of local tokens and leave the month unrated. Frozen historical estimates are kept.

In the JSON report, `refs` uses `confidence` for the rating and `intervals` for the original usable sample count. Integer windows include `sampleGroups` and `samplePoints` for the group count and total percentage points. Window `sampleCoverage` and `rateSpread` and monthly `unratedShare` use ratios, so 0.8 means 80%.

Checked windows include the initial `sampleConfidence`, number of distinct prior windows (`historyWindows`), sampled increases in percentage points (`predictedPoints` and `observedPoints`) and relative error (`historyError`).

### Windows and months

The limit windows table lists the most recent readings first. A window's start is its reset time minus its length. If it was reset early, the first reading of the new window marks the change. A window that crosses into another month appears in both, and its tokens are counted up to the last reading.

The monthly summary only includes usage from that month. It counts the resets that were actually seen, so resets that happened while nothing was being recorded are missing. Reset times within 90 seconds of each other count as the same one. The 5-hour and weekly limits are calculated separately. If usage can't be split between two months, or there isn't enough data, the share is shown as unknown.

## Claude status line

By default, Token Meter reads Claude's local limit cache, which may not be updated for a long time. You can get fresher readings by connecting [Claude Code's status line](https://code.claude.com/docs/en/statusline). This is optional, and Token Meter never changes your client settings unless you run the command below.

If you already have `~/.claude/statusline.sh`, it starts with `#!/usr/bin/env bash`, and it reads its input with `input=$(cat)` on a line of its own, run:

```sh
./token-meter statusline
```

This saves a backup as `~/.claude/statusline.sh.before-token-meter`, then adds a silent step after the input is read. Use `--script PATH` for a script stored elsewhere, and `--remove` to take the step out again. Before moving Token Meter to another folder, remove the step, then add it back after the move.

For other Bash scripts, add this line after the input has been saved to a variable. Adjust the path to your own folder:

```bash
printf '%s' "$input" | "$HOME/token-meter/claude-sample" >/dev/null 2>&1 || :
```

If you don't have a status line yet, follow the official guide to create a Bash script. Read the input with `input=$(cat)`, add the line above, then print whatever you want to see. The helper itself prints nothing.

The helper only reads the session ID and limits. It checks that the session belongs to the current account, then writes to the `ledger.sqlite` next to it. It skips readings that are expired, incomplete or can't be matched to an account, and gives up if the database is busy. Identical readings within 30 seconds are merged. You may not get readings in non-interactive mode, and a single reading isn't enough to estimate this computer's share.

## Automatic archiving

While the collector is running, it checks for old records when it starts and at the first log change of each UTC day. It has no timer, so it doesn't wake up when nothing is happening. A one-time import with `./meterd once` never archives anything.

- **What is kept:** requests and limit readings from the last 90 days, counted from midnight UTC. On December 28, that means everything from September 29, 00:00 UTC.
- **What happens to older records:** they are added up by day, tool, account and model. Tokens, costs, hit rates and monthly reports are kept permanently.
- **What you can't change later:** archived usage can't be moved to another account or priced again. You can still rename accounts.
- **Limit windows:** a finished window that crosses the cutoff is settled before its details are removed. Its estimate won't change afterwards, even if older usage arrives late.
- **Duplicates:** each archived request leaves a 16-byte fingerprint, so reading an old log again doesn't count it twice. The database keeps growing slowly and has no fixed size limit.
- **Safety:** totals are saved and details removed in a single transaction. If anything fails, nothing changes. The database is compacted after the first cleanup, then at most every 30 days. This can briefly need extra disk space and block writes.

Run `./token-meter retention` to preview what would be archived, or `./token-meter retention --apply` to do it now. Only Token Meter's own database is affected. Your client logs and backups are never touched.

## Storage and backups

Everything is stored in `ledger.sqlite`. Usage and reading progress are saved together, so the collector can pick up where it left off. You don't need to rebuild the database to make a new report.

To back up safely while Token Meter is running, use SQLite's backup feature. Run this in the Token Meter folder. It stops if the backup file already exists:

```sh
python3 - <<'PY'
import os, sqlite3
from pathlib import Path
os.umask(0o077)
dest = Path.home() / 'token-meter-backup.sqlite'
dest.touch(exist_ok=False)
with sqlite3.connect('file:ledger.sqlite?mode=ro', uri=True) as src, sqlite3.connect(dest) as dst:
    src.backup(dst)
PY
```

If you have a `usage.sqlite` file from an earlier version, run `./meterd once`, put the file in the Token Meter folder and run `./token-meter migrate` before starting the collector for the first time. The old file is only read. Its records don't include model names, so they have no cost.

Stop the collector and dashboard before updating or moving Token Meter. Before uninstalling, remove the status line step if you added it, and keep any database, backup or settings you still need.
