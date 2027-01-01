"""Restore the original 24 Nov v20 demo-link module without replacing the bot.
Run from the current Git repository: python restore_demo_link_v20.py --check
Then: python restore_demo_link_v20.py
Future updates: python restore_demo_link_v20.py --verify
No live API calls, credentials, database operations, or permanent backup files.
"""
from __future__ import annotations
import argparse
import ast
import hashlib
import os
from pathlib import Path
import tempfile

BOT = 'final_demo_bot_group_v9_final_railway.py'
MODULE = 'old_main_demo_link.py'
SIGNED_MODULE = 'signed_video_links.py'
KNOWN_V16_SHA256 = "48980d182d68300d4b59a0fb0775760a85adcb63baf8f3f58ccdad7113747abf"
SIGNED_SHA256 = "794a930ed51865992de7b1f2a3bee764d0232d7401c68833eb63aefedd1669c4"
ORIGINAL_SHA256 = "a6c0cf708e9dccc7f9bde27c604cb1bee1f501ad38dcaafdd6cad3705560cd4d"


def restore_source(source: str) -> tuple[str, bool]:
    tree = ast.parse(source)
    mains = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main']
    if len(mains) != 1:
        raise ValueError('Expected exactly one main() definition; no file changed')
    main = mains[0]
    calls = [n for n in main.body if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
             and isinstance(n.value.func, ast.Attribute) and n.value.func.attr == 'run_polling'
             and isinstance(n.value.func.value, ast.Name) and n.value.func.value.id == 'app']
    if len(calls) != 1:
        raise ValueError('Expected exactly one app.run_polling() in main(); no file changed')
    polling = calls[0]
    names = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    if 'is_admin' not in names or ('_sg_post_keyboard' not in names and 'from video_posting import install' not in source):
        raise ValueError('Native subgroup keyboard or admin checker missing; no file changed')
    imports = [n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == 'old_main_demo_link']
    hooks = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id == 'install_simple_demo_link']
    if imports or hooks:
        if (len(imports) != 1 or len(hooks) != 1 or imports[0] not in main.body
                or not any(a.name == 'install_simple_demo_link' and not a.asname for a in imports[0].names)
                or not any(isinstance(n, ast.Expr) and n.value is hooks[0] for n in main.body)
                or not imports[0].lineno < hooks[0].lineno < polling.lineno):
            raise ValueError('Existing demo hook is unfamiliar or partial; no file changed')
        hook = hooks[0]
        keywords = {k.arg: k.value for k in hook.keywords}
        if (len(hook.args) != 1 or not isinstance(hook.args[0], ast.Name) or hook.args[0].id != 'app'
                or set(keywords) != {'subgroup_keyboard_factory', 'main_admin_checker'}
                or not isinstance(keywords['subgroup_keyboard_factory'], ast.Name)
                or keywords['subgroup_keyboard_factory'].id != '_sg_post_keyboard'
                or not isinstance(keywords['main_admin_checker'], ast.Name)
                or keywords['main_admin_checker'].id != 'is_admin'):
            raise ValueError('Existing demo hook has different arguments; no file changed')
        return source, False
    if 'install_simple_demo_link' in source or 'old_main_demo_link' in source:
        raise ValueError('Unrecognized demo-link reference; no file changed')
    # The exact original v20 module owns handler groups -41 and -40.
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call) or not isinstance(n.func, ast.Attribute) or n.func.attr != 'add_handler':
            continue
        for k in n.keywords:
            if k.arg != 'group':
                continue
            try:
                value = ast.literal_eval(k.value)
            except (ValueError, TypeError, SyntaxError):
                continue
            if value in (-41, -40):
                raise ValueError('Handler group -41/-40 already used; no file changed')
    lines = source.splitlines(keepends=True)
    line = lines[polling.lineno - 1]
    indent = line[:len(line)-len(line.lstrip())]
    if indent != '    ':
        raise ValueError('Unexpected startup indentation; no file changed')
    nl = '\r\n' if line.endswith('\r\n') else '\n'
    block = [
        '    # Original v20 demo link: keep this hook in every future bot update.',
        '    from old_main_demo_link import install_simple_demo_link',
        '    install_simple_demo_link(',
        '        app,',
        '        subgroup_keyboard_factory=_sg_post_keyboard,',
        '        main_admin_checker=is_admin,',
        '    )',
        '',
    ]
    lines.insert(polling.lineno - 1, nl.join(block) + nl)
    patched = ''.join(lines)
    compile(patched, BOT, 'exec')
    return patched, True


