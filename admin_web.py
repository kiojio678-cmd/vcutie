from __future__ import annotations
import base64, csv, hmac, io, json, os, secrets, sqlite3, time, hashlib
from decimal import Decimal, InvalidOperation
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlparse
from functools import wraps
from flask import Flask, abort, flash, make_response, redirect, render_template, request, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix
from database_backend import DatabaseConfig, DatabaseRouter, ValidityPending
from turso_validity import ValidityConflict, ValidityUnavailable
import subscription_service
import group_access_rules as group_rules
import secret_logging
from web_action_events import notify as notify_web_actions
import logging

BASE_DIR=os.path.dirname(os.path.abspath(__file__))
logging.basicConfig(level=logging.INFO)
secret_logging.install()
WEB_USERNAME=os.getenv('ADMIN_WEB_USERNAME','admin').strip()
WEB_PASSWORD=os.getenv('ADMIN_WEB_PASSWORD','')
WEB_SECRET=os.getenv('ADMIN_WEB_SECRET','')
ADMIN_ID=int(os.getenv('ADMIN_CHAT_ID','0') or 0)
BOT_TOKEN_PORTAL=os.getenv('BOT_TOKEN','').strip()
BOT_USERNAME_PORTAL=(os.getenv('BOT_USERNAME','Marathipaidbot').strip().lstrip('@') or 'Marathipaidbot')
USER_WEB_ENABLED=os.getenv('USER_WEB_ENABLED','1').strip().lower() not in {'0','false','no','off'}
USER_WEB_AUTH_MAX_AGE=max(300,int(os.getenv('USER_WEB_AUTH_MAX_AGE_SECONDS','86400') or 86400))
# Normal signed-link user website. This is intentionally separate from the
# Telegram Mini App flow. The bot signs the Telegram user_id into a short-lived
# URL; the website verifies it server-side and then reads the SAME local DB.
USER_SITE_ENABLED=os.getenv('USER_SITE_ENABLED','1').strip().lower() not in {'0','false','no','off'}
USER_SITE_BASE_URL_ENV=os.getenv('USER_SITE_BASE_URL','').strip()
USER_SITE_DOMAIN=os.getenv('USER_SITE_DOMAIN','').strip().lower()
if USER_SITE_DOMAIN:
    USER_SITE_DOMAIN=USER_SITE_DOMAIN.replace('https://','').replace('http://','').split('/',1)[0].split(':',1)[0]
elif USER_SITE_BASE_URL_ENV:
    try:
        USER_SITE_DOMAIN=(urlparse(USER_SITE_BASE_URL_ENV).hostname or '').strip().lower()
    except Exception:
        USER_SITE_DOMAIN=''
USER_SITE_SECRET=(os.getenv('USER_SITE_SECRET','').strip() or os.getenv('ADMIN_WEB_SECRET','').strip())
if len(USER_SITE_SECRET)<32 and BOT_TOKEN_PORTAL:
    USER_SITE_SECRET=hashlib.sha256(('premium-user-site-v1:' + BOT_TOKEN_PORTAL).encode('utf-8')).hexdigest()
USER_SITE_TOKEN_MAX_AGE=max(300,int(os.getenv('USER_SITE_TOKEN_TTL_SECONDS','900') or 900))
PORTAL_UPI_ID=os.getenv('UPI_ID','').strip()
PORTAL_PLANS={
    'regular_150':{'family':'regular','amount':150,'title':'Marathi Premium','validity':'30 Days','qr':'payment_qr_150.jpg'},
    'regular_300':{'family':'regular','amount':300,'title':'Full Premium','validity':'30 Days (Bot direct 30+15 Days only)','qr':'payment_qr_300.jpg'},
    'album_275':{'family':'lifetime','amount':275,'title':'Album Premium','validity':'Lifetime ♾️','qr':'payment_qr_album_275.png'},
    'bbc_399':{'family':'lifetime','amount':399,'title':'BBC Premium','validity':'Lifetime ♾️','qr':'payment_qr_bbc_399.png'},
    'combo_550':{'family':'lifetime','amount':550,'title':'BBC + Album Combo','validity':'Lifetime ♾️','qr':'payment_qr_combo_550.png'},
    'combo_750':{'family':'lifetime','amount':750,'title':'Mom + Real Mom Son + BBC + Album (4 Groups)','validity':'Lifetime ♾️','qr':os.getenv('QR_FILE_LIFETIME_COMBO_750','payment_qr_combo_750.png')},
}
WEB_ADMIN_ACTIVE=os.getenv('WEB_ADMIN_ENABLED','1' if WEB_PASSWORD else '0').strip().lower() in {'1','true','yes','on'}
if WEB_ADMIN_ACTIVE:
    if not WEB_PASSWORD: raise RuntimeError('ADMIN_WEB_PASSWORD is required')
    if len(WEB_PASSWORD)<10: raise RuntimeError('ADMIN_WEB_PASSWORD must be at least 10 characters')
    if len(WEB_SECRET)<32: raise RuntimeError('ADMIN_WEB_SECRET must be at least 32 characters')
if USER_SITE_ENABLED and len(USER_SITE_SECRET)<32:
    raise RuntimeError('User website needs USER_SITE_SECRET/ADMIN_WEB_SECRET (>=32 chars) or BOT_TOKEN fallback')
DATABASE=DatabaseRouter(DatabaseConfig.from_env(BASE_DIR))
app=Flask(__name__); app.secret_key=(WEB_SECRET or USER_SITE_SECRET)
app.config.update(SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SECURE=True,SESSION_COOKIE_SAMESITE='Lax',PERMANENT_SESSION_LIFETIME=timedelta(hours=12),MAX_CONTENT_LENGTH=1024*1024)
app.wsgi_app=ProxyFix(app.wsgi_app,x_for=1,x_proto=1)

def _request_hostname():
    host=(request.host or '').strip().lower()
    return host.split(':',1)[0]

def _user_site_landing_response(message=None, status=200):
    # Dedicated user-domain root must not depend on templates, DB health or admin context.
    text = message or 'Telegram Bot मधील 🌐 My Account / Website button वापरून तुमचे account उघडा.'
    body = f'''<!doctype html><html lang="mr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>My Premium</title><style>:root{{color-scheme:dark}}*{{box-sizing:border-box}}body{{margin:0;min-height:100vh;font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:radial-gradient(circle at top,#263a63 0,#101421 42%,#080a0f 100%);color:#fff;display:grid;place-items:center;padding:22px}}.card{{width:min(620px,100%);padding:34px 28px;border:1px solid rgba(255,255,255,.12);border-radius:24px;background:rgba(16,20,33,.9);box-shadow:0 24px 80px rgba(0,0,0,.38);text-align:center}}.badge{{display:inline-block;padding:7px 12px;border-radius:999px;background:rgba(89,145,255,.14);color:#aecdff;font-weight:700;font-size:13px}}h1{{font-size:clamp(28px,6vw,44px);margin:16px 0 10px}}p{{color:#cbd2e3;line-height:1.65;font-size:16px;margin:0 auto;max-width:480px}}.hint{{margin-top:18px;color:#8792aa;font-size:14px}}</style></head><body><main class="card"><span class="badge">Telegram Premium Account</span><h1>🌐 My Account</h1><p>{text}</p><div class="hint">Login किंवा User ID manually टाकण्याची गरज नाही.</div></main></body></html>'''
    response=make_response(body,status)
    response.headers['Content-Type']='text/html; charset=utf-8'
    response.headers['Cache-Control']='no-store'
    return response

def _split_user_and_admin_domains():
    # One Railway service may have two public domains.  When USER_SITE_DOMAIN
    # matches the current Host header, expose only the limited signed user site
    # on that domain; keep the normal admin routes on the other domain.
    if not USER_SITE_ENABLED or not USER_SITE_DOMAIN or _request_hostname()!=USER_SITE_DOMAIN:
        return None
    path=request.path or '/'
    if path=='/':
        token_value=str(request.args.get('token') or '').strip()
        if token_value:
            return redirect(url_for('user_site_open',token=token_value))
        if session.get('user_site_user_id'):
            return redirect(url_for('user_site_dashboard'))
        return _user_site_landing_response()
    if path=='/healthz' or path=='/user' or path=='/user/open' or path.startswith('/user/') or path.startswith('/static/'):
        return None
    # Never expose the admin login/dashboard/routes on the dedicated user domain.
    return redirect('/')

if hasattr(app,'before_request'):
    app.before_request(_split_user_and_admin_domains)

_failed={}
def db(): return DATABASE.connect(primary=True)
def nowiso(): return datetime.now(timezone.utc).isoformat()
def dtfmt(v):
    if not v:return '—'
    try:
        d=datetime.fromisoformat(str(v)); d=d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone(timedelta(hours=5,minutes=30))).strftime('%d %b %Y, %I:%M %p')
    except:return str(v)
app.jinja_env.filters['dt']=dtfmt

def table_exists(c,t): return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(t,)).fetchone())
def cols(c,t): return [r[1] for r in c.execute(f'PRAGMA table_info({t})').fetchall()] if table_exists(c,t) else []
def safe_count(c,t,where='',args=()):
    if not table_exists(c,t): return 0
    return c.execute(f'SELECT COUNT(*) FROM {t} '+(f'WHERE {where}' if where else ''),args).fetchone()[0]
def token():
    x=session.get('csrf')
    if not x:x=secrets.token_urlsafe(32);session['csrf']=x
    return x
@app.context_processor
def globals_():
    health = DATABASE.status() if session.get('admin_ok') else {}
    return {'csrf_token':token,'web_username':WEB_USERNAME,'db_health':health}
def csrf():
    provided=str(request.form.get('csrf_token',''));expected=str(session.get('csrf',''))
    if not provided or not expected or not hmac.compare_digest(provided,expected): abort(400,'Invalid CSRF token')
def auth(fn):
    @wraps(fn)
    def w(*a,**k): return fn(*a,**k) if session.get('admin_ok') else redirect(url_for('login',next=request.path))
    return w
def log(action,uid=None,details=''):
    c=db()
    try:
        if table_exists(c,'admin_logs'):
            c.execute('INSERT INTO admin_logs(admin_id,action,target_user_id,details,created_at) VALUES(?,?,?,?,?)',(ADMIN_ID,action,uid,details[:500],nowiso()));c.commit()
    finally:c.close()

def render_list(title,headers,rows,subtitle='',actions=None):
    return render_template('list.html',title=title,headers=headers,rows=rows,subtitle=subtitle,actions=actions or [])

def _int(value,label='Value'):
    try:return int(str(value).strip())
    except (TypeError,ValueError):raise ValueError(f'{label} must be numeric.') from None

