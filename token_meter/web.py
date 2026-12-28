"""Serve the local Token Meter dashboard on loopback."""
import argparse
import json
import os
import sqlite3
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import urlsplit

from . import ROOT, meter
from .i18n import say

HOST, PORT = '127.0.0.1', 18731
BUSY = Lock()
IDENTITY = {'service': 'token-meter-web'}
READ_ERRORS = (OSError, sqlite3.Error, ValueError)
READ_FAILURE = dict(error='report_unavailable', message=say('Could not read your usage', '无法读取本机用量'),
                    remedy=say('Check accounts.json, database permissions and disk space.',
                               '检查 accounts.json、索引文件权限及磁盘空间。'))


class Dashboard(BaseHTTPRequestHandler):
    def reply(self, status, payload, mime='application/json'):
        if mime == 'application/json':
            payload = json.dumps(payload, ensure_ascii=False)
        body = payload.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get('Host') not in (f'{HOST}:{PORT}', f'localhost:{PORT}'):
            return self.reply(403, {'error': 'local_only'})
        path = urlsplit(self.path).path
        if path == '/health':
            return self.reply(200, dict(IDENTITY, idle=not BUSY.locked()))
        if path != '/':
            return self.reply(404, {'error': 'not_found'})
        with BUSY:
            try:
                html = meter.render_html(meter.load_report())
            except READ_ERRORS:
                return self.reply(500, READ_FAILURE)
            self.reply(200, html, 'text/html')

    def log_message(self, *args):
        pass  # Do not keep URLs or browser details in service logs.


def check(idle):
    conn = HTTPConnection(HOST, PORT, timeout=2)
    try:
        conn.request('GET', '/health')
        response = conn.getresponse()
        data = json.loads(response.read())
        return response.status == 200 and data.get('service') == IDENTITY['service'] and (
            not idle or data.get('idle') is True)
    except (OSError, ValueError):
        return False
    finally:
        conn.close()


def serve():
    os.umask(0o077)
    with ThreadingHTTPServer((HOST, PORT), Dashboard) as server:
        print(f'Token Meter  http://{HOST}:{PORT}/', flush=True)
        server.serve_forever()


def main():
    global PORT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=PORT)
    PORT = parser.parse_args().port
    if not 1 <= PORT <= 65535:
        parser.error(say('Port must be between 1 and 65535', '端口范围为 1–65535'))
    if not (ROOT/'ledger.sqlite').is_file():
        parser.error(say('Run make build and make once in the project folder first',
                         '请先在项目内执行 make build 和 make once'))
    try:
        serve()
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        parser.error(say(f'Could not start the dashboard ({exc})', f'无法启动本机网页 ({exc})'))
