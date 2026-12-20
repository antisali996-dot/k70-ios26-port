#!/usr/bin/env python3
"""Offline 23G90 AMFI 4 KiB stack-check compatibility patch for an existing built kernel.

Companion to fixtures/fileset-23G90-symbols.json `sites` (donor GOT slot
0xfffffe0007fa5418 -> native _unixnu_kernel_stack_shift). On 23G90 that single
GOT slot also feeds a second AMFI reader at donor 0xfffffe0008f05da4 which rounds
the vnode_check_signature allocation length before kmem_free. Global rebinding
must not turn that 4 KiB rounding into 32 KiB rounding, so this script changes
only that second reader from `ldr w9, [x10]` to `mov w9, #12` (exact original
PAGE_SHIFT_CONST=12 value). The stack-check reader is unchanged and now reads
_unixnu_kernel_stack_shift (15) through its GOT slot.

The emitted kernel is expected to have the reviewed fixture site already bound
by the prelinker; --require-site-rebound enforces that and never rewrites the
slot. The default legacy mode can also rebind an earlier artifact slot from
_PAGE_SHIFT_CONST to _unixnu_kernel_stack_shift, producing the same target the
reviewed site emits in a fresh prelink.
"""
import argparse
import hashlib
import json
import re
import struct
from pathlib import Path

DONOR_SHA = 'a17cd978b8c20c5a1099d2bbd5a142e5cbc80f36fc85a6676d4b7fa9ea7d6165'
DONOR_ENTRY = 'com.apple.kernel'
DONOR_SLOT = 0xfffffe0007fa5418
DONOR_FREE_READER = 0xfffffe0008f05da4
EXPECTED_LDR = bytes.fromhex('490140b9')   # ldr w9, [x10]
PATCHED_MOV = bytes.fromhex('89018052')    # mov w9, #0xc (movz w9,#12)

# Format-8 kernel cache chained fixup fields (kc_image.py fmt 8,
# fileset_emit.chain_word/decode): bit 63 auth, bits 51..62 next step,
# bits 30..31 level (0), bits 0..29 target offset. Other bits are preserved.
TARGET_MASK = 0x3fffffff
LEVEL_SHIFT = 30
LEVEL_MASK = 0x3
STEP_SHIFT = 51
STEP_MASK = 0xfff
AUTH_BIT = 1 << 63


def fail(message):
    raise SystemExit('patch-amfi-23g90-split: ' + message)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def parse_hex(value, label):
    if isinstance(value, bool):
        fail(f'{label} is not a hex value')
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value, 16)
        except ValueError:
            pass
    fail(f'{label} is not a hex value: {value!r}')


class MachO:
    def __init__(self, data):
        if len(data) < 32:
            raise ValueError('truncated Mach-O header')
        magic, cputype, cpusubtype, filetype, ncmds, sizeofcmds, flags, _ = struct.unpack_from(
            '<IiiIIIII', data, 0)
        if magic != 0xfeedfacf or cputype != 0x0100000c:
            raise ValueError('not a 64-bit arm64 Mach-O')
        if filetype != 12:
            raise ValueError(f'unexpected Mach-O filetype {filetype}, expected MH_FILESET (12)')
        self.segments = []
        offset = 32
        for _ in range(ncmds):
            cmd, cmdsize = struct.unpack_from('<II', data, offset)
            if cmdsize < 8:
                raise ValueError('invalid load command size')
            if cmd == 0x19:
                name, va, size, fileoff, filesize = struct.unpack_from('<16sQQQQ', data, offset + 8)
                name = name.rstrip(b'\0').decode('ascii')
                self.segments.append({
                    'name': name, 'va': va, 'size': size,
                    'fileoff': fileoff, 'filesize': filesize,
                })
            offset += cmdsize
        bases = [s['va'] for s in self.segments if s['fileoff'] == 0 and s['filesize']]
        if len(bases) != 1:
            raise ValueError(f'expected one header segment, got {len(bases)}')
        self.base = bases[0]

    def offset(self, va, length):
        hits = [s for s in self.segments
                if s['va'] <= va and va + length <= s['va'] + s['filesize']]
        if len(hits) != 1:
            raise ValueError(f'VA {va:#x} not in a unique mapped segment')
        s = hits[0]
        return s['fileoff'] + (va - s['va'])


def parse_nm(path):
    result = {}
    for line in Path(path).read_text(encoding='utf-8', errors='replace').splitlines():
        m = re.match(r'^\s*([0-9a-fA-F]+)\s+\S+\s+(\S+)\s*$', line)
        if m:
            result.setdefault(m.group(2), []).append(int(m.group(1), 16))
    return result