def _wake_admin_actions():
    # Customer portal traffic, anonymous requests and failed logins stay idle.
    if WEB_ADMIN_ACTIVE and session.get('admin_ok'):
        notify_web_actions(DATABASE.config.local_file)


def _queue_local_action(kind,user_id=None,payload=None):
    c=db()
    try:
        c.execute("INSERT INTO web_local_actions(kind,user_id,status,created_at,details) VALUES(?,?,'pending',?,?)",
                  (str(kind),int(user_id) if user_id is not None else None,nowiso(),json.dumps(payload or {},ensure_ascii=False,separators=(',',':'))))
        action_id=c.execute('SELECT last_insert_rowid()').fetchone()[0]
        c.commit()
        _wake_admin_actions()
        return int(action_id)
    finally:c.close()

def _action_detail_text(raw):
    text=str(raw or '')
    try:
        data=json.loads(text) if text else {}
        if isinstance(data,dict):
            if data.get('result'): return str(data['result'])
            bits=[]
            for key in ('mode','chat_id','plan_scope','message'):
                if key in data and data[key] not in (None,''):bits.append(f'{key}={data[key]}')
            return ' · '.join(bits) or text
    except Exception:pass
    return text

def _validity_user_snapshot(uid):
    uid=int(uid);c=db()
    try:
        u=c.execute('SELECT user_id,first_name,last_name,username,language,last_seen FROM users WHERE user_id=?',(uid,)).fetchone()
        if not u:return None
        latest=c.execute("SELECT id,CAST(plan_amount AS INTEGER),start_at,end_at,status,source,payment_id FROM subscriptions WHERE user_id=? ORDER BY end_at DESC,id DESC LIMIT 1",(uid,)).fetchone() if table_exists(c,'subscriptions') else None
        active=c.execute("SELECT id,CAST(plan_amount AS INTEGER),start_at,end_at,status,source,payment_id FROM subscriptions WHERE user_id=? AND status='active' AND end_at>? ORDER BY end_at DESC,id DESC LIMIT 1",(uid,nowiso())).fetchone() if table_exists(c,'subscriptions') else None
        adjustments=c.execute("SELECT action_type,delta_days,previous_expiry,new_expiry,reason,created_at FROM validity_adjustments WHERE user_id=? ORDER BY id DESC LIMIT 20",(uid,)).fetchall() if table_exists(c,'validity_adjustments') else []
        renewals=c.execute("SELECT renewal_number,plan_amount,amount,source,approved_at,resulting_expiry FROM renewal_history WHERE user_id=? ORDER BY id DESC LIMIT 15",(uid,)).fetchall() if table_exists(c,'renewal_history') else []
        memberships=c.execute("SELECT gm.chat_id,a.title,a.plan_scope,gm.status,gm.last_sync_at FROM group_members gm LEFT JOIN access_chats a ON a.chat_id=gm.chat_id WHERE gm.user_id=? ORDER BY COALESCE(a.plan_scope,999),gm.chat_id",(uid,)).fetchall() if table_exists(c,'group_members') else []
        return {'user':u,'latest':latest,'active':active,'adjustments':adjustments,'renewals':renewals,'memberships':memberships}
    finally:c.close()

