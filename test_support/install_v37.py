"""Apply V37 to CURRENT repo, not a stale main bot file. Run from repo root."""
from pathlib import Path
import ast
import shutil
import sys

MAIN='final_demo_bot_group_v9_final_railway.py'
MIRROR='local_cloud_mirror.py'
MARK='# V37_MEMBERSHIP_PREVIEW_INTEGRATION'

def patch_main(s):
    if MARK in s:
        if all(x in s for x in ('_V37_PREVIEW.initialize()', '_V37_PREVIEW.install(app)', '_v37_bind(globals())')): return s
        raise ValueError('Incomplete V37 marker; restore backup and inspect.')
    required=['plan_callback','lifetime_user_callback','sixmonth_payment_callback','getpremium_649_callback','start','db','is_bot_blocked','is_maintenance','_sxm_new_eligible','_lifetime_plan']
    names={n.name for n in ast.parse(s).body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
    missing=set(required)-names
    if missing: raise ValueError('Unsupported main source: '+','.join(sorted(missing)))
    edits=[("    if getattr(DATABASE, 'row_mirror', None) is not None:\n        _startup_stage('Turso row mirror registration', DATABASE.rescan_mirror_tables)",
            "    _V37_PREVIEW.initialize()\n\n    if getattr(DATABASE, 'row_mirror', None) is not None:\n        _startup_stage('Turso row mirror registration', DATABASE.rescan_mirror_tables)"),
           ('    app.add_handler(TypeHandler(Update, database_scope_middleware), group=-1000)\n    _cma_install(app)',
            '    app.add_handler(TypeHandler(Update, database_scope_middleware), group=-1000)\n    _V37_PREVIEW.install(app)\n    _cma_install(app)'),
           ('if __name__ == "__main__":\n    main()',
            MARK+'\nfrom membership_preview import bind as _v37_bind\n_v37_bind(globals())\n\nif __name__ == "__main__":\n    main()')]
    for old,new in edits:
        if s.count(old)!=1: raise ValueError('Unsupported source layout; no changes made. Missing/ambiguous anchor: '+old[:80])
        s=s.replace(old,new,1)
    compile(s,MAIN,'exec')
    return s

def patch_mirror(s):
    if "'membership_preview_content'" in s: return s
    key="BUSINESS_TABLES=(\n"
    if s.count(key)!=1: raise ValueError('Unsupported mirror layout; no changes made.')
    s=s.replace(key,key+"    'membership_preview_content',\n",1)
    compile(s,MIRROR,'exec')
    return s

def install(root):
    root=Path(root); main=root/MAIN; mirror=root/MIRROR
    if not (root/'membership_preview.py').is_file(): raise ValueError('Copy membership_preview.py into the project root first.')
    originals={main:main.read_text(encoding='utf-8'),mirror:mirror.read_text(encoding='utf-8')}
    changed={main:patch_main(originals[main]),mirror:patch_mirror(originals[mirror])}
    for p,new in changed.items():
        if new==originals[p]: continue
        backup=p.with_name(p.name+'.pre_v37.bak')
        if not backup.exists(): shutil.copy2(p,backup)
    for p,new in changed.items():
        if new!=originals[p]:
            tmp=p.with_name(p.name+'.v37.tmp'); tmp.write_text(new,encoding='utf-8'); tmp.replace(p)
    print('V37 integration installed; backup files retained locally. Commit only the three .py runtime files.')

if __name__=='__main__':
    try: install(Path(sys.argv[1]) if len(sys.argv)>1 else Path.cwd())
    except Exception as exc:
        print('V37 installer stopped:',exc,file=sys.stderr); sys.exit(1)
