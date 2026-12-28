"""Choose English or Chinese for terminal output.

Quota periods and collector issues are stored in Chinese in the ledger. Those
strings are identifiers in existing databases, so translate them for display only.
"""
import os
import re

STORED = [(re.compile(pattern), text) for pattern, text in (
    (r'5 小时', '5-hour'),
    (r'每周', 'Weekly'),
    (r'(\d+) 分钟', r'\1-minute'),
    (r'未归属', 'Unassigned'),
    (r'跳过 (\d+) 行格式异常的记录', r'skipped malformed lines: \1'),
    (r'读取失败', 'read failed'),
    (r'自动归档失败，请检查磁盘和 Python 环境', 'Automatic archiving failed. Check disk space and your Python setup'),
    (r'agy 额度返回时无法确定账号', 'agy returned limits, but the account could not be identified'),
    (r'agy 查询失败，沿用上次快照', 'agy lookup failed. Showing the previous reading'),
    (r'持续采集未运行，显示已入库记录', 'The collector is not running. Showing saved records'),
)]


def chinese():
    choice = next((os.environ[name] for name in ('TOKEN_METER_LANG', 'LC_ALL', 'LC_MESSAGES', 'LANG')
                   if os.environ.get(name)), '')
    return choice.lower().startswith('zh')


def say(en, zh):
    return zh if chinese() else en


def english(text):
    for pattern, replacement in STORED:
        text = pattern.sub(replacement, text)
    return text


def stored(text):
    return text if chinese() else english(text)
