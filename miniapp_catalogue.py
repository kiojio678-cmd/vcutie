"""Read-only Mini App catalogue on the existing WSGI server.

Only /miniapp and /miniapp/ are served here. All other requests go unchanged
through the host's original Flask/ProxyFix/auth/domain routing stack. This
module never accesses cookies, initData, secrets, the bot or the database.
"""
from pathlib import Path
from hashlib import sha256
from base64 import b64encode
import re
import logging

LOG = logging.getLogger(__name__)
PATHS = frozenset(('/miniapp', '/miniapp/'))
HTML_FILE = Path(__file__).with_name('miniapp_catalogue.html')


def _headers(body):
    # Inline JS is fixed at deploy time, not derived from client input.
    scripts = re.findall(rb'<script\b[^>]*>(.*?)</script\s*>', body, flags=re.S | re.I)
    hashes = ' '.join("'sha256-" + b64encode(sha256(s).digest()).decode('ascii') + "'" for s in scripts if s.strip())
    csp = ("default-src 'none'; script-src https://telegram.org " + hashes +
           "; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; "
           "object-src 'none'; base-uri 'none'; form-action 'none'; "
           "frame-ancestors https://web.telegram.org https://*.telegram.org;")
    return [('Content-Type', 'text/html; charset=utf-8'),
            ('Content-Length', str(len(body))), ('Cache-Control', 'no-store'),
            ('X-Content-Type-Options', 'nosniff'), ('Referrer-Policy', 'no-referrer'),
            ('Content-Security-Policy', csp),
            ('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')]


class CatalogueMiddleware:
    def __init__(self, app, html):
        self.downstream = app
        self.html = html
        self.headers = _headers(html)

    def __call__(self, environ, start_response):
        if environ.get('PATH_INFO') not in PATHS:
            return self.downstream(environ, start_response)
        method = environ.get('REQUEST_METHOD', 'GET').upper()
        if method not in ('GET', 'HEAD'):
            body = b'Method not allowed\n'
            start_response('405 Method Not Allowed', [
                ('Allow', 'GET, HEAD'), ('Content-Type', 'text/plain; charset=utf-8'),
                ('Content-Length', str(len(body))), ('Cache-Control', 'no-store'),
                ('X-Content-Type-Options', 'nosniff'), ('X-Frame-Options', 'DENY')])
            return [body]
        start_response('200 OK', list(self.headers))
        return [self.html] if method == 'GET' else [b'']


def install(app):
    """Idempotently wrap Flask's existing WSGI stack. Fail closed on missing HTML."""
    if isinstance(app.wsgi_app, CatalogueMiddleware):
        return True
    try:
        html = HTML_FILE.read_bytes()
        if not html.startswith(b'<!doctype html>') or b'telegram-web-app.js' not in html:
            raise ValueError('Invalid catalogue HTML')
    except (OSError, ValueError):
        LOG.exception('V39.1 catalogue unavailable; existing website unchanged')
        return False
    app.wsgi_app = CatalogueMiddleware(app.wsgi_app, html)
    LOG.info('V39.1 read-only membership catalogue available at /miniapp')
    return True
