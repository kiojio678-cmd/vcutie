"""Locked-down restore-only web UI. The Telegram bot is NOT running here.

This portal is available only while an already-paired Turso installation is
missing its Railway local SQLite file. Do not enable regular Admin/user routes.
"""
from __future__ import annotations

from datetime import timedelta
from functools import wraps
from html import escape
import hmac
import logging
import os
from pathlib import Path
import secrets
import tempfile
import time

from flask import Flask, redirect, request, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from database_backend import DatabaseConfig
from recovery_restore import RecoveryError, paired_local_missing, restore_bundle

LOG = logging.getLogger(__name__)
USERNAME = os.getenv('ADMIN_WEB_USERNAME', 'admin').strip()
PASSWORD = os.getenv('ADMIN_WEB_PASSWORD', '')
SECRET = os.getenv('ADMIN_WEB_SECRET', '')
if len(PASSWORD) < 10 or len(SECRET) < 32:
    raise RuntimeError('Recovery portal requires ADMIN_WEB_PASSWORD >=10 and ADMIN_WEB_SECRET >=32.')

app = Flask(__name__)
app.secret_key = SECRET
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=True,
    SESSION_COOKIE_SAMESITE='Strict',
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=45),
    MAX_CONTENT_LENGTH=max(1, min(512, int(os.getenv('RECOVERY_MAX_UPLOAD_MB', '128')))) * 1024 * 1024,
)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
failed_logins: dict[str, list[float]] = {}


@app.after_request
def protective_headers(response):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Robots-Tag'] = 'noindex, nofollow'
    response.headers['Content-Security-Policy'] = (
        "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
        "base-uri 'none'; frame-ancestors 'none'"
    )
    return response


def _csrf():
    value = session.get('recovery_csrf')
    if not value:
        value = secrets.token_urlsafe(32)
        session['recovery_csrf'] = value
    return value


def _verify_csrf():
    real, supplied = session.get('recovery_csrf') or '', str(request.form.get('csrf') or '')
    return bool(real and supplied and hmac.compare_digest(real, supplied))


def _page(inner: str, status: int = 200):
    html = '''<!doctype html><html lang="mr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Railway database recovery</title><style>html{color-scheme:dark}body{font:16px/1.55 system-ui,sans-serif;background:#0b1220;color:#e8eef9;margin:0;padding:24px}
    .card{max-width:650px;margin:7vh auto;padding:28px;border:1px solid #293951;border-radius:18px;background:#111f32}
    h1{font-size:27px;margin-top:0}.warning{color:#ffd592}.error{color:#ffb5b5}input{box-sizing:border-box;display:block;margin:10px 0 18px;padding:12px;background:#0b1524;color:white;border:1px solid #51617e;border-radius:9px;width:100%}
    button{background:#3974db;border:0;border-radius:9px;color:white;font-weight:700;padding:12px 20px;cursor:pointer}small{color:#afbdd4}code{background:#283a56;padding:2px 5px;border-radius:4px}</style></head>
    <body><main class="card"><h1>🔐 Railway Database Recovery</h1>''' + inner + '</main></body></html>'
    return html, status, {'Content-Type': 'text/html; charset=utf-8'}


def _login_form(error='', status=200):
    return _page(
        '<p>सुरक्षित Restore मोड. या वेळी Telegram bot आणि मुख्य वेबसाइट बंद आहेत.</p>'
        + ('<p class="error">' + escape(error) + '</p>' if error else '')
        + '<form method="post" action="/login"><input type="hidden" name="csrf" value="' + escape(_csrf()) + '">'
        '<label>Admin username<input type="text" name="username" autocomplete="username" required></label>'
        '<label>Admin password<input type="password" name="password" autocomplete="current-password" required></label>'
        '<button>Login</button></form>', status=status)


