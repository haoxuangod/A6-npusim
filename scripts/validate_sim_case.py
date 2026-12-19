"""Read-only dav_9201 STARS case format/reference checks; never launch a model."""
import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import sys


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'duplicate JSON key: ' + key)
        result[key] = value
    return result


def reject_number(value):
    raise ValueError('float/nonfinite JSON number unsupported: ' + value)


def load_json(data, label, native=False):
    try:
        return json.loads(data, object_pairs_hook=unique_object,
                          parse_float=Decimal if native else reject_number, parse_constant=reject_number)
    except (ValueError, UnicodeError) as error:
        raise ValueError(f'{label}: JSON: {error}') from error


def fields(value, required, optional, label, unchecked=None):
    require(isinstance(value, dict), label + ': object required')
    missing = set(required.split()) - value.keys()
    unknown = value.keys() - set((required + ' ' + optional).split())
    require(not missing and (unchecked is not None or not unknown),
            f'{label}: missing fields {sorted(missing)}; unknown fields {sorted(unknown)}')
    if unchecked is not None:
        for key in sorted(unknown):
            unchecked(label, key)


def uint(value, label, limit=0xffffffff):
    require(type(value) is int and 0 <= value <= limit, label + ': unsigned integer required')
    return value


def address(value, label='address/size'):
    require(type(value) is str and re.fullmatch(r'(0x[0-9a-fA-F]+|[0-9]+)', value),
            label + ': decimal or 0x hexadecimal string required')
    number = int(value, 16 if value.startswith('0x') else 10)
    require(number < 1 << 64, label + ': overflows uint64')
    return number


def no_links(path):
    path = path.absolute()
    require('..' not in path.parts, 'parent traversal is not supported')
    for item in (path, *path.parents):
        require(not item.is_symlink() and not (hasattr(item, 'is_junction') and item.is_junction()),
                'symlink/junction path refused: ' + str(item))
    return path


def relative_name(name, label='filename'):
    require(type(name) is str and name and all(
        re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', part) and not part.endswith('.')
        for part in name.split('/')), label + ': unsafe relative filename')
    return name


def entries(value, label, nonempty=False):
    require(isinstance(value, list) and (value or not nonempty), label + ': array required' +
            (' (nonempty)' if nonempty else ''))
    return value


def named_entries(value, label, task=False, unchecked=None):
    ids = set()
    for i, item in enumerate(entries(value, label, nonempty=True)):
        loc = f'{label}[{i}]'
        fields(item, 'name id' + (' sqe_type' if task else ''), '', loc, unchecked)
        relative_name(item['name'], loc + '.name')
        require('/' not in item['name'], loc + '.name: simple file stem required')
        ident = uint(item['id'], loc + '.id')
        require(ident not in ids, loc + '.id: duplicate id')
        ids.add(ident)
        if task:
            require(item['sqe_type'] in ('AIC', 'AIV'), loc + '.sqe_type: unknown task type')


def validate_queue(queue, label, unchecked=None):
    fields(queue, 'name sq_ns_swap_buffer_addr cq_base_addr sq_base_addr sq', '', label, unchecked)
    relative_name(queue['name'], label + '.name')
    for key in ('sq_ns_swap_buffer_addr', 'cq_base_addr', 'sq_base_addr'):
        address(queue[key], label + '.' + key)
    named_entries(queue['sq'], label + '.sq', unchecked=unchecked)


def validate_task(task, label, unchecked=None):
    counters = ('block_dim mix ratio group_dim group_slice loose aic_icache_prefetch_cnt '
                'aiv_icache_prefetch_cnt aic_dcache_prefetch_cnt aiv_dcache_prefetch_cnt')
    fields(task, counters + ' sqe_type stack_phy_base hbm_para_addr input_para_array BIN',
           'schem schm die_friendly pi_mix output_para_array ast_output_array', label, unchecked)
    require(task['sqe_type'] in ('AIC', 'AIV'), label + '.sqe_type: unknown task type')
    require('schem' in task or 'schm' in task, label + '.schem/schm: missing scheduling field')
    for key in (counters + ' schem schm die_friendly pi_mix').split():
        if key in task:
            uint(task[key], label + '.' + key)
    require(task['block_dim'] > 0, label + '.block_dim: positive block count required')
    for key in ('stack_phy_base', 'hbm_para_addr'):
        address(task[key], label + '.' + key)
    fields(task['BIN'], 'addr name', 'offset', label + '.BIN', unchecked)
    address(task['BIN']['addr'], label + '.BIN.addr')
    relative_name(task['BIN']['name'], label + '.BIN.name')
    if 'offset' in task['BIN']:
        address(task['BIN']['offset'], label + '.BIN.offset')
    for array in ('input_para_array', 'output_para_array', 'ast_output_array'):
        for i, item in enumerate(entries(task.get(array, []), label + '.' + array)):
            loc = f'{label}.{array}[{i}]'
            if array == 'ast_output_array':
                fields(item, 'addr name size', '', loc, unchecked)
                require(address(item['size'], loc + '.size') > 0, loc + '.size: positive size required')
            else:
                fields(item, 'addr para_offset', 'name sub para_type size', loc, unchecked)
                for key in ('para_offset', 'sub', 'para_type', 'size'):
                    if key in item:
                        uint(item[key], loc + '.' + key)
            address(item['addr'], loc + '.addr')
            if 'name' in item:
                relative_name(item['name'], loc + '.name')


