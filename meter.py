#!/usr/bin/env python3
"""Build monthly usage reports. Only --refresh-agy calls agy to look up limits."""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
import zlib
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import agy
import ledger
import sources
from i18n import english, say, stored

BASE = Path(__file__).resolve().parent
HOME = Path.home()
TOOLS = {'Claude': HOME / '.claude', 'Codex': HOME / '.codex', 'agy': HOME / '.gemini/antigravity-cli'}
ERRORS = (OSError, ValueError, TypeError, KeyError, sqlite3.Error, OverflowError, AttributeError)


def cache(path):
    db = sqlite3.connect(path, timeout=30)
    db.executescript('''
        CREATE TABLE IF NOT EXISTS files(
            tool TEXT, root TEXT, sid TEXT, stamp TEXT, data BLOB,
            PRIMARY KEY(tool,root,sid));
        CREATE TABLE IF NOT EXISTS owners(sid TEXT PRIMARY KEY, account TEXT);
        CREATE TABLE IF NOT EXISTS codex_labels(account TEXT PRIMARY KEY, masked_email TEXT);
        CREATE TABLE IF NOT EXISTS quotas(
            tool TEXT, account TEXT, plan TEXT, observed REAL, windows TEXT,
            PRIMARY KEY(tool,account));
    ''')
    return db


def snapshot(db, tool, user, plan, stamp, windows):
    if not windows or not stamp:
        return
    db.execute('''INSERT INTO quotas VALUES(?,?,?,?,?)
        ON CONFLICT(tool,account) DO UPDATE SET plan=excluded.plan,
        observed=excluded.observed, windows=excluded.windows
        WHERE excluded.observed>=quotas.observed''',
        (tool, user, plan, stamp, json.dumps(windows)))


def sync(db, tool, root, warnings):
    previous = dict(db.execute("SELECT sid,stamp FROM files WHERE tool=? AND root=?", (tool, str(root))))
    for path, sid, reader in sources.files(tool, root):
        try:
            stat = path.stat()
            stamp = f'{stat.st_size}/{stat.st_mtime_ns}'
            if tool == 'Claude':
                stamp = '2/' + stamp
            if tool == 'agy':
                wal = path.with_name(path.name + '-wal')
                if wal.exists():
                    stamp += f'/{wal.stat().st_mtime_ns}'
            if previous.get(sid) == stamp:
                continue
            data = reader(path)
            packed = zlib.compress(json.dumps(data, separators=(',', ':')).encode(), 1)
            db.execute("INSERT OR REPLACE INTO files VALUES(?,?,?,?,?)",
                       (tool, str(root), sid, stamp, packed))
        except ERRORS as exc:
            warnings[f'{tool} 读取失败 ({type(exc).__name__})'] += 1


def claude_profiles(db, root, names, warnings):
    profiles = [root / '.claude.json']
    if root == TOOLS['Claude']:
        profiles.append(HOME / '.claude.json')
    profiles.extend((root / 'backups').glob('.claude.json.backup.*'))
    for path in profiles:
        if not path.exists():
            continue
        try:
            lookup, quota = sources.claude_quota(path)
            for uid, email in lookup.items():
                if email:
                    names.setdefault(('Claude', uid), sources.masked_email(email))
            snapshot(db, 'Claude', *quota)
        except ERRORS:
            warnings['Claude 额度缓存无法读取'] += 1


def agy_profiles(db, root, warnings):
    for path in (root / 'log').glob('cli-*.log'):
        try:
            for sid, user in agy.identities(path):
                if sid:
                    db.execute("""INSERT INTO owners VALUES(?,?) ON CONFLICT(sid)
                        DO UPDATE SET account='' WHERE account<>excluded.account""", (sid, user))
        except OSError:
            warnings['agy 登录记录无法读取'] += 1


def collect(db, settings, refresh=False):
    warnings = Counter()
    names = {}
    roots = {}
    for tool, default in TOOLS.items():
        paths = [default, *settings.get('extra_dirs', {}).get(tool, [])]
        env = {'Claude': 'CLAUDE_CONFIG_DIR', 'Codex': 'CODEX_HOME'}.get(tool)
        if env and os.getenv(env):
            paths.append(os.environ[env])
        for p in paths:
            root = Path(p).expanduser().resolve()
            if (tool, str(root)) in roots:
                continue
            roots[tool, str(root)] = settings.get('directory_accounts', {}).get(str(root), '')
            if not root.is_dir():
                if root != default:
                    warnings[f'{tool} 额外目录不存在'] += 1
                continue
            sync(db, tool, root, warnings)
            if tool == 'Claude':
                claude_profiles(db, root, names, warnings)
            if tool == 'agy':
                agy_profiles(db, root, warnings)
    codex_dirs = [Path(root) for tool, root in roots if tool == 'Codex']
    labels = sources.codex_profiles(codex_dirs, HOME / '.cc-switch/cc-switch.db')
    db.executemany("""INSERT INTO codex_labels VALUES(?,?) ON CONFLICT(account)
                      DO UPDATE SET masked_email=excluded.masked_email
                      WHERE masked_email<>excluded.masked_email""", labels.items())
    for uid, label in db.execute('SELECT account,masked_email FROM codex_labels'):
        if label:
            names['Codex', uid] = label
    db.commit()
    if refresh:
        try:
            uid, windows = agy.refresh()
            snapshot(db, 'agy', uid, '', time.time(), windows)
            if not uid:
                warnings['agy 额度返回时无法确定账号'] += 1
        except (*ERRORS, subprocess.SubprocessError):
            warnings['agy 查询失败，沿用上次快照'] += 1
        db.commit()
    return report(db, settings, roots, names, warnings)


