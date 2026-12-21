"""Find nested FFieldPaths and ArrayGetByRef usages in cooked Blueprints."""
import sys, glob, os
import os, sys; _R = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [_R, os.path.dirname(_R), os.path.join(_R, '..', '..', '..', '_tools')]
import kismet
files = [f for a in sys.argv[1:] for f in glob.glob(a, recursive=True)]
nested = agbr = 0
for f in files:
    try:
        pk = kismet.Package(f)
    except Exception:
        continue
    for i, e in enumerate(pk.exports):
        if pk.exp_class(e) != 'Function': continue
        try:
            r, sc = kismet.disasm(pk, i)
        except Exception:
            continue
        def rec(x, parent=None):
            global nested, agbr
            if x.op == 'ArrayGetByRef':
                agbr += 1
                if agbr <= 4:
                    print('ArrayGetByRef in', os.path.basename(f), e['name'], 'parent', parent.op if parent else None,
                          [sc.fmt_arg(k, v) for k, v, o in (parent.args if parent else [])])
            for k, v, o in x.args:
                if k == 'prop' and len(v[0]) > 1:
                    nested += 1
                    if nested <= 6:
                        print('nested path', v, 'op', x.op, 'in', os.path.basename(f), e['name'], 'owner', pk.ref(v[1]))
            for c in x.kids: rec(c, x)
        for st in sc.stmts: rec(st)
print('nested', nested, 'ArrayGetByRef', agbr)