def unique_nm_symbol(nm, name):
    hits = nm.get(name, [])
    if len(hits) != 1:
        fail(f'native nm must contain exactly one {name}, found {len(hits)}')
    return hits[0]


def translate(layout, native_addr):
    hits = []
    for name, rec in layout.items():
        if not isinstance(rec, dict):
            raise ValueError(f'layout entry {name} is not an object')
        old = parse_hex(rec.get('old'), f'segment_layout.{name}.old')
        new = parse_hex(rec.get('new'), f'segment_layout.{name}.new')
        size = parse_hex(rec.get('size'), f'segment_layout.{name}.size')
        if size and old <= native_addr < old + size:
            hits.append((name, new + (native_addr - old)))
    if len(hits) != 1:
        raise ValueError(f'native address {native_addr:#x} has {len(hits)} layout hits: {hits}')
    return hits[0]


def validate_report(report, mo, original):
    if not isinstance(report, dict):
        fail('kernel.json is not a JSON object')
    if report.get('format') != 'MH_FILESET':
        fail(f"kernel.json format is {report.get('format')!r}, expected 'MH_FILESET'")
    inputs = report.get('inputs')
    if not isinstance(inputs, dict):
        fail('kernel.json inputs is missing or not an object')
    if inputs.get('kernelcache_sha256') != DONOR_SHA:
        fail('kernel.json donor kernelcache_sha256 is not the reviewed 23G90 pin')
    if inputs.get('entry') != DONOR_ENTRY:
        fail(f"kernel.json entry is {inputs.get('entry')!r}, expected {DONOR_ENTRY!r}")
    if report.get('mapping_complete') is not True:
        fail('kernel.json mapping_complete is not true')
    if report.get('missing') != {}:
        fail('kernel.json missing is not empty')
    if report.get('stubbed') != {}:
        fail('kernel.json stubbed is not empty')
    if report.get('allow_missing') is not False:
        fail('kernel.json allow_missing is not false')
    old_sha = sha256_bytes(original)
    if report.get('candidate_sha256') != old_sha:
        fail('kernel.json candidate_sha256 does not match the input kernel bytes')
    candidate_bytes = report.get('candidate_bytes')
    if not isinstance(candidate_bytes, int) or isinstance(candidate_bytes, bool):
        fail('kernel.json candidate_bytes is not an integer')
    if candidate_bytes != len(original):
        fail('kernel.json candidate_bytes does not match the input kernel length')
    if parse_hex(report.get('collection_base'), 'collection_base') != mo.base:
        fail('Mach-O base does not match kernel.json collection_base')
    slide = parse_hex(report.get('collection_slide'), 'collection_slide')
    statistics = report.get('statistics')
    if not isinstance(statistics, dict):
        fail('kernel.json statistics is missing or not an object')
    layout = statistics.get('segment_layout')
    if not isinstance(layout, dict) or not layout:
        fail('kernel.json segment_layout is missing or empty')
    return layout, slide, old_sha


