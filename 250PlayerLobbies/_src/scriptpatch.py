"""Insert assembled bytecode into a cooked UFunction and keep every code offset valid.

Absolute in-memory code offsets live in: Jump, JumpIfNot, PushExecutionFlow, SwitchValue
(end and case offsets) and SkipOffsetConst (latent action Linkage).  Ubergraph entry points
are the IntConst argument of `LocalFinalFunction ExecuteUbergraph_X(IntConst entry)` in the
event stubs.  Context skip counts are relative sizes and never change when whole statements
are inserted between statements.
"""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kismet
import asm

ABS_OPS = {'Jump', 'JumpIfNot', 'PushExecutionFlow', 'SkipOffsetConst', 'SwitchValue'}


def walk(stmts):
    for st in stmts:
        stack = [st]
        while stack:
            e = stack.pop()
            yield e
            stack.extend(reversed(e.kids))


def abs_fields(sc):
    """(disk offset, value) of every absolute code offset in a script."""
    return [(o, v) for e in walk(sc.stmts) if e.op in ABS_OPS for k, v, o in e.args if k == 'skip']


def entry_fields(pk, sc, ubergraph_index):
    """(disk offset, value) of ubergraph entry IntConsts in a stub."""
    out = []
    for e in walk(sc.stmts):
        if e.op == 'LocalFinalFunction' and e.args[0][1] == ubergraph_index + 1:
            k = e.kids[0]
            assert k.op == 'IntConst', k.op
            out.append((k.args[0][2], k.args[0][1]))
    return out


def edit_function(pk, ei, insert_at=None, block=None, entry_map=None, ubergraph_index=None):
    """Return the new export bytes for function export `ei`.

    insert_at:  in-memory offset of the statement before which `block` (asm tokens) goes
    entry_map:  f(old_entry) -> new_entry, applied to ubergraph entry IntConsts in this function
    Absolute offsets > insert_at are shifted by the block size; offsets == insert_at keep
    pointing at insert_at, i.e. at the new block.
    """
    e = pk.exports[ei]
    start = e['off'] - pk.h['total']
    data = bytearray(pk.ue[start:start + e['size']])
    r = kismet.struct_export(pk, ei)
    sc = kismet.Script(pk, r['script_off'], r['storage_size'])
    so = r['script_off']
    script = bytearray(pk.ue[so:so + r['storage_size']])
    blk_disk, blk_mem, labels = b'', 0, {}
    if block is not None:
        st = [s for s in sc.stmts if s.mem == insert_at]
        assert len(st) == 1, 'insert point %d is not a statement boundary' % insert_at
        disk_at = st[0].disk - so
        blk_disk, blk_mem, labels = asm.assemble(block, insert_at)
        for off, v in abs_fields(sc):
            if v > insert_at:
                struct.pack_into('<I', script, off - so, v + blk_mem)
    if entry_map:
        for off, v in entry_fields(pk, sc, ubergraph_index):
            struct.pack_into('<i', script, off - so, entry_map(v))
    if block is not None:
        script = script[:disk_at] + blk_disk + script[disk_at:]
    new = data[:so - start] + script + data[r['tail_off'] - start:]
    struct.pack_into('<ii', new, r['bc_size_off'] - start, r['bc_size'] + blk_mem, r['storage_size'] + len(blk_disk))
    return bytes(new), blk_mem, labels


def statement_signature(sc, e, blank_ints=False):
    """Structural fingerprint of a statement, with code offsets (and optionally ints) blanked."""
    out = []
    for x in walk([e]):
        out.append((x.op, tuple((k, None if k == 'skip' or (blank_ints and k == 'int') else v)
                                for k, v, o in x.args)))
    return out


def check_insertion(old_pk, old_ei, new_pk, new_ei, insert_at, blk_mem, entry_map=None, ubergraph_index=None):
    """Old statements must reappear unchanged after the block, every absolute offset must map
    old->new and land on a statement start, and the block must start at insert_at."""
    _, osc = kismet.disasm(old_pk, old_ei)
    r, nsc = kismet.disasm(new_pk, new_ei)
    assert nsc.mem == r['bc_size'], 'size mismatch'
    shift = lambda t: t + blk_mem if (insert_at is not None and t > insert_at) else t
    new_by_mem = {s.mem: s for s in nsc.stmts}
    starts = set(new_by_mem)
    # old statements reappear (moved by blk_mem when at or after insert_at)
    for s in osc.stmts:
        nm = s.mem + (blk_mem if insert_at is not None and s.mem >= insert_at else 0)
        assert nm in new_by_mem, ('missing statement', s.mem)
        b = bool(entry_map)
        assert statement_signature(osc, s, b) == statement_signature(nsc, new_by_mem[nm], b), ('changed', s.mem)
    # absolute offsets in the moved/kept statements map exactly
    old_abs = [v for e in walk(osc.stmts) if e.op in ABS_OPS for k, v, o in e.args if k == 'skip']
    block_stmts = [s for s in nsc.stmts if insert_at is not None and insert_at <= s.mem < insert_at + blk_mem]
    new_abs_all = [v for e in walk(nsc.stmts) if e.op in ABS_OPS for k, v, o in e.args if k == 'skip']
    new_abs_block = [v for e in walk(block_stmts) if e.op in ABS_OPS for k, v, o in e.args if k == 'skip']
    expect = sorted([shift(v) for v in old_abs] + new_abs_block)
    assert sorted(new_abs_all) == expect, 'absolute offsets not remapped as expected'
    # SwitchValue case offsets point at expressions inside the switch, so only these are checked
    stmt_targets = [v for e in walk(nsc.stmts) if e.op in ('Jump', 'JumpIfNot', 'PushExecutionFlow',
                                                           'SkipOffsetConst') for k, v, o in e.args if k == 'skip']
    for v in stmt_targets:
        assert v in starts or v == r['bc_size'], ('target not on a statement', v)
    if entry_map:
        old_e = [v for o, v in entry_fields(old_pk, osc, ubergraph_index)]
        new_e = [v for o, v in entry_fields(new_pk, nsc, ubergraph_index)]
        assert new_e == [entry_map(v) for v in old_e], (old_e, new_e)
    return nsc
