#!/usr/bin/env python3
"""Safely insert the v13 demo-link handler into a CURRENT Indian Masala Main Bot source.
No DB, payment, memberships, env secrets or other business logic is altered.
"""
from __future__ import annotations

import argparse
import ast
from pathlib import Path
import shutil
import sys

ADDON = 'old_main_demo_link.py'
MARK = '# INDIAN_MASALA_DEMO_LINK_INTEGRATION'
BLOCK = '''{ind}{mark}
{ind}from old_main_demo_link import install_simple_demo_link
{ind}install_simple_demo_link(
{ind}    app,
{ind}    subgroup_keyboard_factory=globals().get("_sg_post_keyboard"),
{ind})

'''


def check_native_contract(tree: ast.AST) -> list[str]:
    """Fail before changing anything if the saved version lacks native Sub Group publishing."""
    funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    issues = []
    keyboard = funcs.get('_sg_post_keyboard')
    if keyboard is None:
        issues.append('Native _sg_post_keyboard() function not found')
    else:
        ar = keyboard.args
        req = len(ar.posonlyargs) + len(ar.args) - len(ar.defaults)
        if req > 0 or len(ar.kwonlyargs) != len(ar.kw_defaults) or any(v is None for v in ar.kw_defaults):
            issues.append('_sg_post_keyboard() needs required arguments (addon expects zero)')
    strings = [n.value for n in ast.walk(tree) if isinstance(n,ast.Constant) and isinstance(n.value, str)]
    if not any('ab_subgroup_send' in s for s in strings):
        issues.append('Existing Sub Group Confirm callback ab_subgroup_send not found')
    if not any('sg_post_pending' in s for s in strings):
        issues.append('Existing Sub Group preview state sg_post_pending not found')
    if not any('subgroup_post' in s for s in strings):
        issues.append('Existing Broadcast Sub Group input action subgroup_post not found')
    return issues


def main() -> int:
    parser=argparse.ArgumentParser(description='Install demo link in a current Indian Masala Main Bot .py file')
    parser.add_argument('target',help='Actual CURRENT OLD Main Bot Python source (not the new assistant main.py)')
    parser.add_argument('--check',action='store_true',help='Inspect only; do not change file')
    args=parser.parse_args()
    target=Path(args.target).expanduser().resolve()
    helper=Path(__file__).resolve().parent / ADDON
    if not target.is_file():
        print(f'ERROR: Main Bot Python file does not exist: {target}')
        return 2
    if not helper.is_file() or helper.resolve()==target:
        print(f'ERROR: Keep {ADDON} beside this installer, and select the Main Bot source')
        return 2
    # Do not touch a bot named main.py by mistake: user has a second bot using main.py.
    if target.name=='main.py':
        print('SAFETY STOP: main.py belongs to the NEW Demo Assistant in your current deployment. Select your OLD Main Bot Python source by its actual filename.')
        return 2
    raw=target.read_bytes()
    try:
        source=raw.decode('utf-8-sig')
        tree=ast.parse(source,filename=str(target))
    except (UnicodeError,SyntaxError) as exc:
        print(f'ERROR: Source could not be parsed: {exc}')
        return 2
    issues=check_native_contract(tree)
    if issues:
        print('SAFETY STOP: Source does not contain the expected CURRENT Sub Group broadcast implementation:')
        for x in issues:print(' - '+x)
        print('This may be an older Main Bot version. Nothing changed. Use the newest GitHub source; DO NOT overwrite newer code with an old copy.')
        return 3
    if MARK in source or 'install_simple_demo_link(' in source:
        print('ALREADY INTEGRATED: existing demo-link code found. No change made.')
        return 0
    if 'install_demo_group_post(' in source:
        print('SAFETY STOP: v10 upload wizard is installed; remove it deliberately before v13 to avoid conflict. No change made.')
        return 3
    main_func=next((n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main'),None)
    if main_func is None:
        print('SAFETY STOP: main() function missing. Nothing changed.')
        return 3
    polls=[]
    for n in ast.walk(main_func):
        if isinstance(n, ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='run_polling' and isinstance(n.func.value,ast.Name) and n.func.value.id=='app':
            polls.append(n)
    if len(polls)!=1:
        print(f'SAFETY STOP: Expected exactly one app.run_polling() inside main(), got {len(polls)}. Nothing changed.')
        return 3
    newline='\r\n' if b'\r\n' in raw else '\n'
    lines=source.splitlines(keepends=True)
    idx=polls[0].lineno-1
    # Place before optional Starting Telegram polling message as well.
    if idx>0 and 'logging.info("Starting Telegram polling now")' in lines[idx-1]:
        idx-=1
    poll_line=lines[polls[0].lineno-1]
    ind=poll_line[:len(poll_line)-len(poll_line.lstrip(' \t'))]
    if not ind:
        print('SAFETY STOP: unexpected indentation of app.run_polling(). Nothing changed.')
        return 3
    new_lines=lines[:idx]+[BLOCK.format(ind=ind,mark=MARK).replace('\n',newline)]+lines[idx:]
    result=''.join(new_lines)
    try: ast.parse(result,filename=str(target))
    except SyntaxError as exc:
        print(f'SAFETY STOP: generated code is not valid Python: {exc}. Nothing changed.')
        return 3
    print(f'READY: will add the demo handler before app.run_polling() at original line {polls[0].lineno}, without changing Main Bot business code.')
    if args.check:
        print('CHECK ONLY: no file changed.')
        return 0
    backup=target.with_name(target.name+'.before_demo_link.bak')
    if backup.exists():
        print(f'SAFETY STOP: existing backup {backup.name}. Confirm past edits before running again.')
        return 3
    if not (target.parent / ADDON).exists():
        shutil.copy2(helper,target.parent/ADDON)
        print(f'COPIED: {ADDON} next to Main Bot source.')
    backup.write_bytes(raw)
    temp=target.with_name(target.name+'.demo_new.tmp')
    temp.write_bytes(result.encode('utf-8'))
    temp.replace(target)
    print(f'OK: Updated {target.name}; backup: {backup.name}')
    print('Commit BOTH the updated main Python file and old_main_demo_link.py; then deploy on OLD Bot Railway service.')
    return 0

if __name__=='__main__':
    sys.exit(main())
