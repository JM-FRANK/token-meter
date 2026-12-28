"""Read only Antigravity CLI usage metadata and official quota output."""
import json
import re
import sqlite3
import subprocess
import tempfile
from pathlib import Path

from .timestamps import epoch

EMAIL = re.compile(r'server_oauth\.go:\d+\] applyAuthResult: email=([^,\s]+@[^,\s]+)')
CREATED = re.compile(r'\] Created conversation ([\da-f-]{36})\b')


def identities(log):
    account = None
    with log.open(errors="replace") as stream:
        for line in stream:
            match = EMAIL.search(line)
            if match:
                account = match[1].lower()
                yield None, account
            match = CREATED.search(line)
            if match and account:
                yield match[1], account


def varint(buf, pos):
    value = 0
    for shift in range(0, 70, 7):
        if pos >= len(buf):
            raise ValueError("Truncated integer")
        byte = buf[pos]
        pos += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, pos
    raise ValueError("Integer is too long")


def fields(buf):
    """Read scalar and length-delimited protobuf fields without decoding text."""
    pos = 0
    while pos < len(buf):
        tag, pos = varint(buf, pos)
        wire = tag & 7
        if tag < 8:
            raise ValueError("Invalid field number")
        if wire == 0:
            value, pos = varint(buf, pos)
        else:
            if wire == 2:
                size, pos = varint(buf, pos)
            elif wire in (1, 5):
                size = 8 if wire == 1 else 4
            else:
                raise ValueError("Unknown field format")
            if pos + size > len(buf):
                raise ValueError("Incomplete field")
            value = buf[pos:pos + size]
            pos += size
        yield tag >> 3, value


def steps(path):
    # CortexStepMetadata.created_at = 1, model_usage = 9. gen_metadata
    # repeats the same generations. Thinking is part of output_tokens.
    con = sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=2)
    rows = []
    try:
        for idx, blob in con.execute("SELECT idx, metadata FROM steps WHERE metadata IS NOT NULL"):
            meta = dict(fields(blob))
            if 9 not in meta:
                continue
            usage = dict(fields(meta[9]))
            stamp = dict(fields(meta[1]))[1]
            counts = [usage.get(i, 0) for i in (2, 5, 4, 3)]
            if any(counts):
                msg = usage.get(7) or usage.get(11)
                key = msg.hex() if msg else f"{path.stem}/{idx}"
                rows.append([key, stamp, *counts])
    finally:
        con.close()
    return rows


def parse_quota(result):
    windows = {}
    for group in result['command']['data']['groups']:
        for bucket in group['buckets']:
            remaining = bucket.get('remaining_fraction')
            if remaining is None:
                continue
            name = bucket['id']
            reset = bucket.get('reset_time')
            windows[name] = [round(100 * (1 - float(remaining)), 2),
                             epoch(reset) if reset else None]
    if not windows:
        raise ValueError("No quota windows")
    return windows


def refresh():
    # The command output has no account field. Bind only to this invocation's
    # own authentication notice. A different running CLI may have another login.
    with tempfile.TemporaryDirectory(prefix='token-meter-') as folder:
        log = Path(folder) / 'usage.log'
        proc = subprocess.run(['agy', '--log-file', str(log), 'usage', '--json'],
                              capture_output=True, timeout=40, check=True)
        windows = parse_quota(json.loads(proc.stdout))
        users = {user for _, user in identities(log)} if log.exists() else set()
        return (users.pop() if len(users) == 1 else ''), windows
