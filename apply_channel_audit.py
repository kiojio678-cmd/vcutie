"""Apply only the Main/Backup membership feature to the current bot source.
Run from the repository root: python apply_channel_audit.py
No database or ENV file is opened by this installer. Re-running is safe.
"""
from pathlib import Path
import argparse
import ast
import shutil

FILE='final_demo_bot_group_v9_final_railway.py'
MARK='# CHANNEL_MEMBERSHIP_AUDIT_V1'
SCHEMA='            ("init_db", init_db),'
INSTALL='    app.add_handler(TypeHandler(Update, database_scope_middleware), group=-1000)'
END='\nif __name__ == "__main__":\n    main()'
BLOCK='''
# CHANNEL_MEMBERSHIP_AUDIT_V1
from channel_membership_admin import ChannelAudit as _CMA_Class
_CMA_AUDIT = _CMA_Class(db, MAIN_CHANNEL_ID or os.getenv('INDIAN_MASALA_CHAT_ID','0'),
                       os.getenv('BACKUP_CHANNEL_ID','0'), ADMIN_CHAT_ID)
_CMA_READY = False

def _cma_initialize():
    global _CMA_READY
    try:
        _CMA_AUDIT.initialize()
        _CMA_READY = True
    except Exception:
        logging.exception('Channel membership audit unavailable; main bot will continue')

def _cma_install(app):
    if _CMA_READY:
        _CMA_AUDIT.install(app)

_CMA_PANEL_BASE = admin_panel_keyboard
_CMA_BROADCAST_BASE = admin_broadcast_keyboard

def _cma_add_button(keyboard):
    if not _CMA_READY:
        return keyboard
    rows = [list(row) for row in keyboard.inline_keyboard]
    if not any(getattr(b,'callback_data',None)=='cma_center' for row in rows for b in row):
        rows.insert(1,[InlineKeyboardButton('Main & Backup Membership',callback_data='cma_center')])
    return InlineKeyboardMarkup(rows)

def admin_panel_keyboard():
    return _cma_add_button(_CMA_PANEL_BASE())

def admin_broadcast_keyboard():
    return _cma_add_button(_CMA_BROADCAST_BASE())

'''

def patch(text):
    if MARK in text:
        if all(v in text for v in ('("channel membership audit schema", _cma_initialize)', '    _cma_install(app)', '_CMA_PANEL_BASE = admin_panel_keyboard')):
            return text
        raise ValueError('Partial feature detected; no automatic changes made.')
    for anchor in (SCHEMA,INSTALL,END):
        if text.count(anchor)!=1:
            raise ValueError('Expected exactly one compatible anchor; no files were modified: '+anchor.strip())
    text=text.replace(SCHEMA,SCHEMA+'\n            ("channel membership audit schema", _cma_initialize),',1)
    text=text.replace(INSTALL,INSTALL+'\n    _cma_install(app)',1)
    text=text.replace(END,'\n'+BLOCK+END,1)
    ast.parse(text)
    return text


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('root',nargs='?',default='.'); args=ap.parse_args()
    root=Path(args.root).resolve(); module=Path(__file__).resolve().with_name('channel_membership_admin.py')
    if not module.is_file():
        raise SystemExit('Missing channel_membership_admin.py beside installer.')
    paths=[root/FILE,root/'telegram-main'/FILE]
    paths=[p for p in paths if p.is_file()]
    if not paths:
        raise SystemExit('Bot Python source not found. Run inside the current repository root.')
    plans=[]
    for p in paths:
        old=p.read_text(encoding='utf-8-sig')
        plans.append((p,old,patch(old)))
    # Validate every source before writing any of them.
    for p,old,new in plans:
        dst=p.with_name(module.name)
        if module.resolve()!=dst.resolve():
            shutil.copyfile(module,dst)
        if old!=new:
            p.write_text(new,encoding='utf-8')
            print('PATCHED:',p)
        else:
            print('Already patched:',p)
        print('MODULE:',dst)
    print('Done. Upload changed bot Python source and channel_membership_admin.py to their original GitHub paths.')

if __name__=='__main__':
    main()
