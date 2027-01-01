"""Patch ONLY the user's current Main Bot entrypoint, never replace it with an older copy."""
import ast
import sys
import os
import tempfile
from pathlib import Path

p = Path(sys.argv[1] if len(sys.argv) > 1 else 'final_demo_bot_group_v9_final_railway.py')
s = p.read_text(encoding='utf-8-sig')
if '# BEGIN V24 BUTTON EXPORT' in s:
    print('Already installed.'); sys.exit(0)
tree = ast.parse(s)
if not any(isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name == '_sg_post_keyboard' for x in tree.body):
    sys.exit('STOP: Native _sg_post_keyboard not found. No changes made.')
lines = s.splitlines(keepends=True)
hits = [i for i, line in enumerate(lines) if line.lstrip().startswith('app.run_polling(')]
if len(hits) != 1:
    sys.exit('STOP: Expected one app.run_polling call. No changes made.')
i = hits[0]
indent = lines[i][:len(lines[i])-len(lines[i].lstrip())]
if not indent:
    sys.exit('STOP: Unexpected polling indentation. No changes made.')
insert = [ '# BEGIN V24 BUTTON EXPORT',
    'from demo_main_button_export import install_button_export',
    'install_button_export(app, keyboard_factory=_sg_post_keyboard, admin_id=ADMIN_CHAT_ID)',
    '# END V24 BUTTON EXPORT', '' ]
patched = ''.join(lines[:i]) + ''.join(indent+x+'\n' if x else '\n' for x in insert) + ''.join(lines[i:])
compile(patched, str(p), 'exec')
with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=p.parent, delete=False) as f:
    temp = Path(f.name)
    f.write(patched)
try:
    os.replace(temp, p)
finally:
    temp.unlink(missing_ok=True)
print('OK: only button export registration inserted. Upload updated main file and both export modules.')