def report(db, settings, roots, names, warnings):
    overrides = settings.get('sessions', {})
    agy_owners = dict(db.execute('SELECT sid,account FROM owners'))
    aliases = settings.get('aliases', {})
    totals = defaultdict(lambda: [0, 0, 0, 0])
    quotas = {}
    claude_owners = defaultdict(set)
    messages = {}
    agy_seen = set()
    codex = {}
    for tool, root, sid, blob in db.execute("SELECT tool,root,sid,data FROM files"):
        if (tool, root) not in roots:
            continue
        pinned = overrides.get(sid, roots[tool, root])
        data = json.loads(zlib.decompress(blob))
        if tool == 'Codex':
            _, _, records, snapshots = data
            codex[sid] = (pinned, records, snapshots)
        elif tool == 'Claude':
            owners, records = data
            for session, owner in owners:
                claude_owners[session].add(owner)
            for mid, rid, stamp, session, owner, *counts in records:
                key = (mid, rid)
                if key not in messages or sum(counts) > sum(messages[key][-1]):
                    messages[key] = (stamp, session, overrides.get(session) or pinned or owner, counts)
        else:
            for key, stamp, *counts in data:
                if key not in agy_seen:
                    agy_seen.add(key)
                    add(totals, stamp, tool, pinned or agy_owners.get(sid, ''), counts)
    for stamp, sid, uid, counts in messages.values():
        if not uid and len(claude_owners[sid]) == 1:
            uid = next(iter(claude_owners[sid]))
        add(totals, stamp, 'Claude', uid, counts)

    def keep(tool, uid, plan, stamp, windows):
        # An unknown account cannot be safely merged into a named quota.
        if not uid:
            return
        key = (tool, uid)
        if key not in quotas or stamp > quotas[key][1]:
            quotas[key] = (plan, stamp, windows)

    for pinned, records, snapshots in codex.values():
        for stamp, uid, plan, *counts in records:
            add(totals, stamp, 'Codex', pinned or uid, counts)
        for uid, plan, stamp, windows in snapshots:
            keep('Codex', pinned or uid, plan, stamp, windows)
    for tool, uid, plan, stamp, windows in db.execute('SELECT * FROM quotas'):
        keep(tool, uid, plan, stamp, json.loads(windows))

    def label(tool, uid):
        if not uid:
            return '未归属'
        if uid in aliases or uid[:8] in aliases:
            return aliases.get(uid) or aliases[uid[:8]]
        if (tool, uid) in names:
            return names[tool, uid]
        if '@' in uid:
            return sources.masked_email(uid)
        return uid[:8]

    accounts = sorted({(tool, uid) for day, tool, uid in totals} | set(quotas),
                      key=lambda k: (k[0], not k[1], k[1]))
    idx = {key: i for i, key in enumerate(accounts)}
    display = []
    for tool, uid in accounts:
        plan, stamp, windows = quotas.get((tool, uid), ('', None, {}))
        display.append(dict(tool=tool, name=label(tool, uid), unknown=not uid, plan=plan,
                            observed=stamp, windows=windows))
    rows = [[day, idx[tool, uid], *values] for (day, tool, uid), values in sorted(totals.items())]
    return dict(accounts=display, rows=rows, timezone='UTC', generated=time.time(),
                warnings=[f'{k} × {v}' for k, v in warnings.items()])


def add(totals, stamp, tool, user, counts):
    day = datetime.fromtimestamp(stamp, UTC).date().isoformat()
    row = totals[day, tool, user]
    for i, count in enumerate(counts):
        row[i] += count


def monthly_totals(data, month):
    totals = Counter()
    for day, idx, *counts in data['rows']:
        if day.startswith(month):
            totals[idx] += sum(counts)
    return totals


