"""One-time, source-checked migration of the existing subgroup video block.
Usage: python install_video_posting.py [repository directory] [--check]
Run in the current repository; never replace the full bot from an older ZIP.
"""
from __future__ import annotations
import argparse
import ast
import hashlib
from pathlib import Path
import os
import tempfile

BOT = 'final_demo_bot_group_v9_final_railway.py'
MODULE = 'video_posting.py'
HEADER = '# 21 NOV 2026: INDIAN MASALA SUB GROUP POSTS (MANUAL ONLY)'
END = '# Optional environment-managed additional regular-plan chat registry.'
KNOWN_HASH = 'ad354255ada0146a06b86c7e4c5e4569b60eb9b68b685cc31f51bed19d87c784'
LOADER = '# BEGIN_VIDEO_POSTING_MODULE\nfrom video_posting import install as _install_video_posting\n_install_video_posting(globals())\n# END_VIDEO_POSTING_MODULE\n\n'
HOOK = '    register_video_posting_handlers(app)  # VIDEO_POSTING_ROUTES\n'
MIDDLEWARE = '    app.add_handler(TypeHandler(Update, database_scope_middleware), group=-1000)\n'


def migrate(source: str) -> tuple[str, bool]:
    if '# BEGIN_VIDEO_POSTING_MODULE' in source:
        if source.count(LOADER) != 1 or source.count(HOOK) != 1 or HEADER in source:
            raise ValueError('Partial/modified installation. No source overwritten.')
        return source, False
    if source.count(HEADER) != 1 or source.count(END) != 1:
        raise ValueError('Recognized subgroup source block not found. Send current bot source; do not use an old replacement.')
    start = source.index(HEADER)
    start = source.rfind('\n# ===', 0, start) + 1
    end = source.index(END, start)
    if hashlib.sha256(source[start:end].encode('utf-8')).hexdigest() != KNOWN_HASH:
        raise ValueError('Sub Group block differs from tested 24/26 Nov baseline. No source overwritten.')
    if source.count(MIDDLEWARE) != 1:
        raise ValueError('Startup anchor differs. No source overwritten.')
    if 'register_video_posting_handlers' in source or 'from video_posting import' in source:
        raise ValueError('A video module already exists. No source overwritten.')
    # Do not introduce a route group already used by the host.
    for node in ast.walk(ast.parse(source)):
        if isinstance(node,ast.Call):
            for kw in node.keywords:
                if kw.arg == 'group':
                    try:
                        occupied=ast.literal_eval(kw.value)==-26
                    except (ValueError, TypeError, SyntaxError):
                        occupied=False
                    if occupied:
                        raise ValueError('Telegram handler group -26 is already used. No source overwritten.')
    result = source[:start] + LOADER + source[end:]
    result = result.replace(MIDDLEWARE, MIDDLEWARE + HOOK, 1)
    compile(result, BOT, 'exec')
    return result, True


def atomic_write(path: Path, data: bytes):
    fd, name = tempfile.mkstemp(prefix='.video-posting-', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def run(root: Path, payload: bytes, check=False):
    root=root.resolve()
    if not (root/BOT).is_file() and (root/'tg-cutie-main'/BOT).is_file():
        root=root/'tg-cutie-main'
    if not (root/BOT).is_file():
        raise ValueError('Run in the repository containing '+BOT)
    paths=[root/BOT]
    if (root/'telegram-main'/BOT).is_file():
        paths.append(root/'telegram-main'/BOT)
    compile(payload, MODULE, 'exec')
    operations=[]
    messages=[]
    for main in paths:
        original=main.read_bytes()
        text=original.decode('utf-8-sig')
        # Normalize CRLF only for locating and validating the code block.
        normalized=text.replace('\r\n','\n')
        try:
            patched, changed=migrate(normalized)
        except ValueError as exc:
            raise ValueError(str(main)+': '+str(exc)) from exc
        module=main.with_name(MODULE)
        existing=module.read_bytes() if module.exists() else None
        if not changed:
            if existing is None:
                raise ValueError(str(main)+': module missing after previous installation; restore module file from your own Git commit.')
            compile(existing,str(module),'exec')
            messages.append('ALREADY INSTALLED: '+str(main))
            continue
        if existing is not None and existing!=payload:
            raise ValueError(str(module)+': existing different module; not overwritten.')
        if existing is None:
            operations.append((module,None,payload))
        line_end='\r\n' if b'\r\n' in original and b'\n' not in original.replace(b'\r\n',b'') else '\n'
        bom=b'\xef\xbb\xbf' if original.startswith(b'\xef\xbb\xbf') else b''
        patched_bytes=bom+patched.replace('\n',line_end).encode('utf-8')
        operations.append((main,original,patched_bytes))
        messages.append(('CHECK OK: ' if check else 'MIGRATED: ')+str(main))
    if check:
        return messages
    written=[]
    try:
        for path, old, new in operations:
            atomic_write(path,new)
            written.append((path,old))
    except Exception:
        for path, old in reversed(written):
            if old is None:
                path.unlink(missing_ok=True)
            else:
                atomic_write(path,old)
        raise
    return messages


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',nargs='?',default='.')
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    try:
        for line in run(Path(args.root),Path(__file__).with_name(MODULE).read_bytes(),args.check):
            print(line)
    except Exception as exc:
        print('STOP:',exc)
        raise SystemExit(1)
    print('CHECK ONLY - no files changed.' if args.check else 'OK - no database or ENV changes. Commit only changed Python files.')
