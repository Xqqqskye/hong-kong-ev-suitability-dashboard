"""Serve raster statistics and the fleet simulation API and dashboard."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
import argparse
import gzip
import json
import sqlite3
from .fleet import DATA, run_experiment, validate

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = """CREATE TABLE IF NOT EXISTS layers (
 name TEXT PRIMARY KEY, cell_count INTEGER NOT NULL CHECK(cell_count >= 0),
 minimum REAL NOT NULL, maximum REAL NOT NULL, mean REAL NOT NULL,
 cellarea_m2 REAL NOT NULL CHECK(cellarea_m2 > 0), percentiles TEXT NOT NULL);
"""

def connect(path):
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    return db

def initialize(path, source=ROOT / 'stats.json'):
    """Idempotently import the committed raster-derived metadata."""
    data = json.loads(Path(source).read_text(encoding='utf-8'))
    if set(data) != {'score', 'del'}:
        raise ValueError('Expected exactly score and del datasets')
    with closing(connect(path)) as db:
        with db:
            db.executescript(SCHEMA)
            for name, item in data.items():
                db.execute('''INSERT INTO layers VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(name) DO UPDATE SET cell_count=excluded.cell_count,
                    minimum=excluded.minimum, maximum=excluded.maximum, mean=excluded.mean,
                    cellarea_m2=excluded.cellarea_m2, percentiles=excluded.percentiles''',
                    (name, item['count'], item['min'], item['max'], item['mean'],
                     item['cellarea_m2'], json.dumps(item['percentiles'])))

def get_layer(db_path, name):
    with closing(connect(db_path)) as db:
        row = db.execute('SELECT * FROM layers WHERE name = ?', (name,)).fetchone()
    if row is None:
        return None
    result = dict(row)
    result['percentiles'] = json.loads(result['percentiles'])
    result['area_km2'] = result['cell_count'] * result['cellarea_m2'] / 1_000_000
    return result

def dispatch(db_path, path):
    if path == '/api/v1/health':
        return 200, {'status': 'ok'}
    if path == '/api/v1/layers':
        return 200, {'layers': [get_layer(db_path, key) for key in ('score', 'del')]}
    if path.startswith('/api/v1/layers/'):
        key = path.removeprefix('/api/v1/layers/')
        layer = get_layer(db_path, key)
        return (200, layer) if layer else (404, {'error': 'layer_not_found'})
    if path == '/api/v1/comparison':
        before, after = get_layer(db_path, 'score'), get_layer(db_path, 'del')
        return 200, {'before': before, 'after': after,
            'count_difference': before['cell_count'] - after['cell_count'],
            'note': 'Count differences alone do not prove spatial subset or cause of removal.'}
    return 404, {'error': 'not_found'}

def handler_for(db_path):
    class Handler(BaseHTTPRequestHandler):
        def respond(self, status, payload, content_type, encoding=None):
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            if encoding:
                self.send_header('Content-Encoding', encoding)
            self.end_headers()
            self.wfile.write(payload)

        def json_response(self, status, body):
            payload = json.dumps(body, ensure_ascii=False, allow_nan=False).encode('utf-8')
            self.respond(status, payload, 'application/json; charset=utf-8')

        def do_GET(self):
            path = urlparse(self.path).path
            assets = {'/': ('index.html', 'text/html'), '/styles.css': ('styles.css', 'text/css'),
                      '/app.js': ('app.js', 'text/javascript')}
            try:
                if path in assets:
                    name, content_type = assets[path]
                    self.respond(200, (ROOT / 'frontend' / name).read_bytes(), content_type + '; charset=utf-8')
                    return
                if path == '/api/v1/network':
                    accepts_gzip = any(
                        token.strip() == "gzip" for token in self.headers.get('Accept-Encoding', '').split(',')
                    )
                    raw = DATA.read_bytes()
                    payload = raw if accepts_gzip else gzip.decompress(raw)
                    self.respond(200, payload, 'application/json; charset=utf-8',
                                 'gzip' if accepts_gzip else None)
                    return
                status, body = dispatch(db_path, path)
            except ConnectionError:
                return
            except (sqlite3.Error, OSError):
                status, body = 503, {'error': 'data_unavailable'}
            self.json_response(status, body)

        def do_POST(self):
            if urlparse(self.path).path != '/api/v1/dispatch':
                self.json_response(404, {'error': 'not_found'})
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 4096:
                    raise ValueError('Expected a JSON body of 1 to 4096 bytes')
                params = validate(json.loads(self.rfile.read(length)))
            except ValueError as exc:
                self.close_connection = True
                self.json_response(400, {'error': 'invalid_request', 'detail': str(exc)})
                return
            except OSError:
                self.json_response(503, {'error': 'data_unavailable'})
                return
            try:
                self.json_response(200, run_experiment(*params))
            except ConnectionError:
                return
            except OSError:
                self.json_response(503, {'error': 'data_unavailable'})
    return Handler

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--db', default=str(ROOT / 'data.sqlite3'))
    args = parser.parse_args()
    initialize(args.db)
    server = ThreadingHTTPServer((args.host, args.port), handler_for(args.db))
    print(f'API listening on http://{args.host}:{args.port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

if __name__ == '__main__':
    main()
