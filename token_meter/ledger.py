"""Build the public, masked report from the durable meterd ledger."""
import json
import os
import sqlite3
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
import subprocess

from . import agy, pricing, sources, subscriptions
from .migrate import snapshots


def labels(db, home, tools, settings):
    # Display metadata only. No per-request lookups or client modification.
    profiles = {}
    for tool, default in tools.items():
        paths = [default, *settings.get('extra_dirs', {}).get(tool, [])]
        var = {'Claude': 'CLAUDE_CONFIG_DIR', 'Codex': 'CODEX_HOME'}.get(tool)
        if var and os.getenv(var):
            paths.append(os.environ[var])
        profiles[tool] = {Path(p).expanduser().resolve() for p in paths}
    names = {}
    for uid, name in sources.codex_profiles(profiles['Codex'], home/'.cc-switch/cc-switch.db').items():
        names['Codex', uid] = name
    for root in profiles['Claude']:
        paths = [root/'.claude.json', *sorted((root/'backups').glob('.claude.json.backup.*'), reverse=True)]
        if root == tools['Claude']:
            paths.insert(0, home/'.claude.json')
        for path in paths:
            try:
                accounts, _ = sources.claude_quota(path)
            except (OSError, ValueError, TypeError, AttributeError):
                continue
            for uid, email in accounts.items():
                if email:
                    names.setdefault(('Claude', uid), sources.masked_email(email))
    db.execute('CREATE TABLE IF NOT EXISTS labels(tool,account,label,PRIMARY KEY(tool,account))')
    known = {(tool, uid): name for tool, uid, name in db.execute('SELECT * FROM labels')}
    changes = [(tool, uid, name) for (tool, uid), name in names.items() if known.get((tool, uid)) != name]
    if changes:
        db.executemany('INSERT OR REPLACE INTO labels VALUES(?,?,?)', changes)
        known.update(names)
    return known


def period_scope(tool, period):
    if period in ('每周', '5 小时'):
        return ''
    if tool == 'agy' and period in ('gemini-5h', 'gemini-weekly'):
        return 'gemini'
    if tool == 'Claude' and period in ('每周 sonnet', '每周 opus'):
        return period.split()[-1]
    return None


def model_scopes(tool, model):
    yield ''
    if tool == 'agy' and model.startswith('gemini-'):
        yield 'gemini'
    elif tool == 'Claude' and model.startswith('claude-'):
        yield model.split('-')[1]


