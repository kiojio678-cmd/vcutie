"""One Railway service: recovery-only portal OR bot + admin web, one volume.

When a previously paired Turso has lost its local Railway SQLite file, do not
start any Telegram jobs or the normal web dashboard. Instead, a password-guarded
recovery portal accepts ONE matching database+journal+identity bundle. After a
verified restore, the portal stops and the regular bot/web child processes start.
"""
from __future__ import annotations
import hashlib
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import tempfile
import time
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent


def enabled(name, default='0'):
    return os.getenv(name, default).strip().lower() in ('1', 'true', 'yes', 'on')


def main():
    load_dotenv(ROOT / '.env')
    admin_enabled = enabled('WEB_ADMIN_ENABLED', '1' if os.getenv('ADMIN_WEB_PASSWORD') else '0')
    user_site_enabled = enabled('USER_SITE_ENABLED', '1')
    web_enabled = admin_enabled or user_site_enabled
    if admin_enabled:
        if len(os.getenv('ADMIN_WEB_PASSWORD', '')) < 10 or len(os.getenv('ADMIN_WEB_SECRET', '')) < 32:
            raise RuntimeError('Web admin requires ADMIN_WEB_PASSWORD (>=10 chars) and ADMIN_WEB_SECRET (>=32 chars).')
    if user_site_enabled:
        site_secret = os.getenv('USER_SITE_SECRET', '').strip() or os.getenv('ADMIN_WEB_SECRET', '').strip()
        if len(site_secret) < 32:
            bot_token = os.getenv('BOT_TOKEN', '').strip()
            if bot_token:
                site_secret = hashlib.sha256(('premium-user-site-v1:' + bot_token).encode('utf-8')).hexdigest()
        if len(site_secret) < 32:
            raise RuntimeError('User website needs USER_SITE_SECRET/ADMIN_WEB_SECRET (>=32 chars) or a valid BOT_TOKEN fallback.')

    ready = Path(tempfile.gettempdir()) / ('premium-bot-ready-' + str(os.getpid()) + '.json')
    marker = Path(tempfile.gettempdir()) / ('premium-recovery-done-' + str(os.getpid()) + '-' + secrets.token_hex(12))
    ready.unlink(missing_ok=True)
    marker.unlink(missing_ok=True)
    env = os.environ.copy()
    env['APP_READY_FILE'] = str(ready)
    env['PYTHONUNBUFFERED'] = '1'
    children = []
    stopping = False

    def stop(signum=None, frame=None):
        nonlocal stopping
        stopping = True
        for child in children:
            if child.poll() is None:
                child.terminate()

    def spawn_web(module_name: str, with_env: dict):
        port = int(os.getenv('PORT', '8080'))
        web = subprocess.Popen(
            [sys.executable, '-m', 'gunicorn', '--bind', f'0.0.0.0:{port}',
             '--workers', '1', '--threads', '4', '--timeout', '180',
             '--access-logfile', '-', '--error-logfile', '-', module_name + ':app'],
            cwd=ROOT, env=with_env)
        children.append(web)
        return web

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        # A *read-only* Turso pairing probe. Never seed the old cloud into an
        # already-paired replacement volume; that loses Railway-only history.
        from database_backend import DatabaseConfig
        from recovery_restore import paired_local_missing
        config = DatabaseConfig.from_env(ROOT)
        needs_restore = paired_local_missing(config)
        if needs_restore:
            if not enabled('RECOVERY_PORTAL_ENABLED', '1'):
                raise RuntimeError('The paired Turso local database is missing and recovery portal is disabled.')
            if len(os.getenv('ADMIN_WEB_PASSWORD', '')) < 10 or len(os.getenv('ADMIN_WEB_SECRET', '')) < 32:
                raise RuntimeError('Paired Turso needs a Railway backup. Configure ADMIN_WEB_PASSWORD (>=10) and ADMIN_WEB_SECRET (>=32) to activate the secured recovery portal.')
            recovery_env = env.copy()
            recovery_env['APP_RECOVERY_DONE_FILE'] = str(marker)
            recovery_web = spawn_web('recovery_web', recovery_env)
            print('RECOVERY ONLY: paired Turso is connected, but local Railway DB is missing. Telegram bot / normal web are OFF.', flush=True)
            print('Open your Railway public HTTPS domain and log in with ADMIN_WEB_USERNAME / ADMIN_WEB_PASSWORD to restore a verified .db.bundle.zip.', flush=True)
            while not marker.is_file():
                if stopping:
                    return 0
                if recovery_web.poll() is not None:
                    return recovery_web.returncode or 1
                time.sleep(0.5)
            if not config.local_file.is_file():
                raise RuntimeError('Recovery completion marker exists without a local database. Bot remains stopped.')
            # Give HTTP a chance to return the success response before stopping
            # gunicorn and replacing it with the regular admin/user website.
            time.sleep(2)
            recovery_web.terminate()
            try:
                recovery_web.wait(timeout=20)
            except subprocess.TimeoutExpired:
                recovery_web.kill()
                recovery_web.wait()
            children.remove(recovery_web)
            marker.unlink(missing_ok=True)
            if stopping:
                return 0
            print('Verified database restored. Starting normal bot and website.', flush=True)

        bot = subprocess.Popen([sys.executable, '-u', 'final_demo_bot_group_v9_final_railway.py'], cwd=ROOT, env=env)
        children.append(bot)
        if web_enabled:
            deadline = time.monotonic() + 900
            while not ready.exists():
                if stopping:
                    return 0
                if bot.poll() is not None:
                    return bot.returncode or 1
                if time.monotonic() > deadline:
                    raise RuntimeError('Bot startup exceeded 15 minutes; web was not started.')
                time.sleep(0.5)
            spawn_web('admin_web', env)
            print('Web server + bot share the same Railway local database; signed user site is available when enabled.', flush=True)
        else:
            print('WEB_ADMIN_ENABLED=0 and USER_SITE_ENABLED=0: running bot only.', flush=True)
        while not stopping:
            for child in children:
                if child.poll() is not None:
                    return child.returncode or 1
            time.sleep(0.5)
        return 0
    finally:
        stop()
        for child in children:
            try:
                child.wait(timeout=25)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        ready.unlink(missing_ok=True)
        marker.unlink(missing_ok=True)


if __name__ == '__main__':
    raise SystemExit(main())
