"""Offline synthetic ELF/native-JSON tests; never import or start a model."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / 'scripts/prepare_camodel_case.py'


def synthetic_elf(arg_count=3, image_size=92, entry=4):
    """An isolated ELF64 fixture, not executable device instructions."""
    names = b'\0.text\0__CCE_KernelArgSize\0.symtab\0.strtab\0.shstrtab\0'
    strings = b'\0test_entry\0'
    image = bytes(range(image_size))
    data = bytearray(120)
    text_offset = len(data)
    data.extend(image)
    arg_offset = len(data)
    data.extend(struct.pack('<I', arg_count * 8))
    sym_offset = len(data)
    data.extend(bytes(24))
    data.extend(struct.pack('<IBBHQQ', 1, 0x12, 0, 1, entry, image_size - entry))
    string_offset = len(data)
    data.extend(strings)
    names_offset = len(data)
    data.extend(names)
    shoff = len(data)
    sections = [(0,) * 10,
                (names.index(b'.text'), 1, 6, 0, text_offset, len(image), 0, 0, 4, 0),
                (names.index(b'__CCE'), 7, 0, 0, arg_offset, 4, 0, 0, 4, 0),
                (names.index(b'.symtab'), 2, 0, 0, sym_offset, 48, 4, 1, 8, 24),
                (names.index(b'.strtab'), 3, 0, 0, string_offset, len(strings), 0, 0, 1, 0),
                (names.index(b'.shstrtab'), 3, 0, 0, names_offset, len(names), 0, 0, 1, 0)]
    for section in sections:
        data.extend(struct.pack('<IIQQQQIIQQ', *section))
    data[:16] = b'\x7fELF\x02\x01\x01' + bytes(9)
    struct.pack_into('<HHIQQQIHHHHHH', data, 16,
                     2, 0x1029, 1, entry, 64, shoff, 0xa50000, 64, 56, 1, 64, 6, 5)
    struct.pack_into('<IIQQQQQQ', data, 64, 1, 5, text_offset, 0, 0,
                     len(image), len(image), 4)
    return data, image


class CasePreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.elf, self.image = synthetic_elf()
        self.elf_path = self.root / 'linked.o'
        self.elf_path.write_bytes(self.elf)
        self.task = {
            'sqe_type': 'AIV', 'block_dim': 1, 'mix': 0,
            'stack_phy_base': '0x9000200000', 'hbm_para_addr': '0x9000400000',
            'schem': 0, 'ratio': 0, 'aic_icache_prefetch_cnt': 0,
            'aiv_icache_prefetch_cnt': 32, 'aic_dcache_prefetch_cnt': 1,
            'aiv_dcache_prefetch_cnt': 1, 'group_dim': 1, 'group_slice': 1, 'loose': 1,
            'BIN': {'addr': '0x9000300000', 'name': 'unused.bin', 'offset': '0x0'},
            'input_para_array': [], 'ast_output_array': []}
        for slot in range(3):
            name = f'input-{slot}.bin'
            (self.root / name).write_bytes(bytes([slot + 1]) * (12 + slot))
            addr = hex(0x9000500000 + slot * 0x1000)
            self.task['input_para_array'].append(
                dict(addr=addr, name=name, para_offset=slot, sub=0))
            self.task['ast_output_array'].append(
                dict(addr=addr, name=f'readback/result-{slot}.bin', size=hex(12 + slot)))
        self.queue = dict(name='sq_top', sq_ns_swap_buffer_addr='0x9000000040',
                          cq_base_addr='0x9000010a00', sq_base_addr='0x9000000600',
                          sq=[dict(name='op', id=0)])
        self.output = self.root / 'case'

    def run_helper(self, *extra):
        (self.root / 'task.json').write_text(json.dumps(self.task), encoding='utf-8')
        (self.root / 'queue.json').write_text(json.dumps(self.queue), encoding='utf-8')
        command = [sys.executable, '-B', str(HELPER), '--elf', str(self.elf_path),
                   '--entry', 'test_entry', '--task', str(self.root / 'task.json'),
                   '--queue', str(self.root / 'queue.json'), '--output-dir', str(self.output),
                   '--abi', 'ptr64', '--code-position-independent',
                   '--gm-region', '0x9000000000:0x10000000',
                   '--queue-region', '0x9000000000:0x20000', '--stack-bytes', '0x10000',
                   '--layout-source', 'synthetic host contract', *extra]
        return subprocess.run(command, cwd=self.root, capture_output=True, text=True)

    def test_cli_extracts_image_native_case_and_preserves_sources(self):
        before = {p.name: p.read_bytes() for p in self.root.iterdir() if p.is_file()}
        result = self.run_helper()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = self.output / 'payload'
        self.assertEqual((payload / 'kernel.bin').read_bytes(), self.image)
        top = json.loads((self.output / 'top.json').read_text())
        self.assertEqual(top, {'chip0': {'die0': {'case_path': './case/payload/',
                                                'sq_file': 'op_top.json'}}})
        task = json.loads((payload / 'op_task.json').read_text())
        self.assertEqual(task['BIN'], dict(addr='0x9000300000', name='kernel.bin', offset='0x4'))
        self.assertEqual(json.loads((payload / 'op_top.json').read_text()), self.queue)
        self.assertEqual(json.loads((payload / 'op_sq.json').read_text())['tasks'],
                         [dict(id=0, name='op', sqe_type='AIV')])
        for slot, item in enumerate(task['input_para_array']):
            self.assertEqual((payload / item['name']).read_bytes(), before[f'input-{slot}.bin'])
        self.assertTrue((payload / 'readback').is_dir())
        self.assertFalse(list((payload / 'readback').iterdir()))
        receipt = json.loads((self.output / 'preparation.json').read_text())
        self.assertFalse(receipt['model_started'])
        self.assertEqual(receipt['parameter_bytes_hex'],
                         struct.pack('<QQQ', 0x9000500000, 0x9000501000, 0x9000502000).hex())
        self.assertEqual(receipt['elf']['image_sha256'], hashlib.sha256(self.image).hexdigest())
        for name, data in before.items():
            self.assertEqual((self.root / name).read_bytes(), data)

    def assert_rejected(self, *extra):
        result = self.run_helper(*extra)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('prepare:', result.stderr)
        self.assertFalse(self.output.exists())

    def test_rejects_elf_type_machine_encoding_and_truncation(self):
        mutations = [(16, '<H', 1), (18, '<H', 62), (4, '<B', 1),
                     (5, '<B', 2), (40, '<Q', len(self.elf) + 1)]
        for offset, fmt, value in mutations:
            with self.subTest(offset=offset):
                data = bytearray(self.elf)
                struct.pack_into(fmt, data, offset, value)
                self.elf_path.write_bytes(data)
                self.assert_rejected()
        for length in (0, 12, 63, len(self.elf) - 1):
            with self.subTest(truncated=length):
                self.elf_path.write_bytes(self.elf[:length])
                self.assert_rejected()

    def test_rejects_relocations_dynamic_and_extra_allocated_section(self):
        shoff = struct.unpack_from('<Q', self.elf, 40)[0]
        for field, fmt, value in ((4, '<I', 4), (4, '<I', 9), (4, '<I', 6),
                                  (8, '<Q', 2)):
            with self.subTest(value=value, field=field):
                data = bytearray(self.elf)
                struct.pack_into(fmt, data, shoff + 2 * 64 + field, value)
                self.elf_path.write_bytes(data)
                self.assert_rejected()

    def test_rejects_bss_load_overrun_and_nonzero_link_address(self):
        for field, value in ((32, len(self.elf) + 1), (40, len(self.image) + 4), (16, 0x1000)):
            with self.subTest(field=field):
                data = bytearray(self.elf)
                struct.pack_into('<Q', data, 64 + field, value)
                self.elf_path.write_bytes(data)
                self.assert_rejected()

    def test_rejects_undefined_or_wrong_entry(self):
        shoff = struct.unpack_from('<Q', self.elf, 40)[0]
        symoff = struct.unpack_from('<Q', self.elf, shoff + 3 * 64 + 24)[0]
        data = bytearray(self.elf)
        struct.pack_into('<H', data, symoff + 24 + 6, 0)
        self.elf_path.write_bytes(data)
        self.assert_rejected()
        self.elf_path.write_bytes(self.elf)
        self.assert_rejected('--entry', 'missing')
        data = bytearray(self.elf)
        struct.pack_into('<Q', data, 24, 8)
        self.elf_path.write_bytes(data)
        self.assert_rejected()

    def test_rejects_slot_gap_duplicate_sub_and_abi_size_mismatch(self):
        for key, value in (('para_offset', 3), ('para_offset', 0), ('sub', 1),
                           ('para_offset', True), ('para_offset', 1.0)):
            with self.subTest(key=key, value=value):
                self.task['input_para_array'][1][key] = value
                self.assert_rejected()
                self.task['input_para_array'][1].update(para_offset=1, sub=0)
        data, _ = synthetic_elf(arg_count=4)
        self.elf_path.write_bytes(data)
        self.assert_rejected()

    def test_rejects_missing_or_empty_input(self):
        path = self.root / 'input-0.bin'
        path.unlink()
        self.assert_rejected()
        path.write_bytes(b'')
        self.assert_rejected()

    def test_rejects_unknown_task_and_queue_semantics(self):
        for key, value in (('block_dim', 2), ('mix', 1), ('output_para_array', []),
                           ('schm', 0), ('scalar', 3)):
            with self.subTest(key=key):
                old = dict(self.task)
                self.task[key] = value
                self.assert_rejected()
                self.task = old
        self.queue['sq'].append(dict(name='second', id=1))
        self.assert_rejected()

    def test_rejects_bad_addresses_sizes_and_overlap(self):
        for value in (-1, 1.5, True, '0x10000000000000000', '-1', '1.5', 'nan'):
            with self.subTest(value=value):
                self.task['input_para_array'][0]['addr'] = value
                self.assert_rejected()
        self.task['input_para_array'][0]['addr'] = '0x9000400000'
        self.assert_rejected()
        self.task['input_para_array'][0]['addr'] = '0x9000500000'
        for value in (12, '0', '-1', '0x10000000000000000', '0x1000'):
            with self.subTest(size=value):
                self.task['ast_output_array'][0]['size'] = value
                self.assert_rejected()

    def test_rejects_out_of_region_and_queue_overlap(self):
        self.assert_rejected('--gm-region', '0x9000000000:0x100')
        self.assert_rejected('--queue-region', '0x9000300000:0x20000')
        self.queue['cq_base_addr'] = self.queue['sq_base_addr']
        self.assert_rejected()

    def test_rejects_input_and_output_path_escape_and_duplicate_readback(self):
        for name in ('../input-0.bin', '/input.bin', 'C:/input.bin', 'a\\b.bin'):
            with self.subTest(input=name):
                self.task['input_para_array'][0]['name'] = name
                self.assert_rejected()
        self.task['input_para_array'][0]['name'] = 'input-0.bin'
        for name in ('../escape.bin', '/escape.bin', 'readback/../escape.bin',
                     'kernel.bin', 'readback/result-1.bin', 'readback/RESULT-1.bin'):
            with self.subTest(output=name):
                self.task['ast_output_array'][0]['name'] = name
                self.assert_rejected()

    def test_refuses_existing_output_without_touching_it(self):
        self.output.mkdir()
        marker = self.output / 'keep'
        marker.write_bytes(b'unchanged')
        result = self.run_helper()
        self.assertEqual(result.returncode, 2)
        self.assertIn('prepare:', result.stderr)
        self.assertEqual(list(self.output.iterdir()), [marker])
        self.assertEqual(marker.read_bytes(), b'unchanged')

    def test_rejects_symlink_input_and_output_parent(self):
        import os
        real = self.root / 'input-0.bin'
        link = self.root / 'link.bin'
        try:
            os.symlink(real, link)
        except OSError as error:
            self.skipTest(f'host cannot create symlinks: {error}')
        self.task['input_para_array'][0]['name'] = 'link.bin'
        self.assert_rejected()
        self.task['input_para_array'][0]['name'] = 'input-0.bin'
        parent = self.root / 'alias'
        os.symlink(self.root, parent, target_is_directory=True)
        self.output = parent / 'case'
        self.assert_rejected()

    def test_rejects_addresses_that_native_sqe_would_truncate(self):
        self.task['BIN']['addr'] = '0x1009000300000'
        self.assert_rejected('--gm-region', '0:0x2000000000000')

    def test_strict_json_rejects_duplicates_and_float_tokens_without_rewrite(self):
        raw = json.dumps(self.task)
        for value in ('{"block_dim":1,' + raw[1:],
                      raw.replace('"block_dim": 1', '"block_dim": 1.0'),
                      raw.replace('"block_dim": 1', '"block_dim": NaN')):
            path = self.root / 'bad.json'
            path.write_text(value, encoding='utf-8')
            self.assert_rejected('--task', str(path))
            self.assertEqual(path.read_text(encoding='utf-8'), value)

    def test_variable_parameter_count_and_image_size(self):
        self.elf, self.image = synthetic_elf(arg_count=1, image_size=128, entry=0)
        self.elf_path.write_bytes(self.elf)
        self.task['input_para_array'] = self.task['input_para_array'][:1]
        self.task['ast_output_array'] = self.task['ast_output_array'][:1]
        result = self.run_helper()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.output / 'payload/kernel.bin').read_bytes(), self.image)


class DocumentedCaseTests(unittest.TestCase):
    def test_all_entries_route_o_inputs_to_rules(self):
        for name in ('README.md', 'SKILL.md', 'camodel/SKILL.md'):
            text = (ROOT / name).read_text(encoding='utf-8')
            with self.subTest(entry=name):
                self.assertIn('camodel-case-json.md', text)
                self.assertIn('.o', text)

    def test_exact_documented_native_json_and_command_prepare_offline(self):
        import re
        import shlex
        doc_path = ROOT / 'references/camodel-case-json.md'
        self.assertTrue(doc_path.is_file(), 'native JSON rules and runnable command are missing')
        doc = doc_path.read_text(encoding='utf-8')
        examples = re.findall(r'```json\n(.*?)\n```', doc, re.S)
        self.assertEqual(len(examples), 2, 'complete queue and task examples')
        queue, task = map(json.loads, examples)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'queue.json').write_text(json.dumps(queue), encoding='utf-8')
            (root / 'task.json').write_text(json.dumps(task), encoding='utf-8')
            elf, image = synthetic_elf(arg_count=len(task['input_para_array']))
            (root / 'linked.o').write_bytes(elf)
            # Synthetic fixture bytes only, never the production helper's job.
            for item in task['input_para_array']:
                size = next(int(row['size'], 0) for row in task['ast_output_array']
                            if row['addr'] == item['addr'])
                (root / item['name']).write_bytes(b'X' * size)
            run = root / 'run'
            run.mkdir()
            variables = dict(A6_SKILL_DIR=ROOT.as_posix(), A6_RUN=run.as_posix(),
                             CASE_INPUT=root.as_posix(), LINKED_ELF=(root / 'linked.o').as_posix(),
                             ENTRY='test_entry', LAYOUT_SOURCE='synthetic original-host contract')
            block = re.search(r'<!-- prepare-command -->\n```bash\n(.*?)\n```', doc, re.S).group(1)
            for name, value in variables.items():
                block = block.replace('$' + name, value)
            argv = shlex.split(block.replace('\\\n', ''))
            self.assertEqual(argv[:2], ['python', '-B'])
            argv[0] = sys.executable
            result = subprocess.run(argv, cwd=root, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((run / 'case/payload/kernel.bin').read_bytes(), image)
            self.assertTrue((run / 'case/preparation.json').is_file())


if __name__ == '__main__':
    unittest.main()
