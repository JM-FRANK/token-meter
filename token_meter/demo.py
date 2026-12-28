"""Render a self-contained, deterministic preview with fictional activity."""
import argparse
import os
import random
import sqlite3
from contextlib import closing
from datetime import UTC, datetime

from . import ROOT, ledger, meter
from .i18n import say


def build():
    rng = random.Random(42)
    start = datetime(2026, 12, 1, tzinfo=UTC).timestamp()
    now = start + 23*86400 + 12*3600
    clients = [
        ('Claude', 'writer@example.org', 'max_5x', ['claude-opus-5-6', 'claude-sonnet-5-6']),
        ('Codex', 'dev@example.org', 'plus', ['gpt-6.2-sol', 'gpt-6.1-terra']),
        ('Codex', 'studio@example.org', 'prolite', ['gpt-6.3-astra', 'gpt-6-luna']),
        ('agy', 'lab@example.org', '', ['gemini-4-hydrogen']),
    ]
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript((ROOT/'collector/src/schema.sql').read_text())
        for day in range(-4, 24):
            for index, (tool, account, plan, models) in enumerate(clients):
                if day != 23 and rng.random() < .19:
                    continue
                active = start + day*86400 + (8+index)*3600
                periods = [('每周', active + (7-day%7)*86400)]
                if plan != 'prolite':
                    periods.append(('5 小时', active+18000))
                for step in range(rng.randint(6, 14)):
                    ts = active + step*40
                    counts = (rng.randint(700, 6000), rng.randint(5000, 95000),
                              rng.randint(500, 6000) if tool=='Claude' else 0, rng.randint(200, 2600))
                    db.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                               (tool, f'{index}-{day}-{step}', 'demo', 'demo', account,
                                rng.choice(models), ts, *counts, 0))
                    for period, reset in periods:
                        weekly = period == '每周'
                        name = ('gemini-weekly' if weekly else 'gemini-5h') if tool == 'agy' else period
                        used = (day%7)*12 + step*.5 if weekly else 10+index*8+step*1.5
                        db.execute('INSERT INTO samples VALUES(?,?,?,?,?,?,?)',
                                   (tool, account, name, ts, used, reset, plan))
        db.execute("INSERT INTO events VALUES('Codex','unassigned','','','','unknown',?,500,3200,0,110,0)",
                   (now-600,))
        return dict(ledger.report(db, {}, {}, [], now), month='2026-12', demo=True)


def main():
    argparse.ArgumentParser(description=say('Create demo.html with sample data.', '用模拟数据生成 demo.html。')).parse_args()
    os.umask(0o077)
    dest = ROOT/'demo.html'
    dest.write_text(meter.render_html(build()), encoding='utf-8')
    print(dest)
