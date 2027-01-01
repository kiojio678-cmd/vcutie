"""Offline source-isolated regression for Admin bundle-only manual activation."""
import ast
import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

BOT = Path(__file__).resolve().parents[1] / "final_demo_bot_group_v9_final_railway.py"
WEB = Path(__file__).resolve().parents[1] / "admin_web.py"


def test_bundle_only_manual_activation_does_not_invent_payments():
    source = BOT.read_text()
    web_source = WEB.read_text()
    assert "'ab_planact_confirm'" in source
    assert '"/groupactivate"' not in source
    assert "def activate_individual_group" not in web_source
    tree = ast.parse(source)
    names = ('_manual_bundle_plan_validation', '_manual_bundle_plan_queue')
    funcs = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names}
    assert len(funcs) == len(names)
    with TemporaryDirectory() as tmp:
        file = str(Path(tmp, 'test.sqlite'))
        def db():
            return sqlite3.connect(file)
        with db() as c:
            c.execute('CREATE TABLE users (user_id INTEGER PRIMARY KEY)')
            c.executemany('INSERT INTO users VALUES (?)', [(101,), (102,)])
            c.execute('CREATE TABLE subscriptions (id INTEGER PRIMARY KEY,user_id INTEGER,plan_amount INTEGER,status TEXT,end_at TEXT)')
            c.execute('CREATE TABLE lifetime_entitlements (user_id INTEGER, product_code TEXT, status TEXT)')
            c.execute('CREATE TABLE web_local_actions (id INTEGER PRIMARY KEY,kind TEXT,user_id INTEGER,status TEXT,created_at TEXT,details TEXT)')
            c.execute('CREATE TABLE payments (id INTEGER PRIMARY KEY,user_id INTEGER,amount INTEGER)')
            c.execute('INSERT INTO subscriptions VALUES (1,102,150,?,?)',('active','2099-01-01T00:00:00+00:00'))
        env = {
            'db': db, 'datetime': datetime, 'timezone': timezone, 'json': json, 'time': time,
            'ADMIN_CHAT_ID': 1, 'is_bot_blocked': lambda uid: False,
            'log_admin': lambda *args, **kwargs: None,
            '_ADMIN_BUNDLE_MANUAL_PLANS': {
                'm150': ('regular_150', '₹150'), 'm300': ('regular_300', '₹300'),
                'mom': ('mom_only', 'Mom'), 'real': ('real_mom_son_only', 'Real'),
            },
            '_lifetime_plan': lambda code: {'products': {
                'mom_only': ['momson1'], 'real_mom_son_only': ['momson2']
            }[code]} if code in {'mom_only', 'real_mom_son_only'} else None,
        }
        isolated = ast.fix_missing_locations(ast.Module(body=[funcs[name] for name in names], type_ignores=[]))
        exec(compile(isolated, '<source-portion>', 'exec'), env)
        assert env['_manual_bundle_plan_queue'](101, 'regular_300') == 1
        try:
            env['_manual_bundle_plan_queue'](101, 'regular_300')
        except ValueError:
            pass
        else:
            assert False, 'duplicate action accepted'
        with db() as c:
            c.execute('UPDATE web_local_actions SET status=? WHERE id=?', ('completed', 1))
        assert env['_manual_bundle_plan_queue'](101, 'mom_only') == 2
        try:
            env['_manual_bundle_plan_queue'](102, 'regular_300')
        except ValueError:
            pass
        else:
            assert False, 'unintended plan change accepted'
        try:
            env['_manual_bundle_plan_queue'](404, 'real_mom_son_only')
        except ValueError:
            pass
        else:
            assert False, 'unknown user accepted'
        with db() as c:
            actions = c.execute('SELECT details FROM web_local_actions ORDER BY id').fetchall()
            assert [json.loads(a[0])['plan_code'] for a in actions] == ['regular_300','mom_only']
            assert c.execute('SELECT COUNT(*) FROM payments').fetchone()[0] == 0