def cli(data, month):
    unknown = say('Unknown', '未知')
    fmt = lambda ts: datetime.fromtimestamp(ts, UTC).strftime('%m-%d %H:%M') if ts else unknown
    print(f"\n{month}", say('usage on this computer · UTC', '本机用量 · UTC'))
    totals = monthly_totals(data, month)
    for i, acc in enumerate(data['accounts']):
        if totals[i]:
            print(f"  {acc['tool']:7} {totals[i]:>16,}   {stored(acc['name'])}")
    print(say('  Total  ', '  总计   '), f"{sum(totals.values()):>16,}", say('tokens (cache included)', 'tokens（含缓存）'))
    rows = [row for row in data.get('models', []) if row[0].startswith(month)]
    if rows:
        inputs = sum(sum(row[3:6]) for row in rows)
        hit = sum(row[4] for row in rows) * 100 / inputs if inputs else None
        missing = sum(row[8] for row in rows)
        amount = sum(row[7] for row in rows)
        print(say('  Cache hit rate', '  缓存命中率'), f'{hit:.2f}%' if hit is not None else unknown)
        print(say('  Cost at API prices', '  等效 API 成本'), f'${amount:,.2f}' if missing < sum(totals.values()) else unknown,
              say(f'({missing:,} tokens have no price)', f'（{missing:,} Token 未定价）') if missing else '')
    print(say('\nSubscription limits · latest readings (UTC)', '\n订阅额度 · 最近记录（UTC）'))
    for acc in data['accounts']:
        if not acc['windows']:
            continue
        labels = ({'prolite': 'Pro 100', 'pro': 'Pro 200', 'promax': 'Pro 500', 'plus': 'Plus'}
                  if acc['tool'] == 'Codex' else {'max_5x': 'Max 5×', 'max_20x': 'Max 20×'})
        plan = labels.get(acc['plan'], acc['plan'])
        print(f"  {acc['tool']} {acc['name']} {plan} ·", say('read', '采集于'), fmt(acc['observed']))
        for name, (used, reset) in acc['windows'].items():
            expired = reset and reset <= time.time()
            status = say('used at the time', '当时已用') if expired else say('used', '已用')
            captured = acc.get('windowTimes', {}).get(name, acc['observed'])
            print(say(f'    {stored(name)}: {used:g}% {status} · read {fmt(captured)} · resets {fmt(reset)}',
                      f'    {name} {status} {used:g}% · {fmt(captured)} 记录 · {fmt(reset)} 重置')
                  + (say(' (expired)', '（记录已过期）') if expired else ''))
    for warning in data['warnings']:
        print(say('Note ·', '注意 ·'), stored(warning), file=sys.stderr)


def load_report(month=None, refresh=False):
    config = BASE / 'accounts.json'
    settings = json.loads(config.read_text()) if config.exists() else {}
    data = ledger.load(BASE, HOME, TOOLS, settings, refresh)
    data['month'] = month or datetime.now(UTC).strftime('%Y-%m')
    return data


def render_html(data):
    template = (BASE / 'report.template.html').read_text()
    data = dict(data, warningsEn=[english(w) for w in data['warnings']])
    return template.replace('/*DATA*/', json.dumps(data, ensure_ascii=False).replace('<', r'\u003c'))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=say(__doc__, '本机订阅用量月报。仅 --refresh-agy 会调用 agy 查询订阅额度。'))
    parser.add_argument('--month', help=say('UTC month to open, such as 2026-12', '选择 UTC 自然月，例如 2026-12'), type=lambda s: datetime.strptime(s, '%Y-%m').strftime('%Y-%m'))
    parser.add_argument('--refresh-agy', action='store_true', help=say('ask the official agy CLI for your current limits', '通过官方 agy usage 查询当前账号额度'))
    parser.add_argument('--json', action='store_true', help=say('print masked JSON only', '仅输出脱敏 JSON'))
    parser.add_argument('--html', type=Path, default=BASE / 'report.html', help=say('where to save the report', '网页报告保存位置'))
    args = parser.parse_args()
    if not (BASE/'ledger.sqlite').is_file():
        parser.error(say('Run make build and make once in the project folder first, or try make demo for sample data',
                         '请先在项目目录执行 make build 和 make once，或使用 make demo 查看模拟数据'))
    try:
        data = load_report(args.month, args.refresh_agy)
    except (OSError, sqlite3.Error, ValueError):
        parser.error(say('Could not read your usage. Check accounts.json, database permissions and the collector',
                         '读取失败，请检查 accounts.json、数据库权限和采集器状态'))
    if args.json:
        del data['month']
        print(json.dumps(data, ensure_ascii=False))
        return
    cli(data, data['month'])
    content = render_html(data)
    temp = args.html.with_suffix('.html.tmp')
    temp.write_text(content)
    temp.replace(args.html)
    print(say('\nReport ·', '\n网页月报 ·'), args.html.absolute())


if __name__ == '__main__':
    main()
