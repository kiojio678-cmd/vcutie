"""Run locally from the active bot repository, not against the database."""
from pathlib import Path
import ast
import os
import sys
import tempfile

MARK = '# V39.1 MINI APP CATALOGUE - BEGIN'
END = '# V39.1 MINI APP CATALOGUE - END'
BLOCK = '''# V39.1 MINI APP CATALOGUE - BEGIN
from miniapp_catalogue import install as _install_v39_catalogue
_install_v39_catalogue(app)
# V39.1 MINI APP CATALOGUE - END

'''


def patch_source(src):
    ast.parse(src)
    if MARK in src or END in src:
        if src.count(MARK) == 1 and src.count(END) == 1 and BLOCK in src:
            return src
        raise ValueError('Partial or modified V39.1 marker; review manually')
    tree = ast.parse(src)
    flask_app = False
    anchors = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == 'app' for t in node.targets):
                if isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name) and node.value.func.id == 'Flask':
                    flask_app = True
        if isinstance(node, ast.If) and ast.unparse(node.test) in ("__name__ == '__main__'", "'__main__' == __name__"):
            anchors.append(node.lineno)
    if not flask_app or len(anchors) != 1:
        raise ValueError('Expected one Flask app and __main__ block; no files modified')
    lines = src.splitlines(keepends=True)
    i = anchors[0] - 1
    result = ''.join(lines[:i]) + '\n' + BLOCK + ''.join(lines[i:])
    ast.parse(result)
    return result


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else '.').resolve()
    target = root / 'admin_web.py'
    for fname in ('miniapp_catalogue.py', 'miniapp_catalogue.html'):
        if not (root / fname).is_file():
            raise SystemExit('Missing ' + fname + '; copy patch files to the bot root first')
    src = target.read_text(encoding='utf-8')
    try:
        out = patch_source(src)
    except (SyntaxError, ValueError) as e:
        raise SystemExit('Installation stopped: ' + str(e))
    if out == src:
        print('V39.1 already integrated; no changes')
        return
    backup = target.with_name('admin_web.py.pre_v391.bak')
    with backup.open('x', encoding='utf-8') as f:
        f.write(src)
    fd, tmp = tempfile.mkstemp(dir=root, prefix='.miniapp_patch_', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
            f.write(out)
        os.chmod(tmp, target.stat().st_mode & 0o777)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print('V39.1 installed. Commit admin_web.py, miniapp_catalogue.py, miniapp_catalogue.html only. Keep .bak locally.')


if __name__ == '__main__':
    main()
