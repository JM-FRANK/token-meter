"""Convert CLI metadata into token counters and quota snapshots."""
import base64
import json
import sqlite3

from . import agy
from .timestamps import epoch


def masked_email(email):
    prefix, _, domain = email.partition('@')
    start = prefix[:2] if len(prefix) > 2 else prefix[:-1]
    end = prefix[-2:] if len(prefix) > 4 else ''
    return start + '••' + end + '@' + domain


def codex_identity(uid, identity):
    """Display metadata only. Never use local claims to authorize requests."""
    if not isinstance(uid, str) or not uid or not isinstance(identity, str):
        return None
    try:
        _, payload, _ = identity.split('.')
        claims = json.loads(base64.urlsafe_b64decode(payload + '==='))
    except ValueError:
        return None
    if not isinstance(claims, dict) or claims.get('iss') != 'https://auth.openai.com':
        return None
    account = claims.get('https://api.openai.com/auth')
    if not isinstance(account, dict) or account.get('chatgpt_account_id') != uid:
        return None
    email = claims.get('email')
    if (claims.get('email_verified') is not True or not isinstance(email, str)
            or email.count('@') != 1 or not all(email.split('@')) or not email.isprintable()):
        return None
    return masked_email(email)


def codex_profiles(roots, switch_db):
    """Look up local display labels by full account ID, never by plan."""
    matches = {}

    def record(uid, identity):
        label = codex_identity(uid, identity)
        if label:
            matches.setdefault(uid, set()).add(label)

    for root in roots:
        try:
            with (root / 'auth.json').open() as stream:
                tokens = json.load(stream).get('tokens') or {}
            record(tokens.get('account_id'), tokens.get('id_token'))
        except (OSError, ValueError, AttributeError):
            continue  # Optional. Some profiles use an OS keyring.
    if switch_db.is_file():
        try:
            conn = sqlite3.connect(switch_db.as_uri() + '?mode=ro', uri=True, timeout=1)
            try:
                for uid, identity in conn.execute("""
                        SELECT json_extract(settings_config, '$.auth.tokens.account_id'),
                               json_extract(settings_config, '$.auth.tokens.id_token')
                        FROM providers WHERE app_type='codex' AND category='official'
                        AND json_valid(settings_config)"""):
                    record(uid, identity)
            finally:
                conn.close()
        except sqlite3.Error:
            pass  # Optional. Missing labels fall back to the short account ID.
    return {uid: next(iter(labels)) if len(labels) == 1 else '' for uid, labels in matches.items()}


def lines(path, matches):
    with path.open('rb') as stream:
        for line in stream:
            if not matches(line):
                continue
            try:
                data = json.loads(line)
            except ValueError:
                if line.endswith(b'\n'):
                    raise
                continue  # CLI is appending a record. Retry after file size changes.
            if isinstance(data, dict):
                yield data


def codex(path):
    def matches(line):
        head = line[:256]
        return b'"session_meta"' in head or b'"token_count"' in head

    previous = None
    owner = first_plan = ''
    switched = False
    session = None
    records = []
    quotas = {}
    for event in lines(path, matches):
        p = event.get('payload') or {}
        if event.get('type') == 'session_meta' and session is None:
            # A fork can contain a second session_meta copied from its parent.
            session = p.get('id') or path.stem
            owner = p.get('creator_account_id') or ''
        if event.get('type') != 'event_msg' or p.get('type') != 'token_count':
            continue
        stamp = epoch(event['timestamp'])
        rate = p.get('rate_limits') or {}
        plan = rate.get('plan_type') or ''
        if plan:
            first_plan = first_plan or plan
            switched |= plan != first_plan
        account = owner if not switched else ''
        if rate.get('limit_id') in (None, 'codex'):
            windows = {}
            for slot in ('primary', 'secondary'):
                w = rate.get(slot) or {}
                if w.get('used_percent') is not None:
                    mins = w.get('window_minutes')
                    name = {300: '5 小时', 10080: '每周'}.get(mins, f'{mins} 分钟' if mins else slot)
                    windows[name] = [w['used_percent'], w.get('resets_at')]
            if windows:
                quotas[account, plan] = [account, plan, stamp, windows]

        info = p.get('info') or {}
        total = info.get('total_token_usage') or {}
        last = info.get('last_token_usage') or {}
        if total and previous == total:
            continue  # repeated when only rate limits have changed
        use = last
        if not use and total:
            if previous and total.get('total_tokens', 0) >= previous.get('total_tokens', 0):
                use = {k: max(0, v - previous.get(k, 0)) for k, v in total.items() if isinstance(v, int)}
            elif not previous:
                use = total
        if total:
            previous = total
        if use:
            # Both cached input and reasoning output are already in the counts.
            inp = use.get('input_tokens', 0)
            read = min(inp, use.get('cached_input_tokens', 0))
            write = min(inp - read, use.get('cache_write_input_tokens', 0))
            out = use.get('output_tokens', 0)
            if inp + out:
                records.append([stamp, account, plan, inp - read - write, read, write, out])
    return [owner, first_plan, records, list(quotas.values())]


