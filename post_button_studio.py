"""V40.5: native Telegram post-button design helpers.

Use the existing public URL keyboard as the sole source of destination URLs.
No payment, access, media, or broadcast processing lives in this module.
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M

# Short labels (one full-width row for each plan). Details belong in the bot.
LABELS = {
    'plan150': ('₹150 · Marathi · 30 Days', '₹150 · सिर्फ मराठी · 30 दिन'),
    'plan300': ('🔥 ₹300 · 12 Groups · 45 Days', '🔥 ₹300 · 12 ग्रुप · 45 दिन'),
    'offer649': ('👑 ₹649 · Premium · 6 Months', '👑 ₹649 · प्रीमियम · 6 महीने'),
    'album275': ('₹275 · Album · Lifetime', '₹275 · Album · Lifetime'),
    'single289': ('₹289 · Mom Son · 2 Groups', '₹289 · Mom Son · 2 ग्रुप'),
    'bbc399': ('₹399 · BBC · Lifetime', '₹399 · BBC · Lifetime'),
    'combo550': ('₹550 · 2 Collections · Lifetime', '₹550 · 2 Collections · Lifetime'),
    'combo750': ('💎 ₹750 · 3 Collections · Lifetime', '💎 ₹750 · 3 Collections · Lifetime'),
    'getdemo': ('🎁 Free Demo', '🎁 फ्री डेमो'),
    'allplans': ('📊 Compare All Plans', '📊 सभी प्लान देखें'),
    'language': ('🌐 Language', '🌐 भाषा'),
    'websitebuy': ('🌐 Website', '🌐 वेबसाइट'),
    'demo': ('▶ WATCH FULL DEMO', '▶ पूरा डेमो देखें'),
    'support': ('💬 Contact Admin', '💬 एडमिन से संपर्क'),
    'join': ('Join Main Channel', 'मुख्य चैनल जॉइन करें'),
}
PLAN_KEYS = ('plan300','plan150','offer649','album275','bbc399','single289','combo550','combo750')
ORDER = ('demo',*PLAN_KEYS,'getdemo','allplans','language','support','join','websitebuy')
PRESETS = {
    'compact': ('demo','plan300','plan150','offer649','allplans','support'),
    'premium': ('demo','plan300','plan150','offer649','combo550','combo750','allplans','support'),
    'lifetime': ('demo','album275','bbc399','single289','combo550','combo750','allplans','support'),
    'hindi': ('demo','plan300','offer649','allplans','support'),
}
STYLES = {'default':None,'blue':'primary','green':'success','red':'danger'}
DEFAULT_STYLE = {'demo':'blue','plan300':'green','offer649':'blue','combo750':'blue'}
MAX_BUTTONS = 24


def button(text, *, url=None, callback_data=None, style='default'):
    """PTB 22.7+ supports style; older installed versions remain functional."""
    args = {'url':url} if url is not None else {'callback_data':callback_data}
    v = STYLES.get(style)
    if v:
        try:
            return B(text,style=v,**args)
        except TypeError:
            pass
    return B(text,**args)


def payload_key(url, text=''):
    try:
        u=urlsplit(url)
        if u.hostname not in ('t.me','telegram.me'): return ''
        vals=parse_qs(u.query).get('start',[])
        if len(vals)==1 and vals[0] in LABELS: return vals[0]
        if len(vals)==1 and vals[0].startswith('v_g'): return 'demo'
    except (ValueError,TypeError): return ''
    folded=text.casefold()
    if 'contact admin' in folded: return 'support'
    if 'join indian masala' in folded: return 'join'
    return ''


def catalogue(markup):
    """Reject non-URL entries; dedupe identical URLs; preserve unknown buttons."""
    out={}; seen=set()
    for row in markup.inline_keyboard:
        for b in row:
            url=getattr(b,'url',None)
            if not url: raise ValueError('Public keyboard contains a non-URL button')
            if url in seen: continue
            seen.add(url)
            key=payload_key(url,b.text or '')
            if not key or key in out:
                key='x'+hashlib.sha256(url.encode()).hexdigest()[:14]
            out[key]={'url':url,'text':str(b.text or '')}
    if not out: raise ValueError('No public buttons available')
    if len(out)>MAX_BUTTONS: raise ValueError('Too many public buttons; maximum 24')
    return out


def preset(cat, name):
    if name=='all': return [k for k in ORDER if k in cat]+[k for k in cat if k not in ORDER]
    if name=='legacy': return list(cat)
    selected=[k for k in PRESETS.get(name,PRESETS['compact']) if k in cat]
    # For a legacy keyboard with no known plans keep all of its buttons.
    if not any(k in cat for k in PLAN_KEYS): return list(cat)
    return selected


def default_label(cat,key,lang='mr'):
    return LABELS[key][lang=='hi'] if key in LABELS else cat[key]['text']


def render(cat, selected, labels=None, styles=None, lang='mr'):
    labels=labels or {};styles=styles or {}
    if not selected or len(selected)>MAX_BUTTONS or len(set(selected))!=len(selected):
        raise ValueError('Select at least one unique button')
    rows=[]
    for key in selected:
        if key not in cat: raise ValueError('Button is no longer available')
        label=labels.get(key) or default_label(cat,key,lang)
        style=styles.get(key,DEFAULT_STYLE.get(key,'default'))
        if key in labels: validate_label(label)
        rows.append([button(label,url=cat[key]['url'],style=style)])
    return M(rows)


def validate_label(value):
    if not isinstance(value,str) or not value.strip() or len(value)>44 or any(ord(c)<32 for c in value):
        raise ValueError('Button name must contain 1–44 characters on one line')
    return value.strip()


def target_config(marathi,storage):
    """Hindi optional, never infer a destination or accept the storage group."""
    raw=os.getenv('HINDI_SUB_GROUP_ID','').strip()
    if not raw: return {'mr':marathi}
    try: hindi=int(raw)
    except ValueError: raise ValueError('Invalid HINDI_SUB_GROUP_ID') from None
    if hindi>=-1000000000000 or hindi in (marathi,storage):
        raise ValueError('Hindi group must be a different valid -100... group')
    return {'mr':marathi,'hi':hindi}


def template_path():
    root=os.getenv('BOT_DATA_DIR','').strip() or os.getenv('RAILWAY_VOLUME_MOUNT_PATH','').strip()
    if not root: root='/data' if Path('/data').is_dir() else str(Path(__file__).resolve().parent)
    return Path(root)/'post_button_templates_v405.json'


def _read_templates(path):
    if not path.exists(): return {}
    if path.stat().st_size>128_000: raise ValueError('Template file is too large')
    data=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data,dict): raise ValueError('Invalid template file')
    return data


def save_template(uid,lang,selected,labels,styles,path=None):
    """Store stable keys and labels only, never signed links or bot secrets."""
    path=Path(path or template_path()); path.parent.mkdir(parents=True,exist_ok=True)
    # No unknown/hash keys or custom URLs in saved templates; existing links
    # are resolved afresh when a later post is composed.
    keys=[k for k in selected if k in LABELS]
    if not keys: raise ValueError('Select a known button before saving a template')
    data=_read_templates(path); data[f'{int(uid)}:{lang}']={
        'selected':keys,'labels':{k:validate_label(v) for k,v in labels.items() if k in keys},
        'styles':{k:v for k,v in styles.items() if k in keys and v in STYLES}}
    fd,temp=tempfile.mkstemp(dir=path.parent,prefix='.post-template-')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(data,f,ensure_ascii=False)
        os.replace(temp,path)
    finally:
        if os.path.exists(temp): os.unlink(temp)


def load_template(uid,lang,cat,path=None):
    data=_read_templates(Path(path or template_path())).get(f'{int(uid)}:{lang}')
    if not isinstance(data,dict): raise ValueError('No saved template for this language')
    selected=list(dict.fromkeys(k for k in data['selected'] if k in cat and k in LABELS))
    labels={k:validate_label(v) for k,v in data.get('labels',{}).items() if k in selected}
    styles={k:v for k,v in data.get('styles',{}).items() if k in selected and v in STYLES}
    if not selected: raise ValueError('Saved buttons are no longer available')
    return selected,labels,styles
