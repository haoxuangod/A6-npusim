"""Prepare one dav_9201 STARS AIV case offline; never launch or configure a model."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import sys


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def extract_elf(data, entry_name):
    """Only the complete, zero-linked, single .text image is supported."""
    def span(offset, size):
        require(0 <= offset <= len(data) and 0 <= size <= len(data) - offset,
                'ELF truncated or out-of-bounds range')
        return data[offset:offset + size]

    def unpack(fmt, offset):
        return struct.unpack(fmt, span(offset, struct.calcsize(fmt)))

    def string(table, offset):
        require(0 <= offset < len(table) and b'\0' in table[offset:], 'ELF invalid string offset')
        return table[offset:table.index(b'\0', offset)].decode('utf-8')

    require(span(0, 7) == b'\x7fELF\x02\x01\x01', 'ELF64 little-endian version 1 required')
    kind, machine, version, entry, phoff, shoff, flags, ehsize, phsize, phnum, shsize, shnum, shstr = unpack(
        '<HHIQQQIHHHHHH', 16)
    require(kind == 2, 'ELF must be static ET_EXEC; link ET_REL with the original toolchain first')
    require(machine == 0x1029 and version == 1, 'ELF machine must be CCE 0x1029, version 1')
    require(ehsize == 64 and phsize == 56 and shsize == 64 and 0 < phnum < 0xffff
            and 0 < shstr < shnum < 0xff00, 'ELF unsupported header/table layout')
    span(phoff, phnum * phsize)
    span(shoff, shnum * shsize)
    programs = [unpack('<IIQQQQQQ', phoff + i * phsize) for i in range(phnum)]
    loads = [p for p in programs if p[0] == 1]
    require(len(loads) == 1, 'ELF requires exactly one PT_LOAD')
    for p in programs:
        span(p[2], p[5])
        require(p[0] == 1 or (p[0] == 0x6474e551 and p[5] == p[6] == 0),
                'ELF unsupported program header (dynamic/interpreter/extra mapping)')
    _, permissions, offset, vaddr, paddr, filesz, memsz, alignment = loads[0]
    require(permissions == 5 and vaddr == paddr == 0 and filesz == memsz > 0,
            'ELF requires RX zero-linked text without BSS; complex images need original loader')
    image = span(offset, filesz)
    sections = [unpack('<IIQQQQIIQQ', shoff + i * shsize) for i in range(shnum)]
    require(sections[0] == (0,) * 10, 'ELF extended/null section unsupported')
    for s in sections:
        require(s[1] not in (4, 6, 9, 11, 19), 'ELF relocation/dynamic section unsupported')
        if s[1] != 8:
            span(s[4], s[5])
        require(s[6] < shnum, 'ELF section link out of bounds')
    require(sections[shstr][1] == 3, 'ELF missing section-name string table')
    names = span(sections[shstr][4], sections[shstr][5])
    section_names = [string(names, s[0]) for s in sections]
    allocated = [i for i, s in enumerate(sections) if s[2] & 2]
    require(len(allocated) == 1, 'ELF extra/missing allocated section')
    text_index = allocated[0]
    text = sections[text_index]
    require(section_names[text_index] == '.text' and text[1:6] == (1, 6, 0, offset, filesz),
            'ELF .text must exactly cover PT_LOAD; no omitted allocated bytes')
    symbols = []
    for s in sections:
        if s[1] != 2:
            continue
        require(s[9] == 24 and s[5] % 24 == 0 and sections[s[6]][1] == 3,
                'ELF invalid symbol table')
        strings = span(sections[s[6]][4], sections[s[6]][5])
        for pos in range(s[4], s[4] + s[5], 24):
            name, info, other, index, value, size = unpack('<IBBHQQ', pos)
            name = string(strings, name)
            require(not (index == 0 and info >> 4 in (1, 2)) and index != 0xfff2,
                    'ELF unresolved/COMMON symbol: ' + name)
            require(index < shnum or index == 0xfff1, 'ELF unsupported symbol section index')
            if name == entry_name:
                symbols.append((info, index, value, size))
    require(len(symbols) == 1, 'ELF entry symbol missing or ambiguous')
    info, index, value, size = symbols[0]
    require(info & 15 == 2 and index == text_index and value == entry
            and entry % 4 == 0 and 0 <= entry < filesz and 0 < size <= filesz - entry,
            'ELF entry/header/function range mismatch')
    args = [s for s, name in zip(sections, section_names) if name == '__CCE_KernelArgSize']
    require(len(args) == 1 and args[0][5] == 4 and args[0][1] != 8,
            'ELF requires one 4-byte __CCE_KernelArgSize; unknown ABI is not inferred')
    arg_size = unpack('<I', args[0][4])[0]
    require(0 < arg_size <= 64 * 8 and arg_size % 8 == 0, 'unsupported ptr64 argument size')
    return image, dict(entry_symbol=entry_name, entry_offset=entry, kernel_arg_size=arg_size,
                       image_bytes=filesz, image_sha256=sha(image), elf_sha256=sha(data),
                       machine=machine, flags=flags)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'duplicate JSON key: ' + key)
        result[key] = value
    return result


def reject_number(value):
    raise ValueError('float/nonfinite JSON number unsupported: ' + value)


def keys(value, expected, label):
    require(isinstance(value, dict) and set(value) == set(expected.split()),
            label + ': missing/unknown fields; use the native subset in camodel-case-json.md')


def uint(value, label, limit=0xffffffff):
    require(type(value) is int and 0 <= value <= limit, label + ': unsigned integer required')
    return value


def address(value):
    require(type(value) is str and re.fullmatch(r'(0x[0-9a-fA-F]+|[0-9]+)', value),
            'address/size must be a decimal or 0x hexadecimal string')
    number = int(value, 16 if value.startswith('0x') else 10)
    require(number < 1 << 64, 'address/size overflows uint64')
    return number


def interval(base, size):
    # Current native SQE carries 32 low + 16 high address bits.
    require(size > 0 and base + size <= 1 << 48, 'empty/overflowing 48-bit native address region')
    return base, base + size


def region(text):
    parts = text.split(':')
    require(len(parts) == 2, 'region must be BASE:BYTES')
    return interval(address(parts[0]), address(parts[1]))


def contains(outer, inner):
    return outer[0] <= inner[0] < inner[1] <= outer[1]


def no_links(path):
    path = path.absolute()
    require('..' not in path.parts, 'parent traversal is not supported')
    for item in (path, *path.parents):
        require(not item.is_symlink() and not (hasattr(item, 'is_junction') and item.is_junction()),
                'symlink/junction path refused: ' + str(item))
    return path


def relative_name(name):
    require(type(name) is str and name and all(
        re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', part) and not part.endswith('.')
        for part in name.split('/')), 'unsafe relative filename')
    return name


def prepare(args):
    output = no_links(args.output_dir)
    require(output.name == 'case', 'output-dir must be a new directory named case inside the run directory')
    require(not output.exists(), 'output directory already exists; never overwrite an attempt')
    require(output.parent.is_dir(), 'output parent must already exist')
    require(args.abi == 'ptr64' and args.code_position_independent and args.layout_source.strip(),
            'explicit ptr64 ABI, position-independent code and layout source are required')
    sources = []

    def read(path):
        path = no_links(path)
        require(path.is_file(), 'missing input file: ' + str(path))
        data = path.read_bytes()
        sources.append(dict(path=str(path), bytes=len(data), sha256=sha(data)))
        return data

    elf = read(args.elf)
    image, elf_info = extract_elf(elf, args.entry)
    task = json.loads(read(args.task), object_pairs_hook=unique_object,
                      parse_float=reject_number, parse_constant=reject_number)
    queue = json.loads(read(args.queue), object_pairs_hook=unique_object,
                       parse_float=reject_number, parse_constant=reject_number)
    fixed = dict(sqe_type='AIV', block_dim=1, mix=0, schem=0, ratio=0,
                 group_dim=1, group_slice=1, loose=1)
    prefetch = ('aic_icache_prefetch_cnt', 'aiv_icache_prefetch_cnt',
                'aic_dcache_prefetch_cnt', 'aiv_dcache_prefetch_cnt')
    keys(task, ' '.join(fixed) + ' ' + ' '.join(prefetch) +
         ' stack_phy_base hbm_para_addr input_para_array ast_output_array BIN', 'task')
    for key, value in fixed.items():
        require(type(task[key]) is type(value) and task[key] == value,
                key + ': unsupported single-block nonmix AIV setting')
    for key in prefetch:
        uint(task[key], key)
    keys(queue, 'name sq_ns_swap_buffer_addr cq_base_addr sq_base_addr sq', 'queue')
    relative_name(queue['name'])
    require(isinstance(queue['sq'], list) and len(queue['sq']) == 1, 'one SQ required')
    keys(queue['sq'][0], 'name id', 'SQ')
    require(uint(queue['sq'][0]['id'], 'SQ id') == 0, 'only SQ id 0 supported')
    stem = relative_name(queue['sq'][0]['name'])
    require('/' not in stem and stem != 'op_top', 'SQ name must be a simple nonreserved stem')
    gm, reserved_queue = region(args.gm_region), region(args.queue_region)
    queue_points = [address(queue[k]) for k in ('sq_ns_swap_buffer_addr', 'sq_base_addr', 'cq_base_addr')]
    require(len(set(queue_points)) == 3 and all(
        p % 64 == 0 and contains(reserved_queue, interval(p, 64)) for p in queue_points),
        'queue addresses must be distinct, 64-byte aligned and inside queue-region')
    keys(task['BIN'], 'addr name offset', 'BIN')
    relative_name(task['BIN']['name'])
    address(task['BIN']['offset'])  # Explicitly replaced by ELF entry offset, not silently consumed.
    code, parameter, stack = [address(v) for v in
                              (task['BIN']['addr'], task['hbm_para_addr'], task['stack_phy_base'])]
    require(code % 64 == parameter % 64 == stack % 64 == 0, 'code/parameter/stack need 64-byte alignment')
    regions = [('queue', reserved_queue), ('stack', interval(stack, address(args.stack_bytes))),
               ('code', interval(code, len(image))),
               ('parameters', interval(parameter, elf_info['kernel_arg_size']))]
    inputs = task['input_para_array']
    require(isinstance(inputs, list) and 0 < len(inputs) <= 64, 'need 1..64 pointer inputs')
    slots = {}
    files = {'payload/kernel.bin': image}
    for item in inputs:
        keys(item, 'addr name para_offset sub', 'input_para_array')
        slot = uint(item['para_offset'], 'para_offset', 63)
        require(uint(item['sub'], 'sub') == 0 and slot not in slots, 'duplicate slot or unsupported sub')
        base = address(item['addr'])
        name = relative_name(item['name'])
        data = read(args.task.absolute().parent / name)
        require(0 < len(data) <= 0x7fffffff, 'input must be nonempty and fit current read_bin size')
        slots[slot] = base
        regions.append(('input-' + str(slot), interval(base, len(data))))
        item['name'] = f'inputs/{slot}.bin'
        files['payload/' + item['name']] = data
    require(sorted(slots) == list(range(len(inputs))) and len(inputs) * 8 == elf_info['kernel_arg_size'],
            'ptr64 slots must be contiguous and match __CCE_KernelArgSize; types come from host ABI')
    for i, (name, bounds) in enumerate(regions):
        require(contains(gm, bounds), name + ' outside declared GM region')
        for other, previous in regions[:i]:
            require(bounds[1] <= previous[0] or previous[1] <= bounds[0],
                    'overlap: ' + name + ' / ' + other)
    outputs = task['ast_output_array']
    require(isinstance(outputs, list) and outputs, 'ast_output_array must declare original readbacks')
    names = set()
    for item in outputs:
        keys(item, 'addr name size', 'ast_output_array')
        name = relative_name(item['name'])
        require(name.startswith('readback/') and name.count('/') == 1 and name.casefold() not in names,
                'readback must have a unique readback/<filename> path')
        names.add(name.casefold())
        bounds = interval(address(item['addr']), address(item['size']))
        require(any(contains(r, bounds) for n, r in regions if n not in ('queue', 'stack')),
                'readback outside initialized input/code/parameter range')
    task['BIN']['name'] = 'kernel.bin'
    task['BIN']['offset'] = hex(elf_info['entry_offset'])

    def encoded(value):
        return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')

    files.update({'top.json': encoded({'chip0': {'die0': {
        'case_path': './case/payload/', 'sq_file': 'op_top.json'}}}),
        'payload/op_top.json': encoded(queue),
        f'payload/{stem}_sq.json': encoded({'name': stem + '_sq', 'tasks': [
            {'id': 0, 'name': stem, 'sqe_type': 'AIV'}]}),
        f'payload/{stem}_task.json': encoded(task)})
    receipt = dict(model_started=False, abi=args.abi, code_position_independent=True,
                   layout_source=args.layout_source, gm_region=list(gm), sources=sources, elf=elf_info,
                   parameter_bytes_hex=b''.join(struct.pack('<Q', slots[i]) for i in sorted(slots)).hex(),
                   regions=[dict(name=n, start=r[0], end_exclusive=r[1]) for n, r in regions],
                   generated={name: dict(bytes=len(data), sha256=sha(data)) for name, data in files.items()},
                   helper_sha256=sha(Path(__file__).read_bytes()))
    # Validate everything before mkdir; never follow an existing case or payload tree.
    output.mkdir(mode=0o700, exist_ok=False)
    (output / 'payload/inputs').mkdir(parents=True)
    (output / 'payload/readback').mkdir()
    for name, data in files.items():
        with (output / name).open('xb') as handle:
            handle.write(data)
    (output / 'preparation.json').write_bytes(encoded(receipt))  # Success marker, written last.
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('elf', 'task', 'queue', 'output-dir'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('entry', 'abi', 'gm-region', 'queue-region', 'stack-bytes', 'layout-source'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--code-position-independent', action='store_true',
                        help='assert the original compiler/host permits relocating this text image')
    try:
        receipt = prepare(parser.parse_args())
    except (OSError, ValueError, TypeError, KeyError, struct.error) as error:
        print('prepare: ' + str(error), file=sys.stderr)
        return 2
    print(json.dumps(receipt, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
