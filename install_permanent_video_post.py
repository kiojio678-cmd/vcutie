"""Install/verify only the Video Posting hook in the latest Old Main Bot.
Never ships or substitutes an older Main Bot. Standard library only.
"""
import argparse
import ast
import os
from pathlib import Path
import tempfile

ENTRY = 'final_demo_bot_group_v9_final_railway.py'
MODULE = 'permanent_video_post'
HOOK = 'install_permanent_video_post'
LEGACY = {'install_simple_demo_link', 'install_demo_group_post'}
KNOWN = LEGACY | {HOOK}


def call_name(node):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id
    return None


def locate(source):
    tree = ast.parse(source)
    defs = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    factory = '_sg_post_keyboard' if '_sg_post_keyboard' in defs else '_main_channel_channel_keyboard'
    if factory not in defs or 'is_admin' not in defs:
        raise ValueError('Expected existing public Broadcast keyboard and is_admin function not found')
    poll = []
    for f in tree.body:
        if isinstance(f, ast.FunctionDef) and f.name == 'main':
            for n in f.body:
                if (isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
                    and isinstance(n.value.func, ast.Attribute) and n.value.func.attr == 'run_polling'
                    and isinstance(n.value.func.value, ast.Name) and n.value.func.value.id == 'app'):
                    poll.append((f,n))
    if len(poll) != 1:
        raise ValueError('Expected one direct app.run_polling() inside main()')
    f, p = poll[0]
    return tree, f, p, factory


def verify(source):
    tree, f, poll, factory = locate(source)
    calls = [n for n in ast.walk(tree) if call_name(n) in KNOWN]
    if len(calls) != 1 or call_name(calls[0]) != HOOK:
        raise ValueError('Posting hook missing, duplicated or replaced by older installer')
    call = calls[0]
    if not any(isinstance(n, ast.Expr) and n.value is call for n in f.body) or call.lineno >= poll.lineno:
        raise ValueError('Posting hook must run inside main() before polling')
    args = call.args
    kw = {k.arg:k.value for k in call.keywords}
    if (len(args)!=1 or not isinstance(args[0],ast.Name) or args[0].id!='app'
        or set(kw)!={'keyboard_factory','main_admin_checker'}
        or not isinstance(kw['keyboard_factory'],ast.Name)
        or kw['keyboard_factory'].id not in ('_sg_post_keyboard','_main_channel_channel_keyboard')
        or not isinstance(kw['main_admin_checker'],ast.Name) or kw['main_admin_checker'].id!='is_admin'):
        raise ValueError('Posting hook arguments changed')
    imports = [n for n in f.body if isinstance(n,ast.ImportFrom) and n.module==MODULE
               and any(a.name==HOOK and a.asname is None for a in n.names) and n.lineno<call.lineno]
    if not imports:
        raise ValueError('Posting hook import missing')
    compile(source, ENTRY, 'exec')
    return True


def patch(source):
    try:
        if verify(source):
            return source
    except ValueError:
        pass
    tree, f, poll, factory = locate(source)
    direct = [n for n in f.body if isinstance(n,ast.Expr) and call_name(n.value) in KNOWN]
    all_calls = [n for n in ast.walk(tree) if call_name(n) in KNOWN]
    if len(direct)!=len(all_calls):
        raise ValueError('Unrecognized legacy registration; refusing unsafe edit')
    # Remove only known old video installers/imports, not unrelated features.
    remove = set()
    for n in direct:
        remove.update(range(n.lineno-1,n.end_lineno))
    for n in f.body:
        if isinstance(n,ast.ImportFrom) and n.module in ('old_main_demo_link','indian_masala_demo_group_post',MODULE):
            if all(a.name in KNOWN and a.asname is None for a in n.names):
                remove.update(range(n.lineno-1,n.end_lineno))
    lines = source.splitlines(keepends=True)
    i = poll.lineno-1
    indent = lines[i][:len(lines[i])-len(lines[i].lstrip())]
    if not indent:
        raise ValueError('Unexpected main() indentation')
    newline = '\r\n' if lines[i].endswith('\r\n') else '\n'
    new = [f'from {MODULE} import {HOOK}',
           f'{HOOK}(app, keyboard_factory={factory}, main_admin_checker=is_admin)']
    result = ''.join((''.join(indent+l+newline for l in new) if j==i else '')+line
                     for j,line in enumerate(lines) if j not in remove)
    verify(result)
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('source', nargs='?', default=ENTRY)
    parser.add_argument('--check',action='store_true')
    a=parser.parse_args()
    p=Path(a.source)
    try:
        if not p.is_file():
            raise ValueError('Put the current Main Bot Python file beside this installer')
        # The module and its signer must stay in the actual repository root.
        for name in (MODULE+'.py','signed_video_links.py'):
            q=p.parent/name
            if not q.is_file():
                raise ValueError(f'Missing {name} in the Main Bot directory')
            compile(q.read_bytes(),str(q),'exec')
        source=p.read_bytes().decode('utf-8-sig')
        if a.check:
            verify(source)
            print('OK: Permanent Video Posting registration and module syntax intact.')
            return
        result=patch(source)
        if result==source:
            print('OK: already installed; nothing changed.')
            return
        # Atomic update; no database writes, backups, or old source replacement.
        tmp=None
        try:
            with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:
                tmp=Path(f.name)
                f.write(result.encode('utf-8'))
            os.replace(tmp,p)
        finally:
            if tmp:tmp.unlink(missing_ok=True)
        print('OK: Video Posting hook installed in your current Main Bot.')
        print('Only known legacy posting hooks replaced; other code untouched.')
    except (OSError,SyntaxError,ValueError) as exc:
        raise SystemExit('STOP: '+str(exc))

if __name__=='__main__':
    main()