def claude(path):
    def matches(line):
        return b'"session-owner"' in line[:150] or (b'"usage"' in line and b'"assistant"' in line)

    owners = {}
    observed = set()
    messages = {}
    for event in lines(path, matches):
        sid = event.get('sessionId') or path.stem
        if event.get('type') == 'session-owner':
            owners[sid] = event.get('accountUuid') or ''
            observed.add((sid, owners[sid]))
            continue
        if event.get('type') != 'assistant':
            continue
        msg = event.get('message') or {}
        u = msg.get('usage')
        if not u or msg.get('model') == '<synthetic>':
            continue
        key = (msg.get('id') or event.get('uuid'), event.get('requestId'))
        if not key[0]:
            continue
        counts = [u.get(k) or 0 for k in ('input_tokens', 'cache_read_input_tokens',
                                         'cache_creation_input_tokens', 'output_tokens')]
        if not any(counts):
            continue
        # One API response is often written once per content block.
        if key not in messages or sum(counts) > sum(messages[key][-4:]):
            stamp = epoch(event['timestamp'])
            messages[key] = [*key, stamp, sid, owners.get(sid, ''), *counts]
    return [list(observed), list(messages.values())]


def claude_quota(path):
    with path.open() as file:
        obj = json.load(file)
    names = {k: v.get('emailAddress') for k, v in (obj.get('knownAccounts') or {}).items()
             if isinstance(v, dict)}
    account = obj.get('oauthAccount') or {}
    if account.get('accountUuid'):
        names[account['accountUuid']] = account.get('emailAddress')
    data = obj.get('cachedUsageUtilization') or {}
    uid = data.get('accountUuid') or ''
    tier = ''
    if uid and uid == account.get('accountUuid'):
        tier = (account.get('organizationRateLimitTier') or '').removeprefix('default_claude_')
    windows = {}
    for k, v in (data.get('utilization') or {}).items():
        if not isinstance(v, dict) or not k.startswith(('five_hour', 'seven_day')):
            continue
        used = v.get('utilization_precise')
        if used is None:
            used = v.get('utilization')
        if used is not None:
            reset = v.get('resets_at')
            name = k.replace('five_hour', '5 小时').replace('seven_day', '每周').replace('_', ' ')
            windows[name] = [used, epoch(reset) if reset else None]
    return names, (uid, tier, (data.get('fetchedAtMs') or 0) / 1000, windows)


def files(tool, root):
    if tool == 'Codex':
        for folder in ('sessions', 'archived_sessions'):
            for p in (root / folder).rglob('*.jsonl'):
                yield p, p.stem[-36:], codex
    elif tool == 'Claude':
        for p in (root / 'projects').rglob('*.jsonl'):
            key = f'{p.parent.parent.name}/{p.stem}' if p.parent.name == 'subagents' else p.stem
            yield p, key, claude
    elif tool == 'agy':
        for p in (root / 'conversations').glob('*.db'):
            yield p, p.stem, agy.steps