def write_atomic(path: Path, data: bytes):
    fd, tmp = tempfile.mkstemp(prefix='.demo-link-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def targets(root: Path):
    root = root.resolve()
    if not (root / BOT).is_file() and not (root / 'telegram-main' / BOT).is_file():
        subroots = [root / x for x in ('tg-cutie-main', 'vcutie-main')
                    if (root / x / BOT).is_file() or (root / x / 'telegram-main' / BOT).is_file()]
        if len(subroots) != 1:
            raise ValueError('Open the current Main Bot project folder, not the Demo Assistant project')
        root = subroots[0]
    result = [p for p in (root / BOT, root / 'telegram-main' / BOT) if p.is_file()]
    if not result:
        raise ValueError('Main bot source not found')
    return result


def run(root: Path, payload: bytes, signed_payload: bytes, *, check=False, verify=False):
    if hashlib.sha256(payload).hexdigest() != ORIGINAL_SHA256:
        raise ValueError("The original v20 module has been changed; use the recovered copy")
    compile(payload, MODULE, 'exec')
    if hashlib.sha256(signed_payload).hexdigest() != SIGNED_SHA256:
        raise ValueError('Original signed video module hash mismatch')
    compile(signed_payload, SIGNED_MODULE, 'exec')
    plans = []
    results = []
    for main in targets(root):
        original = main.read_bytes()
        source = original.decode('utf-8-sig')
        try:
            patched, changed = restore_source(source)
        except ValueError as exc:
            raise ValueError(f'{main}: {exc}') from exc
        module = main.with_name(MODULE)
        signed = main.with_name(SIGNED_MODULE)
        existing = module.read_bytes() if module.is_file() else None
        signed_existing = signed.read_bytes() if signed.is_file() else None
        if existing is not None and existing != payload and hashlib.sha256(existing).hexdigest() != KNOWN_V16_SHA256:
            raise ValueError(f'{module}: unfamiliar version; no files changed. Review your current source first.')
        if signed_existing is not None and signed_existing != signed_payload:
            raise ValueError(f'{signed}: unfamiliar version; no files changed.')
        modules_changed = existing != payload or signed_existing != signed_payload
        if verify and (changed or modules_changed):
            raise ValueError(f'{main}: v20 hook or original module missing/different; restore before deploying')
        if existing != payload:
            plans.append((module, existing, payload))
        if signed_existing != signed_payload:
            plans.append((signed, signed_existing, signed_payload))
        if changed:
            bom = b'\xef\xbb\xbf' if original.startswith(b'\xef\xbb\xbf') else b''
            plans.append((main, original, bom + patched.encode('utf-8')))
        result = 'VERIFIED' if verify else ('CHECK OK' if check else ('RESTORED' if changed or modules_changed else 'ALREADY INSTALLED'))
        results.append(f'{result}: {main}')
    if check or verify:
        return results
    done = []
    try:
        for path, old, new in plans:
            write_atomic(path, new)
            done.append((path, old))
    except Exception:
        for path, old in reversed(done):
            if old is None:
                path.unlink(missing_ok=True)
            else:
                write_atomic(path, old)
        raise
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', nargs='?', default='.')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true')
    mode.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    try:
        original_dir = Path(__file__).with_name('original_v20')
        payload = (original_dir / MODULE).read_bytes()
        signed_payload = (original_dir / SIGNED_MODULE).read_bytes()
        for line in run(Path(args.root), payload, signed_payload, check=args.check, verify=args.verify):
            print(line)
        print('Original v20 module SHA256:', hashlib.sha256(payload).hexdigest())
        print('No database, ENV, or other bot feature changes.')
    except Exception as exc:
        print('STOP:', exc)
        raise SystemExit(1)