def decode_format8_chain_word(raw, label):
    if raw & AUTH_BIT:
        fail(f'{label} has an authenticated chained fixup (bit 63 set); expected unauthenticated')
    level = (raw >> LEVEL_SHIFT) & LEVEL_MASK
    if level != 0:
        fail(f'{label} chained fixup level is {level}; only level 0 is supported')
    target_offset = raw & TARGET_MASK
    step = (raw >> STEP_SHIFT) & STEP_MASK
    return target_offset, step


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--kernel', type=Path, required=True)
    ap.add_argument('--kernel-json', type=Path, required=True)
    ap.add_argument('--native-nm', type=Path, required=True)
    ap.add_argument('--out-dir', type=Path, required=True)
    ap.add_argument('--require-site-rebound', action='store_true',
                    help='fail closed unless the emitted GOT slot already targets '
                         '_unixnu_kernel_stack_shift; never rewrite the slot')
    args = ap.parse_args()

    try:
        original = args.kernel.read_bytes()
    except OSError as exc:
        fail(f'cannot read kernel: {exc}')
    try:
        mo = MachO(original)
    except (ValueError, struct.error) as exc:
        fail(f'kernel is not a valid arm64 MH_FILESET Mach-O: {exc}')
    try:
        json_bytes = args.kernel_json.read_bytes()
        old_text = json_bytes.decode('utf-8')
        report = json.loads(old_text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        fail(f'cannot read kernel.json: {exc}')
    layout, slide, old_sha = validate_report(report, mo, original)

    try:
        nm = parse_nm(args.native_nm)
    except OSError as exc:
        fail(f'cannot read native nm: {exc}')
    stack_native = unique_nm_symbol(nm, '_unixnu_kernel_stack_shift')
    page_native = unique_nm_symbol(nm, '_PAGE_SHIFT_CONST')
    try:
        stack_seg, stack_va = translate(layout, stack_native)
        page_seg, page_va = translate(layout, page_native)
    except ValueError as exc:
        fail(f'native symbol translation failed: {exc}')
    if stack_va == page_va:
        fail('_unixnu_kernel_stack_shift and _PAGE_SHIFT_CONST resolve to the same address')

    slot_va = DONOR_SLOT + slide
    reader_va = DONOR_FREE_READER + slide
    try:
        slot_off = mo.offset(slot_va, 8)
    except ValueError as exc:
        fail(f'AMFI GOT slot {slot_va:#x}: {exc}')

    raw, = struct.unpack_from('<Q', original, slot_off)
    target_offset_before, step = decode_format8_chain_word(raw, 'AMFI GOT slot')
    target_before = mo.base + target_offset_before
    if target_before not in (page_va, stack_va):
        fail(f'AMFI GOT slot target {target_before:#x} is neither _PAGE_SHIFT_CONST '
             f'{page_va:#x} nor _unixnu_kernel_stack_shift {stack_va:#x}')

    if args.require_site_rebound:
        if target_before != stack_va:
            fail(f'--require-site-rebound: emitted GOT slot target {target_before:#x} '
                 f'is not _unixnu_kernel_stack_shift {stack_va:#x}')
        new_raw = raw
        target_action = 'already_unixnu_kernel_stack_shift'
    elif target_before == page_va:
        new_offset = stack_va - mo.base
        if not 0 <= new_offset <= TARGET_MASK:
            fail(f'_unixnu_kernel_stack_shift offset {new_offset:#x} does not fit '
                 'the format-8 target field')
        new_raw = (raw & ~TARGET_MASK) | new_offset
        target_action = 'rebound_to_unixnu_kernel_stack_shift'
    else:
        new_raw = raw
        target_action = 'already_unixnu_kernel_stack_shift'

    if (new_raw & ~TARGET_MASK) != (raw & ~TARGET_MASK):
        fail('internal error: GOT slot rewrite would change non-target bits')
    if ((new_raw >> STEP_SHIFT) & STEP_MASK) != step:
        fail('internal error: GOT slot rewrite would change step bits')
    target_offset_after = new_raw & TARGET_MASK
    target_after = mo.base + target_offset_after
    if target_after != stack_va:
        fail(f'GOT slot final target {target_after:#x} is not _unixnu_kernel_stack_shift {stack_va:#x}')

    data = bytearray(original)
    if new_raw != raw:
        struct.pack_into('<Q', data, slot_off, new_raw)

    try:
        reader_off = mo.offset(reader_va, 4)
    except ValueError as exc:
        fail(f'AMFI second reader {reader_va:#x}: {exc}')
    insn_before = bytes(data[reader_off:reader_off + 4])
    if len(insn_before) != 4:
        fail(f'AMFI second reader {reader_va:#x} is truncated')
    if insn_before == EXPECTED_LDR:
        data[reader_off:reader_off + 4] = PATCHED_MOV
        insn_action = 'ldr_to_mov12'
    elif insn_before == PATCHED_MOV:
        insn_action = 'already_mov12'
    else:
        fail(f'unexpected bytes at AMFI second reader {reader_va:#x}: {insn_before.hex()} '
             '(expected 490140b9 or 89018052)')
    insn_after = bytes(data[reader_off:reader_off + 4])
    if insn_after != PATCHED_MOV:
        fail('internal error: second reader is not mov w9,#12 after patching')

    new_bytes = bytes(data)
    if len(new_bytes) != len(original):
        fail('kernel length changed')
    changed = [i for i in range(len(original)) if original[i] != new_bytes[i]]
    allowed = set(range(slot_off, slot_off + 8)) | set(range(reader_off, reader_off + 4))
    outside = [i for i in changed if i not in allowed]
    if outside:
        fail(f'bytes changed outside the GOT slot and reader spans: '
             f'{[hex(i) for i in outside[:16]]}')
    if new_raw != raw and not any(slot_off <= i < slot_off + 8 for i in changed):
        fail('GOT slot rewrite changed no slot bytes')
    if insn_before != insn_after and not any(reader_off <= i < reader_off + 4 for i in changed):
        fail('reader instruction rewrite changed no reader bytes')

    new_sha = sha256_bytes(new_bytes)
    needle = f'"candidate_sha256": "{old_sha}"'
    if old_text.count(needle) != 1:
        fail(f'expected exactly one candidate_sha256 {old_sha} in kernel.json, '
             f'found {old_text.count(needle)}')
    new_text = old_text.replace(needle, f'"candidate_sha256": "{new_sha}"')
    try:
        new_report = json.loads(new_text)
    except json.JSONDecodeError as exc:
        fail(f'updated kernel.json does not parse: {exc}')
    if new_report.get('candidate_sha256') != new_sha:
        fail('updated kernel.json candidate_sha256 does not match the patched kernel')
    if new_report.get('candidate_bytes') != report.get('candidate_bytes'):
        fail('updated kernel.json candidate_bytes changed')
    if new_report.get('candidate_bytes') != len(new_bytes):
        fail('updated kernel.json candidate_bytes does not match the patched kernel length')
    if ({k: v for k, v in new_report.items() if k != 'candidate_sha256'} !=
            {k: v for k, v in report.items() if k != 'candidate_sha256'}):
        fail('updated kernel.json changed fields other than candidate_sha256')
    new_json_bytes = new_text.encode('utf-8')
    if len(new_json_bytes) != len(json_bytes):
        fail('kernel.json length changed')
    needle_bytes = needle.encode('utf-8')
    needle_pos = json_bytes.find(needle_bytes)
    token_start = needle_pos + len(b'"candidate_sha256": "')
    token_end = token_start + 64
    json_changed = [i for i in range(len(json_bytes)) if json_bytes[i] != new_json_bytes[i]]
    if any(i < token_start or i >= token_end for i in json_changed):
        fail('kernel.json bytes changed outside candidate_sha256')

    checks = {
        'donor_kernelcache_sha256_matches_23G90': True,
        'donor_entry_matches': True,
        'format_mh_fileset': True,
        'mapping_complete': True,
        'missing_empty': True,
        'stubbed_empty': True,
        'allow_missing_false': True,
        'candidate_sha256_matches_input_kernel': True,
        'candidate_bytes_matches_input_kernel': True,
        'collection_base_matches_macho_base': True,
        'native_nm_symbols_unique': True,
        'slot_unauthenticated_level0_format8': True,
        'slot_preserves_non_target_and_step_bits': True,
        'slot_target_verified': True,
        'reader_instruction_verified': True,
        'changed_offsets_only_in_slot_and_reader_spans': True,
        'kernel_length_unchanged': True,
        'kernel_json_only_candidate_sha256_changed': True,
        'candidate_bytes_unchanged': True,
    }
    evidence = {
        'ok': True,
        'purpose': '23G90 AMFI stack-check GOT site rebind with compensating vnode_check_signature free-length reader',
        'mode': 'require-site-rebound' if args.require_site_rebound else 'legacy',
        'donor_kernelcache_sha256': DONOR_SHA,
        'collection_slide': hex(slide),
        'collection_base': hex(mo.base),
        'got_slot': {
            'donor_va': hex(DONOR_SLOT),
            'final_va': hex(slot_va),
            'file_offset': hex(slot_off),
            'raw_before': hex(raw),
            'raw_after': hex(new_raw),
            'target_offset_before': hex(target_offset_before),
            'target_offset_after': hex(target_offset_after),
            'step': step,
            'target_before': hex(target_before),
            'target_after': hex(target_after),
            'action': target_action,
            'rewritten': new_raw != raw,
        },
        'native_symbols': {
            '_unixnu_kernel_stack_shift': {
                'nm': hex(stack_native), 'final': hex(stack_va), 'segment': stack_seg},
            '_PAGE_SHIFT_CONST': {
                'nm': hex(page_native), 'final': hex(page_va), 'segment': page_seg},
        },
        'free_reader': {
            'donor_va': hex(DONOR_FREE_READER),
            'final_va': hex(reader_va),
            'file_offset': hex(reader_off),
            'instruction_before': insn_before.hex(),
            'instruction_after': insn_after.hex(),
            'action': insn_action,
        },
        'candidate_sha256_before': old_sha,
        'candidate_sha256': new_sha,
        'kernel_sha256_before': old_sha,
        'kernel_sha256_after': new_sha,
        'candidate_bytes': len(new_bytes),
        'kernel_bytes': len(new_bytes),
        'changed_file_offsets': [hex(i) for i in changed],
        'checks': checks,
    }

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    out_kernel = out_dir / args.kernel.name
    out_json = out_dir / args.kernel_json.name
    out_kernel.write_bytes(new_bytes)
    out_json.write_bytes(new_json_bytes)
    (out_dir / 'kernel.patch-evidence.json').write_bytes(
        (json.dumps(evidence, indent=1) + '\n').encode('utf-8'))
    print(json.dumps(evidence, indent=1))


if __name__ == '__main__':
    main()