def validate_case(case_dir: Path) -> dict:
    """Check the known native graph using the sim cwd (= case parent) path base."""
    root = no_links(Path(case_dir))
    require(root.name == 'case' and root.is_dir(), str(root) + ': expected existing case directory')
    report: dict = dict(case_dir=str(root), model_started=False, numerical_verified=False,
                  sq_count=0, task_count=0, tasks=[], input_files=[], bin_files=[],
                  readback_count=0, readbacks=[], json_files=[], unchecked_fields=[],
                  validation_scope='covered_fields_and_references_only')

    def unchecked(label, key):
        file = max((f for f in report['json_files'] if label == f or label.startswith(f + '.')), key=len)
        report['unchecked_fields'].append(dict(file=file, field=(label[len(file):] + '.' + key).lstrip('.'),
                                               status='not_validated'))

    def reference(base, name, loc, kind='file'):
        try:
            relative_name(name, loc)
            path = no_links(base / name)
            require(path.is_relative_to(root), loc + ': reference outside case')
            if kind == 'file':
                require(path.is_file(), loc + ': missing file: ' + str(path))
            elif kind == 'directory':
                require(path.is_dir(), loc + ': missing directory: ' + str(path))
            return path
        except (OSError, ValueError) as error:
            raise ValueError(f'{loc}: {error}') from error

    def read(path):
        loc = path.relative_to(root).as_posix()
        try:
            data = path.read_bytes()
        except OSError as error:
            raise ValueError(f'{loc}: {error}') from error
        report['json_files'].append(loc)
        return load_json(data, loc, native=True)

    def file_info(path):
        return dict(path=path.relative_to(root).as_posix(), bytes=path.stat().st_size,
                    sha256=hashlib.sha256(path.read_bytes()).hexdigest())

    top = read(reference(root, 'top.json', 'top.json'))
    require(isinstance(top, dict) and top, 'top.json: nonempty chip object required')
    chips = [key for key in top if re.fullmatch(r'chip[0-9]+', key)]
    require(chips, 'top.json: at least one chipN required')
    fields(top, ' '.join(chips), '', 'top.json', unchecked)
    for chip in chips:
        dies = top[chip]
        require(isinstance(dies, dict) and dies, f'top.json.{chip}: nonempty die object required')
        die_names = [key for key in dies if re.fullmatch(r'die[0-9]+', key)]
        require(die_names, f'top.json.{chip}: at least one dieN required')
        fields(dies, ' '.join(die_names), '', 'top.json.' + chip, unchecked)
        for die in die_names:
            description = dies[die]
            loc = f'top.json.{chip}.{die}'
            fields(description, 'case_path sq_file', '', loc, unchecked)
            case_path = description['case_path']
            require(type(case_path) is str, loc + '.case_path: string required')
            # The native loader resolves case_path from cwd, NOT from top.json.
            if case_path.startswith('./'):
                case_path = case_path[2:]
            payload = reference(root.parent, case_path.rstrip('/'), loc + '.case_path', 'directory')
            queue_path = reference(payload, description['sq_file'], loc + '.sq_file')
            queue_label = queue_path.relative_to(root).as_posix()
            queue = read(queue_path)
            validate_queue(queue, queue_label, unchecked)
            for i, sq in enumerate(queue['sq']):
                sq_path = reference(payload, sq['name'] + '_sq.json', f'{queue_label}.sq[{i}].name')
                sq_label = sq_path.relative_to(root).as_posix()
                sequence = read(sq_path)
                fields(sequence, 'name tasks', '', sq_label, unchecked)
                relative_name(sequence['name'], sq_label + '.name')
                named_entries(sequence['tasks'], sq_label + '.tasks', task=True, unchecked=unchecked)
                report['sq_count'] += 1
                for j, item in enumerate(sequence['tasks']):
                    task_path = reference(payload, item['name'] + '_task.json', f'{sq_label}.tasks[{j}].name')
                    task_label = task_path.relative_to(root).as_posix()
                    task = read(task_path)
                    validate_task(task, task_label, unchecked)
                    require(task['sqe_type'] == item['sqe_type'],
                            f'{sq_label}.tasks[{j}].sqe_type: mismatch with {task_label}.sqe_type')
                    binary = reference(payload, task['BIN']['name'], task_label + '.BIN.name')
                    require(binary.stat().st_size > 0, task_label + '.BIN.name: empty binary')
                    if 'offset' in task['BIN']:
                        require(address(task['BIN']['offset']) < binary.stat().st_size,
                                task_label + '.BIN.offset: outside binary')
                    report['bin_files'].append(file_info(binary))
                    for array in ('input_para_array', 'output_para_array', 'ast_output_array'):
                        for n, parameter in enumerate(task.get(array, [])):
                            if 'name' not in parameter:
                                continue
                            field = f'{task_label}.{array}[{n}].name'
                            if array == 'ast_output_array':
                                output = reference(payload, parameter['name'], field, 'output')
                                report['readbacks'].append(output.relative_to(root).as_posix())
                                report['readback_count'] += 1
                            else:
                                report['input_files'].append(file_info(reference(payload, parameter['name'], field)))
                    report['tasks'].append(dict(chip=chip, die=die, sq_id=sq['id'], sq_name=sq['name'],
                                                task_id=item['id'], name=item['name'], file=task_label,
                                                sqe_type=task['sqe_type'], block_dim=task['block_dim']))
    report['task_count'] = len(report['tasks'])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case-dir', type=Path, required=True)
    try:
        report = validate_case(parser.parse_args().case_dir)
    except (OSError, ValueError, TypeError) as error:
        print('validate: ' + str(error), file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