def _record_validity_adjustment_local(c,uid,plan,action_type,delta_days,previous,new_end,reason,source,status):
    if table_exists(c,'validity_adjustments'):
        c.execute("INSERT INTO validity_adjustments(user_id,plan_amount,action_type,delta_days,previous_expiry,new_expiry,reason,source,resulting_status,admin_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                  (int(uid),int(plan),str(action_type),int(delta_days) if delta_days is not None else None,previous,new_end,str(reason or ''),str(source),str(status),ADMIN_ID or None,nowiso()))

def _web_set_exact_validity(uid,plan,date_text,reason='Web admin exact validity'):
    uid=int(uid);plan,_=subscription_service.validate(plan,1)
    try:chosen=datetime.strptime(str(date_text).strip(),'%Y-%m-%d')
    except ValueError:raise ValueError('Expiry date must be YYYY-MM-DD.') from None
    end=chosen.replace(hour=23,minute=59,second=59,tzinfo=timezone(timedelta(hours=5,minutes=30))).astimezone(timezone.utc)
    DATABASE.sync_for_write();c=db();now=datetime.now(timezone.utc)
    try:
        ensure_user(c,uid)
        prev=c.execute("SELECT start_at,end_at FROM subscriptions WHERE user_id=? AND CAST(plan_amount AS INTEGER)=? ORDER BY end_at DESC,id DESC LIMIT 1",(uid,plan)).fetchone()
        previous=prev[1] if prev else None
        if previous and str(previous)==end.isoformat():return end
        status='active' if end>now else 'expired'
        c.execute('BEGIN IMMEDIATE')
        c.execute("UPDATE subscriptions SET status='adjusted' WHERE user_id=? AND status='active' AND CAST(plan_amount AS INTEGER)=?",(uid,plan))
        c.execute("INSERT INTO subscriptions(user_id,payment_id,start_at,end_at,status,source,created_by,plan_amount) VALUES(?,?,?,?,?,?,?,?)",
                  (uid,None,(prev[0] if prev else now.isoformat()),end.isoformat(),status,'web_set_validity',ADMIN_ID,float(plan)))
        _record_validity_adjustment_local(c,uid,plan,'set_exact_expiry',None,previous,end.isoformat(),reason,'web_set_validity',status)
        if 'selected_plan' in cols(c,'users'):c.execute('UPDATE users SET selected_plan=? WHERE user_id=?',(plan,uid))
        if status=='active' and table_exists(c,'removal_requests'):
            c.execute("UPDATE removal_requests SET status='cancelled',acted_at=?,acted_by=?,details=? WHERE user_id=? AND status<>'removed'",(nowiso(),ADMIN_ID,'web validity active',uid))
        c.commit();return end
    except Exception:
        c.rollback();raise
    finally:c.close()

def _web_adjust_validity(uid,delta_days,plan=None,reason='Web admin adjustment'):
    uid=int(uid);delta=int(delta_days)
    if delta==0:raise ValueError('Validity adjustment cannot be 0 days.')
    DATABASE.sync_for_write();snap=_validity_user_snapshot(uid)
    if not snap:raise ValueError('User ID not found in Railway database.')
    row=snap['active'] or snap['latest'];selected=int(plan) if plan else (int(row[1]) if row else 0)
    if selected not in (150,300):raise ValueError('Choose plan 150 or 300.')
    previous=row[3] if row and int(row[1] or 0)==selected else None
    if delta>0:
        end=subscription_service.grant(DATABASE,uid,selected,delta,source='web_validity_adjust',admin_id=ADMIN_ID,extend=True,replace_other=False)
        c=db()
        try:
            _record_validity_adjustment_local(c,uid,selected,'manual_extension',delta,previous,end.isoformat(),reason,'web_validity_adjust','active');c.commit()
        finally:c.close()
        return end
    if not previous:raise ValueError('Cannot reduce validity because this plan has no previous expiry.')
    prev_dt=datetime.fromisoformat(str(previous));prev_dt=prev_dt if prev_dt.tzinfo else prev_dt.replace(tzinfo=timezone.utc)
    new_end=prev_dt.astimezone(timezone.utc)+timedelta(days=delta);now=datetime.now(timezone.utc);status='active' if new_end>now else 'expired'
    c=db()
    try:
        c.execute('BEGIN IMMEDIATE')
        c.execute("UPDATE subscriptions SET status='adjusted' WHERE user_id=? AND status='active' AND CAST(plan_amount AS INTEGER)=?",(uid,selected))
        c.execute("INSERT INTO subscriptions(user_id,payment_id,start_at,end_at,status,source,created_by,plan_amount) VALUES(?,?,?,?,?,?,?,?)",
                  (uid,None,(row[2] if row else now.isoformat()),new_end.isoformat(),status,'web_validity_adjust',ADMIN_ID,float(selected)))
        _record_validity_adjustment_local(c,uid,selected,'manual_reduction',delta,previous,new_end.isoformat(),reason,'web_validity_adjust',status)
        c.commit();return new_end
    except Exception:
        c.rollback();raise
    finally:c.close()

@app.route('/healthz')
def healthz():
    try:
        c=db();c.execute('SELECT 1');c.close();return {'ok':True,'database':'railway-local; turso-validity'},200
    except Exception:return {'ok':False},503
@app.route('/login',methods=['GET','POST'])
def login():
    if session.get('admin_ok'): return redirect(url_for('dashboard'))
    if request.method=='POST':
        csrf();ip=request.remote_addr or 'x';now=time.time(); xs=[t for t in _failed.get(ip,[]) if now-t<600];_failed[ip]=xs
        if len(xs)>=8: flash('Too many failed attempts','error');return render_template('login.html'),429
        if hmac.compare_digest(request.form.get('username','').encode('utf-8'),WEB_USERNAME.encode('utf-8')) and hmac.compare_digest(request.form.get('password','').encode('utf-8'),WEB_PASSWORD.encode('utf-8')):
            session.clear();session['admin_ok']=True;session['csrf']=secrets.token_urlsafe(32);session.permanent=True;_failed.pop(ip,None)
            _wake_admin_actions()
            return redirect(url_for('dashboard'))
        _failed.setdefault(ip,[]).append(now);flash('Invalid username or password','error')
    return render_template('login.html')
@app.post('/logout')
@auth
def logout(): csrf();session.clear();return redirect(url_for('login'))

@app.route('/')
@auth
def dashboard():
    c=db();n=nowiso();in7=(datetime.now(timezone.utc)+timedelta(days=7)).isoformat()
    try:
        revenue=c.execute("SELECT COALESCE(SUM(amount),0) FROM payments WHERE status='approved'").fetchone()[0] if table_exists(c,'payments') else 0
        revenue+=c.execute("SELECT COALESCE(SUM(amount),0) FROM lifetime_payments WHERE status='approved'").fetchone()[0] if table_exists(c,'lifetime_payments') else 0
        stats={'users':safe_count(c,'users'),'active':safe_count(c,'subscriptions',"status='active' AND end_at>?",(n,)),'expiring':safe_count(c,'subscriptions',"status='active' AND end_at>? AND end_at<=?",(n,in7)),'expired':safe_count(c,'subscriptions','end_at<=?',(n,)),'pending_payments':safe_count(c,'payments',"status='pending'")+safe_count(c,'lifetime_payments',"status='pending'"),'open_support':safe_count(c,'support_tickets',"status='open'"),'revenue':revenue,'redeem_unused':safe_count(c,'redeem_codes',"status='unused'")}
        recent=c.execute('SELECT u.user_id,u.first_name,u.username,s.plan_amount,s.end_at,s.status FROM subscriptions s LEFT JOIN users u ON u.user_id=s.user_id ORDER BY s.id DESC LIMIT 10').fetchall() if table_exists(c,'subscriptions') else []
    finally:c.close()
    return render_template('dashboard.html',stats=stats,recent=recent)

@app.route('/users')
@auth
def users():
    q=request.args.get('q','').strip();c=db()
    try:
        if q and q.lstrip('-').isdigit(): rows=c.execute('SELECT user_id,first_name,username,last_seen,language,can_receive FROM users WHERE user_id=?',(int(q),)).fetchall()
        elif q: like=f'%{q}%';rows=c.execute('SELECT user_id,first_name,username,last_seen,language,can_receive FROM users WHERE first_name LIKE ? OR last_name LIKE ? OR username LIKE ? ORDER BY last_seen DESC LIMIT 100',(like,like,like)).fetchall()
        else: rows=c.execute('SELECT user_id,first_name,username,last_seen,language,can_receive FROM users ORDER BY last_seen DESC LIMIT 100').fetchall()
    finally:c.close()
    return render_list('Users',['User ID','Name','Username','Last Seen','Lang','Reachable'],rows,'Search by ID, name or username',[('Search',url_for('users'))])

@app.route('/member-overview')
@auth
def member_overview():
    """Read-only, indexed, one-row-per-user local admin view."""
    c=db()
    try:
        if not table_exists(c,'user_member_index'):
            return render_template('member_overview.html',rows=[],q='',group='all',
                        total=0,pending=0,notice='Index is warming up. Check bot startup logs.'),503
        q=str(request.args.get('q','')).strip()[:90]
        group=str(request.args.get('filter','all')).lower()
        where=[];args=[]
        if q:
            if q.isdigit():
                where.append('user_id=?');args.append(int(q))
            else:
                where.append('(username LIKE ? OR first_name LIKE ? OR last_name LIKE ?)')
                like='%'+q+'%';args.extend((like,like,like))
        if group=='paid':
            where.append("(regular_paid_status='active' OR bbc_lifetime_paid=1 OR album_lifetime_paid=1)")
        elif group=='backup_missing':
            where.append("backup_channel IN ('absent','unknown','unchecked','observed_left')")
        elif group=='lifetime':
            where.append('(bbc_lifetime_paid=1 OR album_lifetime_paid=1 OR bbc_permanent=1 OR album_permanent=1)')
        elif group!='all':
            group='all'
        clause=(' WHERE '+' AND '.join(where)) if where else ''
        columns=('user_id','username','marathi_150_demo','bbc_demo','album_275_demo',
                 'regular_paid_plan','regular_paid_status','bbc_lifetime_paid','album_lifetime_paid',
                 'marathi_150_group','marathi_300_group','bbc_group','album_275_group',
                 'bbc_permanent','album_permanent','backup_channel','indian_masala','refreshed_at')
        rows=c.execute(f"SELECT {','.join(columns)} FROM user_member_index{clause} "
                       'ORDER BY user_id ASC LIMIT 200',tuple(args)).fetchall()
        total=int(c.execute('SELECT COUNT(*) FROM user_member_index').fetchone()[0])
        pending=int(c.execute('SELECT COUNT(*) FROM user_member_dirty').fetchone()[0]) if table_exists(c,'user_member_dirty') else 0
    finally:
        c.close()
    return render_template('member_overview.html',rows=[dict(zip(columns,r)) for r in rows],
                           total=total,pending=pending,q=q,group=group,notice='')


@app.route('/member-overview.csv')
@auth
def member_overview_csv():
    """Admin-only CSV export; never grants access or edits actual subscriptions."""
    from user_member_index import MemberIndex
    from werkzeug.exceptions import ServiceUnavailable
    if os.getenv('UNIFIED_MEMBER_INDEX_ENABLED','1').strip().lower() in {'0','false','no','off'}:
        raise ServiceUnavailable('One-row report disabled')
    idx=MemberIndex(db,
        backup_id=int(os.getenv('BACKUP_CHANNEL_ID','0') or 0),
        indian_id=int(os.getenv('INDIAN_MASALA_CHAT_ID','0') or 0),
        bbc_id=int(os.getenv('LIFETIME_BBC_CHAT_ID','0') or 0),
        album_id=int(os.getenv('LIFETIME_ALBUM_CHAT_ID','0') or 0),
        day_group_id=int(os.getenv('GROUP_CHAT_ID','0') or 0),
        paid_group_id=int(os.getenv('PREMIUM_MAIN_CHAT_ID','0') or 0))
    idx.initialize()
    csv_content=idx.csv_bytes(refresh=True)
    response=make_response(csv_content)
    response.headers['Content-Type']='text/csv; charset=utf-8'
    response.headers['Content-Disposition']='attachment; filename=all_users_one_row.csv'
    response.headers['Cache-Control']='no-store, private'
    return response


@app.route('/users/<int:user_id>')
@auth
def user_detail(user_id):
    c=db()
    try:
        u=c.execute('SELECT * FROM users WHERE user_id=?',(user_id,)).fetchone();
        if not u: abort(404)
        ucols=cols(c,'users'); user=dict(zip(ucols,u))
        subs=c.execute('SELECT id,start_at,end_at,status,source,plan_amount,payment_id FROM subscriptions WHERE user_id=? ORDER BY id DESC LIMIT 30',(user_id,)).fetchall() if table_exists(c,'subscriptions') else []
        pays=c.execute('SELECT id,amount,plan_amount,reference,status,created_at,reviewed_at,note FROM payments WHERE user_id=? ORDER BY id DESC LIMIT 30',(user_id,)).fetchall() if table_exists(c,'payments') else []
        meta=c.execute('SELECT note,vip,acquisition_source,referrer_id,updated_at FROM customer_meta WHERE user_id=?',(user_id,)).fetchone() if table_exists(c,'customer_meta') else None
        blocked=c.execute('SELECT reason,blocked_at FROM blocked_users WHERE user_id=?',(user_id,)).fetchone() if table_exists(c,'blocked_users') else None
    finally:c.close()
    return render_template('user_detail.html',user=user,subs=subs,pays=pays,meta=meta,blocked=blocked)

def ensure_user(c,uid):
    if not c.execute('SELECT 1 FROM users WHERE user_id=?',(uid,)).fetchone(): abort(404)
@app.post('/users/<int:uid>/grant')
@auth
def grant(uid):
    csrf()
    days=int(request.form.get('days','30'));plan=int(request.form.get('plan','300'))
    c=db()
    try:ensure_user(c,uid)
    finally:c.close()
    end=subscription_service.grant(DATABASE,uid,plan,days,source='web_admin_grant',admin_id=ADMIN_ID,extend=False,replace_other=True)
    log('web_grant',uid,f'plan={plan};days={days}')
    flash(('Saved locally; Turso sync queued through ' if DATABASE.config.local_first
           else 'Turso confirmed validity through ')+dtfmt(end.isoformat()),'ok')
    return redirect(url_for('user_detail',user_id=uid))
@app.post('/users/<int:uid>/renew')
@auth
def renew(uid):
    csrf();days=int(request.form.get('days','30'));DATABASE.sync_for_write();c=db()
    try:
        ensure_user(c,uid)
        row=c.execute('SELECT plan_amount FROM subscriptions WHERE user_id=? ORDER BY id DESC LIMIT 1',(uid,)).fetchone()
        if not row:raise ValueError('No plan history; use Grant instead.')
        plan=int(row[0])
    finally:c.close()
    end=subscription_service.grant(DATABASE,uid,plan,days,source='web_admin_renew',admin_id=ADMIN_ID)
    log('web_renew',uid,f'days={days}')
    flash(('Saved locally; Turso sync queued through ' if DATABASE.config.local_first
           else 'Turso confirmed renewal through ')+dtfmt(end.isoformat()),'ok')
    return redirect(url_for('user_detail',user_id=uid))
@app.post('/users/<int:uid>/revoke')
@auth
def revoke(uid):
    csrf();DATABASE.sync_for_write();c=db()
    try:
        ensure_user(c,uid)
        c.execute("UPDATE subscriptions SET status='revoked' WHERE user_id=? AND status='active'",(uid,))
        c.commit()
    finally:c.close()
    log('web_revoke',uid)
    flash(('Saved locally; Turso sync queued' if DATABASE.config.local_first else 'Turso confirmed validity revocation')+'. Telegram member removal is a separate bot-admin action.','ok')
    return redirect(url_for('user_detail',user_id=uid))
@app.post('/users/<int:uid>/profile')
@auth
def profile(uid):
    csrf();note=request.form.get('note','')[:1000];vip=1 if request.form.get('vip')=='1' else 0;c=db()
    try:
        ensure_user(c,uid)
        if table_exists(c,'customer_meta'): c.execute("INSERT INTO customer_meta(user_id,note,vip,updated_at) VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET note=excluded.note,vip=excluded.vip,updated_at=excluded.updated_at",(uid,note,vip,nowiso()));c.commit()
    finally:c.close()
    log('web_customer_profile',uid,f'vip={vip}');flash('Customer profile updated','ok');return redirect(url_for('user_detail',user_id=uid))
@app.post('/users/<int:uid>/block')
@auth
def block(uid):
    csrf();reason=request.form.get('reason','Web admin')[:300];c=db()
    try:c.execute('INSERT INTO blocked_users(user_id,reason,blocked_at) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET reason=excluded.reason,blocked_at=excluded.blocked_at',(uid,reason,nowiso()));c.commit()
    finally:c.close()
    log('web_block',uid,reason);return redirect(url_for('user_detail',user_id=uid))
@app.post('/users/<int:uid>/unblock')
@auth
def unblock(uid):
    csrf();c=db();c.execute('DELETE FROM blocked_users WHERE user_id=?',(uid,));c.commit();c.close();log('web_unblock',uid);return redirect(url_for('user_detail',user_id=uid))

@app.route('/subscriptions/<segment>')
@auth
def subscriptions(segment):
    c=db();n=nowiso();in7=(datetime.now(timezone.utc)+timedelta(days=7)).isoformat();where='1=1';args=()
    if segment=='active':where="s.status='active' AND s.end_at>?";args=(n,)
    elif segment=='150':where="s.status='active' AND s.end_at>? AND CAST(s.plan_amount AS INTEGER)=150";args=(n,)
    elif segment=='300':where="s.status='active' AND s.end_at>? AND CAST(s.plan_amount AS INTEGER)=300";args=(n,)
    elif segment=='expiring':where="s.status='active' AND s.end_at>? AND s.end_at<=?";args=(n,in7)
    elif segment=='expired':where='s.end_at<=?';args=(n,)
    try:rows=c.execute(f'SELECT s.user_id,u.first_name,u.username,s.plan_amount,s.start_at,s.end_at,s.status,s.source FROM subscriptions s LEFT JOIN users u ON u.user_id=s.user_id WHERE {where} ORDER BY s.end_at DESC LIMIT 300',args).fetchall()
    finally:c.close()
    return render_list('Subscriptions · '+segment.title(),['User ID','Name','Username','Plan','Start','End','Status','Source'],rows)

@app.route('/payments')
@auth
def payments():
    status=request.args.get('status','pending');c=db()
    try:
        rows=c.execute('SELECT p.id,p.user_id,u.username,p.amount,p.plan_amount,p.reference,p.status,p.created_at,p.validity_state FROM payments p LEFT JOIN users u ON u.user_id=p.user_id WHERE (?="all" OR p.status=? OR (?="pending" AND p.validity_state="pending")) ORDER BY p.id DESC LIMIT 250',(status,status,status)).fetchall()
        lifetime_rows=c.execute('''SELECT p.id,p.user_id,COALESCE(u.username,''),p.plan_code,p.amount,p.reference,p.status,p.created_at,p.note
                                   FROM lifetime_payments p LEFT JOIN users u ON u.user_id=p.user_id
                                   WHERE (?='all' OR p.status=?) ORDER BY p.id DESC LIMIT 150''',(status,status)).fetchall() if table_exists(c,'lifetime_payments') else []
        pending_actions=c.execute("SELECT details FROM web_local_actions WHERE kind='admin_manual_lifetime_payment_review' AND status IN ('pending','processing')").fetchall() if table_exists(c,'web_local_actions') else []
        processing_ids=set()
        for (raw,) in pending_actions:
            try: processing_ids.add(int(json.loads(raw or '{}').get('payment_id')))
            except (ValueError,TypeError,AttributeError):pass
    finally:c.close()
    return render_template('payments.html',rows=rows,status=status,lifetime_rows=lifetime_rows,
                           processing_ids=processing_ids,manual_lifetime_plans=MANUAL_LIFETIME_PLANS)

@app.post('/payments/manual-lifetime')
@auth
def manual_lifetime_payment_create():
    # Admin-entered payment is PENDING until independently approved.
    csrf()
    uid=_int(request.form.get('user_id'),'User ID')
    if uid<=0:raise ValueError('User ID must be positive')
    plan=str(request.form.get('plan_code') or '').strip()
    if plan not in MANUAL_LIFETIME_PLANS:raise ValueError('Unknown paid Lifetime access plan')
    raw=str(request.form.get('amount') or '').strip()
    try: amount=Decimal(raw)
    except (InvalidOperation,ValueError):raise ValueError('Enter received amount in rupees') from None
    if not amount.is_finite() or amount<=0 or amount>100000 or amount.as_tuple().exponent < -2:
        raise ValueError('Amount must be 0.01 to 100000.00 with at most two decimals')
    reference=str(request.form.get('reference') or '').strip()
    if not (6<=len(reference)<=100) or not all(c.isalnum() or c in '-_./' for c in reference):
        raise ValueError('Enter a unique 6–100 character transaction/reference ID (letters, numbers, -_./)')
    note=str(request.form.get('note') or '').strip().replace('\n',' ')[:180]
    c=db()
    try:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute('SELECT 1 FROM users WHERE user_id=?',(uid,)).fetchone():
            raise ValueError('User must start the Bot before adding a payment')
        if not table_exists(c,'lifetime_payments'):
            raise ValueError('Lifetime payments are not initialized; start the Bot first')
        if c.execute('SELECT 1 FROM lifetime_payments WHERE reference=?',(reference,)).fetchone():
            raise ValueError('This transaction reference already exists; duplicate entry blocked')
        if table_exists(c,'payments') and c.execute('SELECT 1 FROM payments WHERE reference=?',(reference,)).fetchone():
            raise ValueError('This reference already belongs to another regular payment')
        c.execute('''INSERT INTO lifetime_payments(reference,user_id,plan_code,amount,screenshot_file_id,status,created_at,note,cloud_dirty)
                     VALUES(?,?,?,?,?,'pending',?,?,1)''',
                  (reference,uid,plan,float(amount),'',nowiso(),'manual_web_payment | '+note))
        pid=int(c.execute('SELECT last_insert_rowid()').fetchone()[0])
        c.commit()
    except Exception:
        try:c.rollback()
        except Exception:pass
        raise
    finally:c.close()
    log('manual_lifetime_payment_pending',uid,f'payment={pid};plan={plan};amount={amount};ref={reference}')
    flash(f'Manual payment #{pid} saved as PENDING. Verify receipt before Approve & Activate. No revenue or access yet.','ok')
    return redirect(url_for('payments',status='pending'))

@app.post('/payments/manual-lifetime/<int:pid>/<decision>')
@auth
def manual_lifetime_payment_review(pid,decision):
    csrf()
    if decision not in {'approve','reject'}:abort(400)
    c=db()
    try:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT user_id,plan_code,status,note FROM lifetime_payments WHERE id=?',(pid,)).fetchone()
        if not row:raise ValueError('Manual lifetime payment not found')
        if not str(row[3] or '').startswith('manual_web_payment |'):
            raise ValueError('This payment must be reviewed through its original Telegram payment verification flow')
        if row[1] not in MANUAL_LIFETIME_PLANS:raise ValueError('Invalid manual lifetime plan')
        if row[2]!='pending':raise ValueError('Only pending payments can be reviewed')
        if decision=='approve' and not c.execute('SELECT 1 FROM users WHERE user_id=?',(int(row[0]),)).fetchone():
            raise ValueError('User not found')
        actions=c.execute("SELECT id,details FROM web_local_actions WHERE kind='admin_manual_lifetime_payment_review' AND status IN ('pending','processing')").fetchall()
        for action_id,raw in actions:
            try:existing_pid=int(json.loads(raw or '{}').get('payment_id'))
            except (ValueError,TypeError,AttributeError):continue
            if existing_pid==pid:
                raise ValueError(f'Payment review already pending/processing as action #{action_id}')
        details=json.dumps({'payment_id':pid,'decision':decision,'admin_id':ADMIN_ID},separators=(',',':'))
        c.execute("INSERT INTO web_local_actions(kind,user_id,status,created_at,details) VALUES('admin_manual_lifetime_payment_review',?,'pending',?,?)",
                  (int(row[0]),nowiso(),details))
        aid=int(c.execute('SELECT last_insert_rowid()').fetchone()[0]);c.commit()
    except Exception:
        try:c.rollback()
        except Exception:pass
        raise
    finally:c.close()
    _wake_admin_actions()
    log('manual_lifetime_payment_review_queued',int(row[0]),f'payment={pid};decision={decision};action={aid}')
    flash(f'Payment #{pid} {decision} queued as action #{aid}. Refresh for result.','ok')
    return redirect(url_for('payments',status='pending'))
@app.post('/payments/<int:pid>/<decision>')
@auth
def payment_action(pid,decision):
    csrf()
    if decision=='approve':
        end=subscription_service.approve_web_payment(DATABASE,pid,ADMIN_ID)
        flash(('Payment approved locally; Turso sync queued through ' if DATABASE.config.local_first else 'Payment approved and Turso validity confirmed through ')+dtfmt(end.isoformat()),'ok')
    elif decision=='reject':
        c=db()
        try:
            changed=c.execute("UPDATE payments SET status='rejected',reviewed_at=?,reviewed_by=? WHERE id=? AND status='pending'",(nowiso(),ADMIN_ID,pid))
            if changed.rowcount!=1:raise ValueError('Only a pending payment can be rejected here. An approved payment needs explicit reconciliation.')
            c.commit()
        finally:c.close()
        flash('Payment rejected','ok')
    else:abort(400)
    log('web_payment_'+decision,None,f'payment={pid}')
    return redirect(url_for('payments',status='pending'))

@app.route('/demos')
@auth
def demos():
    c=db();rows=c.execute('SELECT d.id,d.user_id,u.username,d.duration_minutes,d.joined_at,d.remove_at,d.removed FROM demos d LEFT JOIN users u ON u.user_id=d.user_id ORDER BY d.id DESC LIMIT 250').fetchall();c.close();return render_list('Demo Center',['ID','User ID','Username','Minutes','Joined','Remove At','Removed'],rows)
@app.post('/demos/reset')
@auth
def demos_reset():
    csrf();uid=request.form.get('user_id','').strip()
    if not uid or not uid.isdigit():raise ValueError('Enter one numeric user ID. Bulk reset remains in the Telegram admin panel.')
    c=db()
    try:
        ensure_user(c,int(uid))
        c.execute("INSERT INTO web_local_actions(kind,user_id,status,created_at) VALUES('demo_reset',?,'pending',?)",(int(uid),nowiso()))
        c.commit()
    finally:c.close()
    _wake_admin_actions()
    log('web_demo_reset_queued',int(uid));flash('Demo reset queued locally; the bot will also cancel its timer.','ok')
    return redirect(url_for('demos'))

@app.route('/redeem',methods=['GET','POST'])
@auth
def redeem():
    if request.method=='POST':
        csrf();amount,days=subscription_service.validate(request.form.get('amount','300'),request.form.get('days','30'));code='PRM-'+secrets.token_hex(4).upper();c=db();c.execute('INSERT INTO redeem_codes(code,amount,premium_days,status,created_at,created_by) VALUES(?,?,?,?,?,?)',(code,amount,days,'unused',nowiso(),ADMIN_ID));c.commit();c.close();log('web_redeem_create',None,code);flash('Created code: '+code,'ok')
    c=db();rows=c.execute('SELECT code,amount,premium_days,status,issued_to,used_by,created_at,used_at FROM redeem_codes ORDER BY created_at DESC LIMIT 250').fetchall();c.close();return render_template('redeem.html',rows=rows)
@app.post('/redeem/<code>/cancel')
@auth
def redeem_cancel(code): csrf();c=db();c.execute("UPDATE redeem_codes SET status='cancelled',cancelled_at=? WHERE code=? AND status='unused'",(nowiso(),code));c.commit();c.close();log('web_redeem_cancel',None,code);return redirect(url_for('redeem'))

@app.route('/support')
@auth
def support():
    c=db();rows=c.execute('SELECT t.id,t.user_id,u.username,t.category,t.message,t.status,t.created_at FROM support_tickets t LEFT JOIN users u ON u.user_id=t.user_id ORDER BY t.id DESC LIMIT 250').fetchall();c.close();return render_list('Support Inbox',['ID','User ID','Username','Category','Message','Status','Created'],rows)
@app.post('/support/<int:tid>/close')
@auth
def support_close(tid): csrf();c=db();c.execute("UPDATE support_tickets SET status='closed',closed_at=? WHERE id=?",(nowiso(),tid));c.commit();c.close();log('web_support_close',None,str(tid));return redirect(url_for('support'))

@app.route('/broadcasts',methods=['GET','POST'])
@auth
def broadcasts():
    if request.method=='POST':
        csrf();target=request.form.get('target','all');text=request.form.get('message','').strip();run_at=request.form.get('run_at','').strip() or nowiso()
        if not text: abort(400,'Message required')
        if target not in ('all','paid','150','300','expired'):raise ValueError('Unknown broadcast segment.')
        try:
            parsed=datetime.fromisoformat(run_at)
            if parsed.tzinfo is None:raise ValueError('Include a timezone, for example +05:30 for India.')
            run_at=parsed.astimezone(timezone.utc).isoformat()
        except ValueError:raise ValueError('Run time must include a timezone, e.g. 2026-09-20T18:00:00+05:30; leave blank for now.') from None
        c=db()
        if not table_exists(c,'scheduled_broadcasts'): abort(503,'scheduled_broadcasts table is not available yet; start the bot once')
        c.execute("INSERT INTO scheduled_broadcasts(target,message_text,run_at,status,created_at) VALUES(?,?,?,?,?)",(target,text,run_at,'pending',nowiso()));c.commit();c.close()
        _wake_admin_actions()
        log('web_schedule_broadcast',None,target);flash('Broadcast queued for bot delivery','ok')
    c=db();rows=c.execute('SELECT id,target,message_text,run_at,status,sent_count,failed_count,created_at FROM scheduled_broadcasts ORDER BY id DESC LIMIT 100').fetchall() if table_exists(c,'scheduled_broadcasts') else [];c.close();return render_template('broadcasts.html',rows=rows)

@app.route('/validity-control')
@auth
def validity_control():
    raw=(request.args.get('user_id','') or '').strip();snap=None
    if raw:
        uid=_int(raw,'User ID')
        try:DATABASE.sync()
        except sqlite3.Error:flash('Could not refresh Turso validity; showing the last confirmed local validity snapshot.','error')
        snap=_validity_user_snapshot(uid)
        if not snap:flash('User ID not found in Railway database.','error')
    c=db();n=nowiso();soon=(datetime.now(timezone.utc)+timedelta(days=7)).isoformat()
    try:
        summary={'active':safe_count(c,'subscriptions',"status='active' AND end_at>?",(n,)),'expiring':safe_count(c,'subscriptions',"status='active' AND end_at>? AND end_at<=?",(n,soon)),'expired':safe_count(c,'subscriptions','end_at<=?',(n,))}
    finally:c.close()
    return render_template('validity_control.html',snapshot=snap,user_id=raw,summary=summary)

@app.post('/validity-control/<int:uid>/adjust')
@auth
def validity_adjust(uid):
    csrf();delta=_int(request.form.get('days'),'Days');plan=request.form.get('plan','').strip();reason=request.form.get('reason','Web admin adjustment')[:300]
    end=_web_adjust_validity(uid,delta,int(plan) if plan else None,reason)
    action=_queue_local_action('validity_refresh',uid,{'result':'Validity changed; bot will refresh/notify access.','expiry':end.isoformat()})
    log('web_validity_adjust',uid,f'delta={delta}; plan={plan or "auto"}; action={action}')
    flash(('Saved locally; Turso sync queued through ' if DATABASE.config.local_first
           else 'Turso confirmed validity through ')+dtfmt(end.isoformat()),'ok')
    return redirect(url_for('validity_control',user_id=uid))

@app.post('/validity-control/<int:uid>/set-exact')
@auth
def validity_set_exact(uid):
    csrf();plan=_int(request.form.get('plan'),'Plan');date_text=request.form.get('expiry','').strip();reason=request.form.get('reason','Web exact validity')[:300]
    end=_web_set_exact_validity(uid,plan,date_text,reason)
    action=_queue_local_action('validity_refresh',uid,{'result':'Exact validity changed; bot will refresh/notify access.','expiry':end.isoformat()})
    log('web_validity_exact',uid,f'plan={plan}; expiry={end.isoformat()}; action={action}')
    flash(('Exact validity saved locally; Turso sync queued through ' if DATABASE.config.local_first else 'Exact validity confirmed in Turso through ')+dtfmt(end.isoformat()),'ok')
    return redirect(url_for('validity_control',user_id=uid))

@app.post('/validity-control/<int:uid>/revoke')
@auth
def validity_revoke(uid):
    csrf();DATABASE.sync_for_write();c=db()
    try:
        ensure_user(c,uid);c.execute('BEGIN IMMEDIATE')
        changed=c.execute("UPDATE subscriptions SET status='revoked' WHERE user_id=? AND status='active'",(uid,))
        if changed.rowcount<1:raise ValueError('No active validity to revoke.')
        c.commit()
    except Exception:
        c.rollback();raise
    finally:c.close()
    action=_queue_local_action('validity_refresh',uid,{'result':'Validity revoked; bot will refresh access state.'})
    log('web_validity_revoke',uid,f'action={action}');flash(('Validity revoked locally; Turso sync queued.' if DATABASE.config.local_first else 'Turso confirmed validity revocation.'),'ok')
    return redirect(url_for('validity_control',user_id=uid))

@app.route('/access-groups')
@auth
def access_groups():
    c=db()
    try:
        rows=c.execute("SELECT a.chat_id,a.plan_scope,a.title,a.username,a.chat_type,a.is_active,a.last_verified_at,a.notes,COALESCE(SUM(CASE WHEN gm.status='active' THEN 1 ELSE 0 END),0) FROM access_chats a LEFT JOIN group_members gm ON gm.chat_id=a.chat_id GROUP BY a.chat_id,a.plan_scope,a.title,a.username,a.chat_type,a.is_active,a.last_verified_at,a.notes ORDER BY a.plan_scope,a.title,a.chat_id").fetchall() if table_exists(c,'access_chats') else []
        acts=c.execute("SELECT id,kind,user_id,status,created_at,completed_at,details FROM web_local_actions WHERE kind IN ('access_register','access_fix_user') ORDER BY id DESC LIMIT 30").fetchall() if table_exists(c,'web_local_actions') else []
    finally:c.close()
    acts=[tuple(list(r[:6])+[_action_detail_text(r[6])]) for r in acts]
    return render_template('access_groups.html',rows=rows,actions=acts,scope_labels=group_rules.LABELS)

@app.post('/access-groups/register')
@auth
def access_group_register():
    csrf();chat_id=_int(request.form.get('chat_id'),'Chat ID');scope=_int(request.form.get('plan_scope'),'Plan scope')
    if scope not in group_rules.ADMISSION_SCOPES:raise ValueError('Unknown group access rule.')
    action=_queue_local_action('access_register',None,{'chat_id':chat_id,'plan_scope':scope})
    log('web_access_register_queued',None,f'chat={chat_id}; scope={scope}; action={action}');flash(f'Group verification/registration queued as action #{action}. Bot processes it within a few seconds.','ok')
    return redirect(url_for('access_groups'))

@app.post('/access-groups/<int(signed=True):chat_id>/disable')
@auth
def access_group_disable(chat_id):
    csrf();c=db()
    try:
        row=c.execute('SELECT notes FROM access_chats WHERE chat_id=?',(chat_id,)).fetchone()
        if not row:raise ValueError('Access group not found.')
        if str(row[0] or '').startswith('Core '):raise ValueError('Core access groups cannot be disabled from the website. Change Railway environment variables instead.')
        c.execute('UPDATE access_chats SET is_active=0,last_verified_at=? WHERE chat_id=?',(nowiso(),chat_id));c.commit()
    finally:c.close()
    log('web_access_group_disabled',None,f'chat={chat_id}');flash('Access group disabled locally.','ok');return redirect(url_for('access_groups'))

@app.post('/access-groups/fix-user')
@auth
def access_fix_user():
    csrf();uid=_int(request.form.get('user_id'),'User ID');action=_queue_local_action('access_fix_user',uid,{})
    log('web_access_fix_queued',uid,f'action={action}');flash(f'Live access check/fix queued as action #{action}.','ok');return redirect(url_for('access_groups'))

@app.route('/add-by-user-id',methods=['GET','POST'])
@auth
def add_by_user_id():
    if request.method=='POST':
        csrf();uid=_int(request.form.get('user_id'),'User ID');mode=request.form.get('mode','150').strip();payload={'mode':mode}
        if mode not in ('150','300','one'):raise ValueError('Choose ₹150 bundle, ₹300 full bundle, or one group.')
        if mode=='one':
            payload['chat_id']=_int(request.form.get('chat_id'),'Chat ID')
            c=db()
            try:
                if not c.execute('SELECT 1 FROM access_chats WHERE chat_id=? AND is_active=1 AND plan_scope IN (150,300)',(payload['chat_id'],)).fetchone():raise ValueError('Selected group is not active in Access & Groups.')
            finally:c.close()
        action=_queue_local_action('add_by_user_id',uid,payload);log('web_add_by_user_id_queued',uid,f'action={action}; {payload}')
        flash(f'Add by User ID queued as action #{action}. It does NOT change payment or validity.','ok');return redirect(url_for('activate_plan',user_id=uid))
    c=db()
    try:
        chats=c.execute('SELECT chat_id,plan_scope,title,username FROM access_chats WHERE is_active=1 AND plan_scope IN (150,300) ORDER BY plan_scope,title,chat_id').fetchall() if table_exists(c,'access_chats') else []
        actions=c.execute("SELECT id,user_id,status,created_at,completed_at,details FROM web_local_actions WHERE kind='add_by_user_id' ORDER BY id DESC LIMIT 30").fetchall() if table_exists(c,'web_local_actions') else []
        history=c.execute('SELECT user_id,chat_title,plan_scope,method,status,detail,created_at FROM manual_add_by_id_history ORDER BY id DESC LIMIT 40').fetchall() if table_exists(c,'manual_add_by_id_history') else []
    finally:c.close()
    actions=[tuple(list(r[:5])+[_action_detail_text(r[5])]) for r in actions]
    return render_template('add_by_user_id.html',chats=chats,actions=actions,history=history,selected_user=request.args.get('user_id',''))

@app.route('/members')
@auth
def members():
    c=db();rows=c.execute('SELECT user_id,chat_id,status,joined_at,left_at,last_sync_at FROM group_members ORDER BY last_sync_at DESC LIMIT 300').fetchall() if table_exists(c,'group_members') else [];c.close();return render_list('Group Members',['User ID','Chat ID','Status','Joined','Left','Last Checked'],rows,'Bot performs Telegram-side sync/recovery')
@app.route('/join-requests')
@auth
def join_requests():
    c=db();cc=cols(c,'join_request_inbox'); rows=c.execute('SELECT * FROM join_request_inbox ORDER BY rowid DESC LIMIT 200').fetchall() if cc else [];c.close();return render_list('Join Request Inbox',cc,rows)
@app.route('/removals')
@auth
def removals():
    c=db();cc=cols(c,'removal_requests');rows=c.execute('SELECT * FROM removal_requests ORDER BY rowid DESC LIMIT 200').fetchall() if cc else [];c.close();return render_list('Removal Queue',cc,rows)
@app.route('/money')
@auth
def money():
    c=db();cc=cols(c,'money_transactions');rows=c.execute('SELECT * FROM money_transactions ORDER BY rowid DESC LIMIT 200').fetchall() if cc else [];c.close();return render_list('Money Ledger',cc,rows)
@app.route('/gmail-events')
@auth
def gmail_events():
    c=db();cc=cols(c,'gmail_verification_events');rows=c.execute('SELECT * FROM gmail_verification_events ORDER BY rowid DESC LIMIT 200').fetchall() if cc else [];c.close();return render_list('Gmail Verification Events',cc,rows)
@app.route('/content')
@auth
def content():
    c=db();cc=cols(c,'content_lifetime_stats');rows=c.execute('SELECT * FROM content_lifetime_stats ORDER BY rowid DESC LIMIT 200').fetchall() if cc else [];c.close();return render_list('Content Statistics',cc,rows)

@app.route('/settings',methods=['GET','POST'])
@auth
def settings():
    if request.method=='POST':
        csrf();key=request.form.get('key','').strip();value=request.form.get('value','').strip();
        if not key or len(key)>100:abort(400)
        c=db();c.execute('INSERT INTO bot_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(key,value));c.commit();c.close();log('web_setting',None,f'{key}={value}')
    c=db();rows=c.execute('SELECT key,value FROM bot_settings ORDER BY key').fetchall();c.close();return render_template('settings.html',rows=rows)

@app.route('/health')
@auth
def health():
    c=db(); tables=['users','payments','subscriptions','demos','redeem_codes','support_tickets','group_members','join_request_inbox','scheduled_broadcasts','money_transactions','gmail_verification_events','content_lifetime_stats'];info=[(t,safe_count(c,t)) for t in tables];c.close();return render_list('System Health',['Table / Module','Rows'],info,'Local database is available. Cloud validity freshness is shown in the header; this page is not proof of a live Turso connection.')
@app.route('/logs')
@auth
def logs():
    c=db();rows=c.execute('SELECT admin_id,action,target_user_id,details,created_at FROM admin_logs ORDER BY id DESC LIMIT 300').fetchall();c.close();return render_list('Activity Logs',['Admin','Action','Target User','Details','Created'],rows)

@app.route('/export/<name>.csv')
@auth
def export_csv(name):
    allowed={'users':'users','payments':'payments','subscriptions':'subscriptions','demos':'demos','redeem':'redeem_codes','members':'group_members','renewals':'renewal_history'}
    table=allowed.get(name)
    if not table:abort(404)
    c=db();cc=cols(c,table)
    if not cc:c.close();abort(404)
    rows=c.execute(f'SELECT * FROM {table}').fetchall();c.close();buf=io.StringIO();w=csv.writer(buf);w.writerow(cc);w.writerows([["'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v for v in row] for row in rows]);r=make_response(buf.getvalue());r.headers['Content-Type']='text/csv; charset=utf-8';r.headers['Content-Disposition']=f'attachment; filename={name}.csv';return r

@app.route('/features')
@auth
def features():
    groups={
      'Customers':['User search/profile','Grant/Renew/Revoke','Validity Control','VIP & notes','Block/Unblock','Plan 150/300 views','Expiring & expired views'],
      'Payments & Revenue':['Pending/all payments','Approve/Reject','Revenue dashboard','Money ledger','Gmail verification events'],
      'Premium Operations':['Paid ₹150/₹300','Renewals','Redeem codes','Expiry center','Removal queue'],
      'Demo & Support':['Demo center/reset','Support inbox','Recent users'],
      'Telegram Operations':['Access & Groups registry','Add by User ID','Live access check/fix','Broadcast scheduling','Group member monitor','Join request inbox','Bot-side member sync/recovery'],
      'Reports & System':['CSV exports','Activity logs','Content stats','Settings/Maintenance','Health status']}
    return render_template('features.html',groups=groups)

@app.post('/sync-validity')
@auth
def sync_validity():
    csrf();DATABASE.sync();flash('Validity refreshed from Turso. Local demo/payment history was not overwritten.','ok')
    return redirect(url_for('health'))

@app.after_request
def response_headers(response):
    response.headers['X-Content-Type-Options']='nosniff'
    # Admin pages must never be framed. /portal is a Telegram Mini App and may
    # run inside Telegram's web client, so it uses an explicit frame policy.
    if request.path.startswith('/portal'):
        response.headers.pop('X-Frame-Options',None)
        response.headers['Content-Security-Policy'] = "frame-ancestors https://web.telegram.org https://*.telegram.org;"
    else:
        response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='same-origin'
    response.headers['Cache-Control']='no-store'
    return response

@app.errorhandler(ValueError)
def bad_input(e): return render_template('error.html',message=str(e)),400

@app.errorhandler(sqlite3.Error)
def dberr(e):
    app.logger.warning('Database operation not confirmed: %s',type(e).__name__)
    if isinstance(e,(ValidityPending,ValidityUnavailable,ValidityConflict)):
        message='Validity update is not confirmed. Do not pay or add days again. Use Sync Validity to reconcile, inspect the payment/validity, then retry only if needed.'
    else:
        message='Local database operation failed. Check deployment logs; no success is being reported.'
    return render_template('error.html',message=message),503

# Separate BBC / Album Lifetime family. Web writes are queued to the bot process
# so Telegram invite/remove operations still happen in the single bot worker.
# Admin-only two-stage activation.  Manual grants DO NOT invent payment receipts.
# Website queues a small durable intent; Telegram invites are sent by bot worker.
ADMIN_ACTIVATION_PLANS = {
    'regular_150': {'title':'₹150 • Marathi Only • 30 Days', 'family':'regular', 'days':30, 'amount':150},
    'single_289': {'title':'₹289 • Mom Son Single Collection • Manual Fulfilment', 'family':'manual', 'days':None, 'amount':289},
    'regular_300': {'title':'₹300 • 12 Groups • 30+15 Days (45 Days)', 'family':'regular', 'days':45, 'amount':300},
    'combo_649': {'title':'₹649 • New 12 Groups • 180 Days', 'family':'regular', 'days':180, 'amount':649},
    'renew_499': {'title':'₹499 • Existing 12 Groups • 180 Days (Admin Only)', 'family':'regular', 'days':180, 'amount':499},
    'mom_only': {'title':'💝 Mom Only • Lifetime (Manual Admin)', 'family':'lifetime', 'days':None, 'amount':None},
    'real_mom_son_only': {'title':'💝 Real Mom Son Only • Lifetime (Manual Admin)', 'family':'lifetime', 'days':None, 'amount':None},
    'album_275': {'title':'₹275 • Album • Lifetime', 'family':'lifetime', 'days':None, 'amount':275},
    'bbc_399': {'title':'₹399 • BBC • Lifetime', 'family':'lifetime', 'days':None, 'amount':399},
    'combo_550': {'title':'₹550 • BBC + Album • Lifetime', 'family':'lifetime', 'days':None, 'amount':550},
    'combo_750': {'title':'₹750 • Mom + Real Mom Son + BBC + Album • Lifetime', 'family':'lifetime', 'days':None, 'amount':750},
}

# The public plans remain unchanged; these are ADMIN-ONLY manual payments.
MANUAL_LIFETIME_PLANS={code:cfg for code,cfg in ADMIN_ACTIVATION_PLANS.items() if cfg['family']=='lifetime'}


def _activation_user_info(uid):
    c=db()
    try:
        row=c.execute('SELECT user_id,first_name,username FROM users WHERE user_id=?',(int(uid),)).fetchone()
        if not row:
            raise ValueError('User ID not found. Customer must start the bot before activation.')
        now=nowiso()
        active=c.execute("SELECT CAST(plan_amount AS INTEGER),end_at FROM subscriptions WHERE user_id=? AND status='active' AND end_at>? ORDER BY end_at DESC,id DESC LIMIT 1",(int(uid),now)).fetchone() if table_exists(c,'subscriptions') else None
        history=c.execute("SELECT COUNT(*) FROM subscriptions WHERE user_id=? AND CAST(plan_amount AS INTEGER)=300",(int(uid),)).fetchone()[0] if table_exists(c,'subscriptions') else 0
        any_premium=c.execute('SELECT COUNT(*) FROM subscriptions WHERE user_id=?',(int(uid),)).fetchone()[0] if table_exists(c,'subscriptions') else 0
        lifetime=c.execute("SELECT product_code FROM lifetime_entitlements WHERE user_id=? AND status='active'",(int(uid),)).fetchall() if table_exists(c,'lifetime_entitlements') else []
        return {'id':int(row[0]),'name':row[1] or '', 'username':row[2] or '',
                'active':active,'has_combo':bool(history),'has_any_premium':bool(any_premium),
                'lifetime':tuple(r[0] for r in lifetime)}
    finally:
        c.close()


def _activation_check_eligibility(plan, user):
    if plan == 'combo_649' and user['has_any_premium']:
        raise ValueError('₹649 is NEW member only. Choose ₹499 admin-only renewal for existing 12-group members.')
    if plan == 'renew_499' and not user['has_combo']:
        raise ValueError('₹499 six-month renewal needs earlier ₹300/12-group subscription history.')
    if plan == 'single_289':
        return
    # Never silently discard a different active regular plan's remaining days.
    target = 150 if plan == 'regular_150' else (300 if plan in {'regular_300','combo_649','renew_499'} else None)
    if target and user['active'] and int(user['active'][0]) != target:
        raise ValueError('A different regular plan is ACTIVE. Use Validity Control to change plan without losing its expiry first.')
    # A repeated manual lifetime grant must not be presented as a new purchase.
    products={
        'mom_only':('momson1',), 'real_mom_son_only':('momson2',),
        'album_275':('album',), 'bbc_399':('bbc',),
        'combo_550':('bbc','album'),
        'combo_750':('bbc','album','momson1','momson2'),
    }.get(plan,())
    if products and all(product in user['lifetime'] for product in products):
        raise ValueError('All selected Lifetime products are already ACTIVE. No new activation was queued.')


@app.route('/activate-plan',methods=['GET','POST'])
@auth
def activate_plan():
    # CSRF, admin auth and one-time confirmation apply to the activation POST.
    draft=session.get('plan_activation_draft')
    if draft and time.time()-float(draft.get('created_at',0))>600:
        session.pop('plan_activation_draft',None); draft=None
    if request.method=='POST':
        csrf()
        step=str(request.form.get('step') or '')
        if step=='review':
            uid=_int(request.form.get('user_id'),'User ID')
            if uid<=0:
                raise ValueError('User ID must be a positive number.')
            plan=str(request.form.get('plan_code') or '')
            if plan not in ADMIN_ACTIVATION_PLANS:
                raise ValueError('Invalid plan code.')
            user=_activation_user_info(uid)
            _activation_check_eligibility(plan,user)
            if plan=='single_289':
                session.pop('plan_activation_draft',None)
                flash('₹289 access scope and validity are manual; no automatic lifetime/regular grant was made. Select the exact Group and validity in your manual fulfilment workflow.','error')
                return redirect(url_for('activate_plan',user_id=uid))
            draft={'user_id':uid,'plan_code':plan,'nonce':secrets.token_urlsafe(24),'created_at':time.time()}
            session['plan_activation_draft']=draft
            return redirect(url_for('activate_plan',review='1'))
        if step=='confirm':
            # Consume before mutating: double-click or stale browser refresh cannot create a second intent.
            consumed=session.pop('plan_activation_draft',None)
            if not consumed or time.time()-float(consumed.get('created_at',0))>600 or not hmac.compare_digest(str(request.form.get('nonce') or ''),str(consumed.get('nonce') or '')):
                raise ValueError('Confirmation expired or already used. Review the plan again.')
            uid=int(consumed['user_id']); plan=consumed['plan_code']
            if plan not in ADMIN_ACTIVATION_PLANS or ADMIN_ACTIVATION_PLANS[plan]['family']=='manual':
                raise ValueError('Manual delivery cannot be auto-activated.')
            user=_activation_user_info(uid)
            _activation_check_eligibility(plan,user)
            c=db()
            try:
                c.execute('BEGIN IMMEDIATE')
                existing=c.execute("SELECT id FROM web_local_actions WHERE user_id=? AND kind='admin_plan_activation' AND status IN ('pending','processing') ORDER BY id DESC LIMIT 1",(uid,)).fetchone()
                if existing:
                    c.rollback()
                    raise ValueError(f'Activation already queued/processing as #{existing[0]}. Check status first.')
                now=nowiso()
                c.execute("INSERT INTO web_local_actions(kind,user_id,status,created_at,details) VALUES('admin_plan_activation',?,'pending',?,?)",
                          (uid,now,json.dumps({'plan_code':plan,'reviewed_at':now,'admin_id':ADMIN_ID},separators=(',',':'))))
                action_id=int(c.execute('SELECT last_insert_rowid()').fetchone()[0])
                c.commit()
            except Exception:
                try:c.rollback()
                except Exception:pass
                raise
            finally:c.close()
            _wake_admin_actions()
            log('admin_plan_activation_queued',uid,f'plan={plan};action={action_id};manual_no_payment')
            flash(f'Plan activation queued #{action_id}. No payment/revenue entry was created.','ok')
            return redirect(url_for('activate_plan',user_id=uid))
        raise ValueError('Invalid activation step.')
    requested_uid=str(request.args.get('user_id') or (draft.get('user_id') if draft else '') or '').strip()
    user=None
    if requested_uid:
        try:user=_activation_user_info(_int(requested_uid,'User ID'))
        except ValueError: user=None
    c=db()
    try:
        actions=c.execute("SELECT id,user_id,status,created_at,completed_at,details FROM web_local_actions WHERE kind='admin_plan_activation' ORDER BY id DESC LIMIT 25").fetchall() if table_exists(c,'web_local_actions') else []
    finally:c.close()
    return render_template('activate_plan.html',plans=ADMIN_ACTIVATION_PLANS,user=user,requested_uid=requested_uid,
                           draft=draft if request.args.get('review')=='1' else None,
                           selected_plan=ADMIN_ACTIVATION_PLANS.get(draft.get('plan_code')) if draft and request.args.get('review')=='1' else None,
                           actions=actions)

@app.route('/lifetime-plans')
@auth
def lifetime_plans():
    c=db()
    try:
        payments=c.execute("SELECT id,user_id,plan_code,amount,status,created_at,reviewed_at FROM lifetime_payments ORDER BY id DESC LIMIT 100").fetchall() if table_exists(c,'lifetime_payments') else []
        access=c.execute("SELECT user_id,product_code,status,activated_at,revoked_at,source,updated_at FROM lifetime_entitlements ORDER BY updated_at DESC LIMIT 150").fetchall() if table_exists(c,'lifetime_entitlements') else []
        actions=c.execute("SELECT id,kind,user_id,status,created_at,completed_at,details FROM web_local_actions WHERE kind IN ('lifetime_grant','lifetime_revoke') ORDER BY id DESC LIMIT 30").fetchall() if table_exists(c,'web_local_actions') else []
    finally:c.close()
    return render_template('lifetime_plans.html',payments=payments,access=access,actions=actions)

@app.post('/lifetime-plans/grant')
@auth
def lifetime_plan_grant():
    csrf();uid=_int(request.form.get('user_id'),'User ID');plan=str(request.form.get('plan_code') or '')
    if plan not in MANUAL_LIFETIME_PLANS:raise ValueError('Invalid Lifetime plan.')
    c=db()
    try:ensure_user(c,uid)
    finally:c.close()
    aid=_queue_local_action('lifetime_grant',uid,{'plan_code':plan})
    log('web_lifetime_grant_queue',uid,f'plan={plan};action={aid}');flash(f'Lifetime grant queued as action #{aid}.','ok')
    return redirect(url_for('lifetime_plans'))

@app.post('/lifetime-plans/revoke')
@auth
def lifetime_plan_revoke():
    csrf();uid=_int(request.form.get('user_id'),'User ID');product=str(request.form.get('product') or 'all')
    if product not in {'album','bbc','momson1','momson2','momson','combo','combo750','all'}:raise ValueError('Invalid Lifetime product.')
    c=db()
    try:ensure_user(c,uid)
    finally:c.close()
    aid=_queue_local_action('lifetime_revoke',uid,{'product':product})
    log('web_lifetime_revoke_queue',uid,f'product={product};action={aid}');flash(f'Lifetime revoke queued as action #{aid}.','ok')
    return redirect(url_for('lifetime_plans'))

# ============================================================
# USER PORTAL — no manual user login screen. Identity is read silently from
# signed Telegram WebApp initData. User IDs supplied in query strings/forms
# are never accepted as identity.
# ============================================================
def _portal_verify_init_data(raw):
    if not USER_WEB_ENABLED or not BOT_TOKEN_PORTAL:
        raise ValueError('Telegram verification is not configured.')
    raw=str(raw or '').strip()
    if not raw or len(raw)>16384:
        raise ValueError('Telegram account data missing. Website Bot मधून पुन्हा उघडा.')
    pairs=dict(parse_qsl(raw,keep_blank_values=True,strict_parsing=False))
    received=str(pairs.pop('hash','') or '').lower()
    if len(received)!=64:
        raise ValueError('Telegram signature missing.')
    def calc(values):
        check='\n'.join(f'{k}={values[k]}' for k in sorted(values))
        secret=hmac.new(b'WebAppData',BOT_TOKEN_PORTAL.encode('utf-8'),hashlib.sha256).digest()
        return hmac.new(secret,check.encode('utf-8'),hashlib.sha256).hexdigest()
    ok=hmac.compare_digest(calc(pairs),received)
    # Telegram also exposes a separate signature field on newer clients. Some
    # validation examples omit it from the HMAC string, so accept that official
    # field-layout variant too without changing any user/auth_date value.
    if not ok and 'signature' in pairs:
        alt=dict(pairs);alt.pop('signature',None)
        ok=hmac.compare_digest(calc(alt),received)
    if not ok:
        raise ValueError('Telegram account verification failed.')
    try:auth_date=int(pairs.get('auth_date','0') or 0)
    except ValueError:raise ValueError('Invalid Telegram auth date.') from None
    now=int(time.time())
    if auth_date<=0 or auth_date>now+60 or now-auth_date>USER_WEB_AUTH_MAX_AGE:
        raise ValueError('Telegram session expired. Website Bot मधून पुन्हा उघडा.')
    try:user=json.loads(pairs.get('user','{}') or '{}')
    except Exception:raise ValueError('Telegram user data is invalid.') from None
    uid=int(user.get('id') or 0)
    if uid<=0:raise ValueError('Telegram User ID missing.')
    return uid,user


def portal_auth(fn):
    @wraps(fn)
    def wrapped(*args,**kwargs):
        uid=session.get('portal_user_id')
        if not uid:return redirect(url_for('portal_open'))
        return fn(*args,**kwargs)
    return wrapped


def _portal_upsert_user(uid,tg):
    c=db();now=nowiso()
    try:
        row=c.execute('SELECT 1 FROM users WHERE user_id=?',(int(uid),)).fetchone()
        if row:
            available=set(cols(c,'users'));sets=[];args=[]
            for col,key in [('first_name','first_name'),('last_name','last_name'),('username','username')]:
                if col in available:
                    sets.append(f'{col}=?');args.append(str(tg.get(key) or ''))
            if 'last_seen' in available:sets.append('last_seen=?');args.append(now)
            if sets:
                args.append(int(uid));c.execute('UPDATE users SET '+','.join(sets)+' WHERE user_id=?',tuple(args))
        else:
            c.execute('INSERT INTO users(user_id,first_name,last_name,username,first_seen,last_seen,language) VALUES(?,?,?,?,?,?,?)',
                      (int(uid),str(tg.get('first_name') or ''),str(tg.get('last_name') or ''),str(tg.get('username') or ''),now,now,str(tg.get('language_code') or '')))
        c.commit()
    finally:c.close()


def _portal_snapshot(uid):
    c=db();n=nowiso()
    try:
        urow=c.execute('SELECT * FROM users WHERE user_id=?',(int(uid),)).fetchone()
        user=dict(zip(cols(c,'users'),urow)) if urow else {'user_id':int(uid)}
        regular_active=c.execute("SELECT id,CAST(plan_amount AS INTEGER),start_at,end_at,status,source FROM subscriptions WHERE user_id=? AND status='active' AND end_at>? ORDER BY end_at DESC,id DESC LIMIT 1",(int(uid),n)).fetchone() if table_exists(c,'subscriptions') else None
        regular_latest=c.execute("SELECT id,CAST(plan_amount AS INTEGER),start_at,end_at,status,source FROM subscriptions WHERE user_id=? ORDER BY id DESC LIMIT 1",(int(uid),)).fetchone() if table_exists(c,'subscriptions') else None
        demo=None
        if table_exists(c,'demos'):
            drow=c.execute('SELECT * FROM demos WHERE user_id=? ORDER BY id DESC LIMIT 1',(int(uid),)).fetchone()
            demo=dict(zip(cols(c,'demos'),drow)) if drow else None
        lifetime=[]
        if table_exists(c,'lifetime_entitlements'):
            lifetime=c.execute("SELECT product_code,status,activated_at,updated_at FROM lifetime_entitlements WHERE user_id=? AND status='active' ORDER BY product_code",(int(uid),)).fetchall()
        regular_payments=c.execute('SELECT id,amount,plan_amount,status,created_at,reviewed_at FROM payments WHERE user_id=? ORDER BY id DESC LIMIT 5',(int(uid),)).fetchall() if table_exists(c,'payments') else []
        lifetime_payments=c.execute('SELECT id,plan_code,amount,status,created_at,reviewed_at FROM lifetime_payments WHERE user_id=? ORDER BY id DESC LIMIT 5',(int(uid),)).fetchall() if table_exists(c,'lifetime_payments') else []
        blocked=c.execute('SELECT reason,blocked_at FROM blocked_users WHERE user_id=?',(int(uid),)).fetchone() if table_exists(c,'blocked_users') else None
        return {'user':user,'regular_active':regular_active,'regular_latest':regular_latest,'demo':demo,'lifetime':lifetime,'regular_payments':regular_payments,'lifetime_payments':lifetime_payments,'blocked':blocked}
    finally:c.close()


@app.route('/portal/open')
def portal_open():
    if not USER_WEB_ENABLED:return render_template('portal_error.html',message='User Website सध्या बंद आहे.'),503
    # Returning users go straight to their own limited user section. There is
    # no username/password/OTP login page for portal users.
    if session.get('portal_user_id'):
        return redirect(url_for('portal_dashboard'))
    return render_template('portal_open.html')


@app.post('/portal/auth')
def portal_auth_api():
    try:
        body=request.get_json(silent=True) or {}
        uid,tg=_portal_verify_init_data(body.get('initData',''))
        _portal_upsert_user(uid,tg)
        session['portal_user_id']=int(uid);session['portal_auth_at']=nowiso();session.permanent=True
        return {'ok':True,'redirect':url_for('portal_dashboard')}
    except ValueError as exc:
        return {'ok':False,'error':str(exc)},401


@app.route('/portal')
@portal_auth
def portal_dashboard():
    uid=int(session['portal_user_id']);snap=_portal_snapshot(uid)
    return render_template('portal_dashboard.html',snap=snap,plans=PORTAL_PLANS,bot_username=BOT_USERNAME_PORTAL)


@app.post('/portal/logout')
@portal_auth
def portal_logout():
    session.pop('portal_user_id',None);session.pop('portal_auth_at',None)
    return redirect(url_for('portal_open'))


def _portal_select_plan(uid,code):
    plan=PORTAL_PLANS.get(code)
    if not plan:raise ValueError('Unknown plan.')
    c=db();now=nowiso()
    try:
        if plan['family']=='regular':
            available=set(cols(c,'users'))
            updates=[];args=[]
            if 'selected_plan' in available:updates.append('selected_plan=?');args.append(int(plan['amount']))
            if 'purchase_mode' in available:updates.append('purchase_mode=?');args.append('direct')
            if 'payment_intent_at' in available:updates.append('payment_intent_at=?');args.append(now)
            if updates:
                args.append(int(uid));c.execute('UPDATE users SET '+','.join(updates)+' WHERE user_id=?',tuple(args))
        else:
            if not table_exists(c,'lifetime_purchase_intents'):
                raise ValueError('Lifetime plan database is not ready.')
            c.execute('''INSERT INTO lifetime_purchase_intents(user_id,plan_code,intent_at,consumed,consumed_at)
                         VALUES(?,?,?,0,NULL)
                         ON CONFLICT(user_id) DO UPDATE SET plan_code=excluded.plan_code,intent_at=excluded.intent_at,consumed=0,consumed_at=NULL''',
                      (int(uid),str(code),now))
        c.commit()
    finally:c.close()
    return plan


@app.route('/portal/plan/<code>')
@portal_auth
def portal_plan(code):
    if code == 'combo_750' and not os.path.isfile(os.path.join(BASE_DIR,PORTAL_PLANS['combo_750']['qr'])):
        return redirect(f'https://t.me/{BOT_USERNAME_PORTAL}?start=combo750')
    uid=int(session['portal_user_id']);plan=_portal_select_plan(uid,code)
    return render_template('portal_plan.html',plan=plan,code=code,upi_id=PORTAL_UPI_ID,bot_username=BOT_USERNAME_PORTAL)


@app.route('/portal/qr/<code>')
@portal_auth
def portal_qr(code):
    plan=PORTAL_PLANS.get(code)
    if not plan:abort(404)
    path=os.path.realpath(os.path.join(BASE_DIR,plan['qr']))
    if not path.startswith(os.path.realpath(BASE_DIR)+os.sep) or not os.path.isfile(path):abort(404)
    with open(path,'rb') as fh:data=fh.read()
    response=make_response(data)
    ext=os.path.splitext(path)[1].lower()
    response.headers['Content-Type']='image/png' if ext=='.png' else 'image/jpeg'
    response.headers['Cache-Control']='private, max-age=300'
    return response


# ============================================================
# SIGNED USER WEBSITE — normal HTTPS link, no Telegram Mini App/login required.
# Identity comes only from the bot-generated HMAC token. Query-string user_id is
# never accepted as identity. Once verified, the token is removed by redirect.
# ============================================================
def _user_site_b64decode(value):
    value=str(value or '').strip()
    pad='='*((4-len(value)%4)%4)
    return base64.urlsafe_b64decode((value+pad).encode('ascii')).decode('utf-8')


def _user_site_verify_token(token):
    if not USER_SITE_ENABLED:
        raise ValueError('User Website सध्या बंद आहे.')
    if len(USER_SITE_SECRET)<32:
        raise ValueError('User Website security configure केलेली नाही.')
    token=str(token or '').strip()
    if not token or len(token)>2048 or '.' not in token:
        raise ValueError('Website link invalid आहे. Bot मधून नवीन link उघडा.')
    payload_b64,received=token.rsplit('.',1)
    if len(received)!=64:
        raise ValueError('Website link signature invalid आहे.')
    try:
        payload=_user_site_b64decode(payload_b64)
        uid_text,exp_text=payload.split(':',1)
        uid=int(uid_text);exp=int(exp_text)
    except Exception:
        raise ValueError('Website link invalid आहे.') from None
    expected=hmac.new(USER_SITE_SECRET.encode('utf-8'),payload.encode('utf-8'),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(received.lower(),expected.lower()):
        raise ValueError('Website link verification failed.')
    now=int(time.time())
    if uid<=0 or exp<now:
        raise ValueError('Website link expire झाली आहे. Bot मधून पुन्हा उघडा.')
    if exp-now>USER_SITE_TOKEN_MAX_AGE+120:
        raise ValueError('Website link validity invalid आहे.')
    return uid


def user_site_auth(fn):
    @wraps(fn)
    def wrapped(*args,**kwargs):
        uid=session.get('user_site_user_id')
        if not uid:
            return render_template('user_site_error.html',message='Bot मधून 🌐 My Account button वापरून Website उघडा.'),401
        return fn(*args,**kwargs)
    return wrapped


@app.route('/user/open')
def user_site_open():
    if not USER_SITE_ENABLED:
        return render_template('user_site_error.html',message='User Website सध्या बंद आहे.'),503
    token_value=str(request.args.get('token') or '').strip()
    if not token_value:
        if session.get('user_site_user_id'):
            return redirect(url_for('user_site_dashboard'))
        return render_template('user_site_error.html',message='ही link Bot मधून उघडा. Login किंवा User ID टाकण्याची गरज नाही.'),401
    try:
        uid=_user_site_verify_token(token_value)
        # The user should already exist because the private bot generated the URL.
        # Do not let a typed ID create/switch an account; token verification is the gate.
        c=db()
        try:
            row=c.execute('SELECT 1 FROM users WHERE user_id=?',(int(uid),)).fetchone() if table_exists(c,'users') else None
        finally:
            c.close()
        if not row:
            raise ValueError('Telegram user record सापडला नाही. Bot मध्ये /start करून Website पुन्हा उघडा.')
        session['user_site_user_id']=int(uid)
        session['user_site_auth_at']=nowiso()
        session.permanent=True
        return redirect(url_for('user_site_dashboard'))
    except ValueError as exc:
        return render_template('user_site_error.html',message=str(exc)),401


@app.route('/user')
@user_site_auth
def user_site_dashboard():
    uid=int(session['user_site_user_id'])
    snap=_portal_snapshot(uid)
    return render_template('user_site_dashboard.html',snap=snap,plans=PORTAL_PLANS,bot_username=BOT_USERNAME_PORTAL)


@app.route('/user/plan/<code>')
@user_site_auth
def user_site_plan(code):
    if code == 'combo_750' and not os.path.isfile(os.path.join(BASE_DIR,PORTAL_PLANS['combo_750']['qr'])):
        return redirect(f'https://t.me/{BOT_USERNAME_PORTAL}?start=combo750')
    uid=int(session['user_site_user_id'])
    plan=_portal_select_plan(uid,code)
    return render_template('user_site_plan.html',plan=plan,code=code,upi_id=PORTAL_UPI_ID,bot_username=BOT_USERNAME_PORTAL)


@app.route('/user/qr/<code>')
@user_site_auth
def user_site_qr(code):
    plan=PORTAL_PLANS.get(code)
    if not plan:abort(404)
    path=os.path.realpath(os.path.join(BASE_DIR,plan['qr']))
    if not path.startswith(os.path.realpath(BASE_DIR)+os.sep) or not os.path.isfile(path):abort(404)
    with open(path,'rb') as fh:data=fh.read()
    response=make_response(data)
    ext=os.path.splitext(path)[1].lower()
    response.headers['Content-Type']='image/png' if ext=='.png' else 'image/jpeg'
    response.headers['Cache-Control']='private, max-age=300'
    return response



# V39.1 MINI APP CATALOGUE - BEGIN
from miniapp_catalogue import install as _install_v39_catalogue
_install_v39_catalogue(app)
# V39.1 MINI APP CATALOGUE - END

if __name__=='__main__':app.run(host='0.0.0.0',port=int(os.getenv('PORT','8080')),debug=False)