def _logged_in(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if session.get('recovery_login') is True:
            return func(*args, **kwargs)
        return redirect(url_for('login'))
    return wrapper


def _upload_form(error='', status=200):
    cfg = DatabaseConfig.from_env(Path(__file__).resolve().parent)
    if cfg.local_file.exists():
        return _page('<p>Local database आता उपलब्ध आहे. Restore पुन्हा करू नका; hosting service restart करा.</p>')
    return _page(
        '<p><strong>Tursoशी आधीपासून paired installation आहे.</strong> Local Railway database उपलब्ध नाही.</p>'
        + ('<p class="error">' + escape(error) + '</p>' if error else '')
        + '<p class="warning">फक्त तुमच्या या installationमधून घेतलेला पूर्ण <code>.db.bundle.zip</code> backup upload करा. '
          'त्यात database, validity journal आणि identity तिन्ही files हव्यात. '
          'जुन्या Railwayवरील नंतरचा स्थानिक डेटा Tursoमधून परत येत नाही.</p>'
        + '<form method="post" action="/restore" enctype="multipart/form-data">'
        + '<input type="hidden" name="csrf" value="' + escape(_csrf()) + '">'
        + '<label>Backup bundle (.db.bundle.zip)<input type="file" name="bundle" accept=".zip" required></label>'
        + '<button>Verify &amp; Restore</button></form><small>Restore validated only for the existing Turso owner; no cloud pairing reset. '
          'After upload, the bot restarts automatically if running under python main.py.</small>'
        + '<form method="post" action="/logout"><input type="hidden" name="csrf" value="' + escape(_csrf()) + '">'
          '<button type="submit">Logout</button></form>', status=status
    )


@app.get('/healthz')
def healthz():
    return 'RECOVERY_MODE: Telegram bot is offline.\n', 200, {'Content-Type': 'text/plain; charset=utf-8'}


@app.get('/')
def home():
    if not session.get('recovery_login'):
        return _login_form()
    return _upload_form()


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'GET':
        return _login_form()
    if not _verify_csrf():
        return _login_form('Invalid login form. Refresh and retry.', status=400)
    ip = request.remote_addr or '?'
    now = time.monotonic()
    # One worker in main.py; a single hostile IP cannot attempt unlimited passwords.
    attempts = [t for t in failed_logins.get(ip, []) if now - t < 600]
    if len(attempts) >= 8:
        failed_logins[ip] = attempts
        return _login_form('Too many login attempts. Try again later.', status=429)
    given_user = str(request.form.get('username') or '')
    given_pwd = str(request.form.get('password') or '')
    if hmac.compare_digest(given_user, USERNAME) and hmac.compare_digest(given_pwd, PASSWORD):
        failed_logins.pop(ip, None)
        session.clear()
        session['recovery_login'] = True
        session.permanent = True
        _csrf()
        return redirect(url_for('home'))
    attempts.append(now)
    failed_logins[ip] = attempts
    return _login_form('Invalid username or password.', status=401)


@app.post('/logout')
@_logged_in
def logout():
    if not _verify_csrf():
        return _page('<p class="error">Invalid CSRF token.</p>', 400)
    session.clear()
    return redirect(url_for('login'))


@app.post('/restore')
@_logged_in
def restore():
    if not _verify_csrf():
        return _page('<p class="error">Invalid CSRF token.</p>', 400)
    upload = request.files.get('bundle')
    if not upload or not (upload.filename or '').lower().endswith('.zip'):
        return _upload_form('Select the .db.bundle.zip backup file.', status=400)
    cfg = DatabaseConfig.from_env(Path(__file__).resolve().parent)
    if cfg.local_file.exists():
        return _upload_form('Local database already exists. No overwrite is permitted.', status=409)
    cfg.local_file.parent.mkdir(parents=True, exist_ok=True)
    size_limit = app.config['MAX_CONTENT_LENGTH']
    try:
        with tempfile.TemporaryDirectory(prefix='.recovery-incoming-', dir=str(cfg.local_file.parent)) as tmp:
            incoming = Path(tmp) / 'incoming.bundle.zip'
            size = 0
            with incoming.open('xb') as output:
                while True:
                    data = upload.stream.read(1024 * 1024)
                    if not data:
                        break
                    size += len(data)
                    if size > size_limit:
                        raise RecoveryError('Upload exceeds the configured size limit.')
                    output.write(data)
                output.flush()
                os.fsync(output.fileno())
            result = restore_bundle(cfg, incoming)
        LOG.warning('Verified paired Railway database restored: %s', result.db_file.name)
        signal_path = os.getenv('APP_RECOVERY_DONE_FILE', '').strip()
        if signal_path:
            marker = Path(signal_path)
            with marker.open('x') as stream:
                stream.write('paired-backup-restore-complete\n')
                stream.flush()
                os.fsync(stream.fileno())
        return _page('<h2>✅ Verified restore successful</h2>'
                     '<p>डेटाबेस, journal आणि identity जुळले आहेत. Turso pairing बदललेली नाही.</p>'
                     '<p>बॉट सुरू करण्यासाठी recovery page बंद होईल. Normal startupला '
                     'Tursoची सध्याची validity sync होईल.</p>')
    except RecoveryError as exc:
        LOG.warning('Restore refused: %s', exc)
        return _upload_form(str(exc), status=400)
    except Exception:
        LOG.exception('Restore failed; cloud owner has not been reset')
        return _upload_form('Restore failed unexpectedly. Inspect logs and existing volume files before retrying.', status=500)


@app.errorhandler(413)
def oversized_request(_error):
    return _page('<p class="error">Backup archive exceeds the upload limit.</p>', 413)