def has_archive(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='retention'").fetchone()


def activity(db, settings, *, cutoff=None, horizon=None):
    """Apply the same attribution, cost and input split for live and frozen days."""
    overrides = settings.get('sessions', {})
    dirs = settings.get('directory_accounts', {})
    owners = {(t, sid): account for t, sid, account in db.execute(
        'SELECT tool,sid,min(account) FROM identities GROUP BY tool,sid HAVING count(*)=1')}
    totals = defaultdict(lambda: [0, 0, 0, 0, 0., 0])
    local = defaultdict(list)
    historical = defaultdict(lambda: defaultdict(int))
    if cutoff is None and has_archive(db):
        for day, tool, uid, model, *values in db.execute('SELECT * FROM daily'):
            totals[day, (tool, uid), model] = values
            if uid:
                for scope in model_scopes(tool, model):
                    historical[tool, uid, scope][day[:7]] += sum(values[:4])
    sql = 'SELECT tool,root,sid,account,model,ts,plain,cached,written,output,long_write FROM events'
    if horizon is not None:
        sql += ' WHERE ts < ?'
    for tool, root, sid, uid, model, ts, *fields in db.execute(sql, () if horizon is None else (horizon,)):
        account = overrides.get(sid) or dirs.get(root) or uid or owners.get((tool, sid), '')
        counts = fields[:4]
        cost = pricing.equivalent(model, counts, fields[-1])
        if account:
            event = (ts, sum(counts), model, cost)
            for scope in model_scopes(tool, model):
                local[tool, account, scope].append(event)
        if cutoff is not None and ts >= cutoff:
            continue
        day = datetime.fromtimestamp(ts, UTC).date().isoformat()
        row = totals[day, (tool, account), model or '未知模型']
        for i, n in enumerate(counts):
            row[i] += n
        if cost is None:
            row[5] += sum(counts)
        else:
            row[4] += cost
    return totals, local, historical


def streams(db, horizon=None):
    samples = defaultdict(lambda: defaultdict(list))
    archives = {}
    if has_archive(db):
        for tool, uid, period, raw in db.execute('SELECT * FROM quota_history'):
            archives[tool, uid, period] = json.loads(raw)
            samples[tool, uid][period] = []
    sql = 'SELECT * FROM samples'
    if horizon is not None:
        sql += ' WHERE ts < ?'
    sql += ' ORDER BY tool,account,period,ts'
    for tool, uid, window, ts, used, reset, plan in db.execute(sql, () if horizon is None else (horizon,)):
        if uid:
            samples[tool, uid][window].append((ts, used, reset, plan))
    return samples, archives


def report(db, settings, names, warnings, now):
    aliases = settings.get('aliases', {})
    def label(tool, uid):
        if not uid:
            return '未归属'
        name = aliases.get(uid) or aliases.get(uid[:8])
        if name:
            return sources.masked_email(name) if '@' in name else name
        return names.get((tool, uid)) or (sources.masked_email(uid) if '@' in uid else uid[:8])

    totals, local, historical = activity(db, settings)
    samples, archives = streams(db)
    keys = sorted({k for _, k, _ in totals} | set(samples), key=lambda k: (k[0], not k[1], k[1]))
    accounts = []
    for key in keys:
        tool, uid = key
        per_account = samples.get(key, {})
        last = {w: (v[-1] if v else archives[tool, uid, w]['last']) for w,v in per_account.items()}
        observed, _, _, plan = max(last.values(), key=lambda p:p[0], default=(None, None, None, ''))
        windows, refs = {}, {}
        for name, points in per_account.items():
            ts, used, reset, _ = last[name]
            scope = (tool, uid, period_scope(tool, name))
            refs[name] = subscriptions.summarize(
                points or [last[name]], local[scope], now, name,
                archived=archives.get((tool,uid,name)), historical=historical[scope])
            if ts == observed or (tool == 'Claude' and name in ('5 小时', '每周')):
                windows[name] = [used, reset]
        accounts.append(dict(tool=tool, name=label(tool, uid), unknown=not uid, plan=plan,
                             observed=observed, windows=windows, refs=refs,
                             windowTimes={w:last[w][0] for w in windows}))
    idx = {k:i for i,k in enumerate(keys)}
    rows = defaultdict(lambda:[0, 0, 0, 0])
    models = []
    for (day, key, model), v in sorted(totals.items()):
        i = idx[key]
        models.append([day, i, model, *v])
        for j in range(4):
            rows[day, i][j] += v[j]
    return dict(accounts=accounts, rows=[[d, i, *v] for (d, i), v in rows.items()],
                models=models, timezone='UTC', generated=now, prices=pricing.AS_OF, warnings=warnings)


def load(base, home, tools, settings, refresh):
    db = sqlite3.connect((base/'ledger.sqlite').as_uri()+'?mode=rw', uri=True, timeout=6)
    try:
        warnings = []
        names = labels(db, home, tools, settings)
        if refresh:
            try:
                uid, windows = agy.refresh()
                if uid:
                    snapshots(db, 'agy', uid, '', time.time(), windows)
                else:
                    warnings.append('agy 额度返回时无法确定账号')
            except (ValueError, OSError, TypeError, KeyError, subprocess.SubprocessError):
                warnings.append('agy 查询失败，沿用上次快照')
        db.commit()
        db.execute('BEGIN')
        warnings.extend(f'{msg} × {n}' for msg,n in db.execute('SELECT reason,count(*) FROM issues GROUP BY reason'))
        try:
            alive = subprocess.run([base/'meterd', 'ready'], cwd=base, capture_output=True, timeout=2).returncode == 0
        except (OSError, subprocess.SubprocessError):
            alive = False
        if not alive:
            warnings.append('持续采集未运行，显示已入库记录')
        result = report(db, settings, names, warnings, time.time())
        if has_archive(db):
            row = db.execute("SELECT date(cutoff,'unixepoch') FROM retention WHERE id=1").fetchone()
            if row:
                result['archivedBefore'] = row[0]
        return result
    finally:
        db.close()
