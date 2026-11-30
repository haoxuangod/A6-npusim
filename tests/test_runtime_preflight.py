"""Offline fixtures only: no device imports, services, or model execution."""
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def load_helper(name):
    path = ROOT / 'scripts' / (name + '.py')
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((ROOT / 'scripts/prepare_model_config.py').is_file(),
                        'strict independent JSON configuration helper is missing')
        self.helper = load_helper('prepare_model_config')
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.source = self.root / 'source.json'
        self.original = '{"sysconf":{"esl_top_thread_cnt":32,"other":true},"extra":[1,"x"]}'
        self.source.write_text(self.original, encoding='utf-8')

    def prepare(self, **kwargs):
        options = dict(source=self.source, output_dir=self.root / 'prepared',
                       threads=4, origin='default', reason='environment recommendation')
        options.update(kwargs)
        return self.helper.prepare(**options)

    def test_independent_copy_preserves_unrelated_values_and_records_origin(self):
        receipt = self.prepare()
        selected = json.loads(pathlib.Path(receipt['config_path']).read_text())
        self.assertEqual(selected['extra'], [1, 'x'])
        self.assertIs(selected['sysconf']['other'], True)
        self.assertEqual(selected['sysconf']['esl_top_thread_cnt'], 4)
        self.assertEqual(self.source.read_text(), self.original)
        self.assertEqual(receipt['origin'], 'default')
        self.assertEqual(receipt['source_threads'], 32)
        self.assertEqual(receipt['final_threads'], 4)
        self.assertIsNone(receipt['requested_threads'])
        self.assertFalse(receipt['effective_verified'])
        self.assertTrue(pathlib.Path(receipt['config_path']).is_absolute())

    def test_explicit_value_keeps_user_intent(self):
        receipt = self.prepare(origin='explicit', requested_threads=16, threads=16)
        self.assertEqual(receipt['requested_threads'], 16)
        self.assertEqual(receipt['final_threads'], 16)

    def test_explicit_change_requires_user_choice(self):
        with self.assertRaisesRegex(ValueError, 'confirmation'):
            self.prepare(origin='explicit', requested_threads=16)
        receipt = self.prepare(origin='explicit', requested_threads=16, confirmed_change=True)
        self.assertTrue(receipt['confirmed_change'])
        self.assertEqual(receipt['requested_threads'], 16)

    def test_file_conflict_requires_confirmation(self):
        with self.assertRaisesRegex(ValueError, 'confirmation'):
            self.prepare(origin='file')
        receipt = self.prepare(origin='file', confirmed_change=True)
        self.assertEqual(receipt['requested_threads'], 32)

    def test_file_without_override_keeps_all_values(self):
        receipt = self.prepare(origin='file', threads=None)
        self.assertEqual(json.loads(pathlib.Path(receipt['config_path']).read_text()),
                         json.loads(self.original))

    def test_file_preserves_exact_decimal_values_without_confirmation(self):
        from decimal import Decimal
        for index, token in enumerate(('1.234567890123456789', '1e-400', '1e400')):
            with self.subTest(token=token):
                raw = '{"sysconf":{"esl_top_thread_cnt":4},"other":' + token + '}'
                self.source.write_text(raw, encoding='utf-8')
                receipt = self.prepare(origin='file', output_dir=self.root / str(index))
                selected = json.loads(pathlib.Path(receipt['config_path']).read_text(),
                                      parse_float=Decimal)
                self.assertEqual(selected['other'], Decimal(token))
                self.assertEqual(selected['sysconf']['esl_top_thread_cnt'], 4)
                self.assertEqual(self.source.read_text(), raw)
                self.assertFalse(receipt['confirmed_change'])

    def test_confirmed_thread_change_preserves_nested_numbers_and_strings(self):
        from decimal import Decimal
        raw = ('{"sysconf":{"esl_top_thread_cnt":8,"other":-1e-400},'
               '"nested":[1.234567890123456789,{"1e400":"1e400",'
               '"text":"quote: \\"; slash: \\\\; 雪", "empty":{},"nil":null}],'
               '"integer":123456789012345678901234567890,"zero":-0.0}')
        self.source.write_text(raw, encoding='utf-8')
        receipt = self.prepare(origin='file', confirmed_change=True)
        selected = json.loads(pathlib.Path(receipt['config_path']).read_text(encoding='utf-8'),
                              parse_float=Decimal)
        expected = json.loads(raw, parse_float=Decimal)
        expected['sysconf']['esl_top_thread_cnt'] = 4
        self.assertEqual(selected, expected)
        self.assertEqual(self.source.read_text(encoding='utf-8'), raw)
        self.assertEqual(receipt['requested_threads'], 8)
        self.assertTrue(receipt['confirmed_change'])

    def test_non_target_integer_is_not_limited_by_python_int_conversion(self):
        token = '9' * 5000
        self.source.write_text('{"sysconf":{"esl_top_thread_cnt":4},"other":' + token + '}',
                               encoding='utf-8')
        receipt = self.prepare(origin='file')
        selected = json.loads(pathlib.Path(receipt['config_path']).read_text(), parse_int=str)
        self.assertEqual(selected['other'], token)
        self.assertEqual(selected['sysconf']['esl_top_thread_cnt'], '4')

    def test_wrong_types_and_nonpositive_threads_rejected(self):
        for value in (True, False, 1.0, '4', 0, -1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.prepare(threads=value)

    def test_invalid_source_and_unknown_format_are_rejected(self):
        for text in ('{"sysconf":{"esl_top_thread_cnt":true}}',
                     '{"sysconf":{"esl_top_thread_cnt":1.5}}',
                     '{"sysconf":{"esl_top_thread_cnt":4.0}}',
                     '{"sysconf":{"esl_top_thread_cnt":4e0}}',
                     '{"sysconf":{"esl_top_thread_cnt":"4"}}',
                     '{"sysconf":{"esl_top_thread_cnt":null}}',
                     '{"sysconf":{"esl_top_thread_cnt":0}}',
                     '{"sysconf":{"esl_top_thread_cnt":-1}}',
                     '{"sysconf":{"esl_top_thread_cnt":4,"esl_top_thread_cnt":8}}',
                     '{"sysconf":{"esl_top_thread_cnt":4},"x":1,"x":2}',
                     '{"sysconf":{"esl_top_thread_cnt":4},"x":NaN}',
                     '{"sysconf":{"esl_top_thread_cnt":4},"x":Infinity}',
                     '{"sysconf":{"esl_top_thread_cnt":4},"x":-Infinity}',
                     '{"sysconf":{}}', '[1,2]', 'threads=4'):
            self.source.write_text(text, encoding='utf-8')
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.prepare()

    def test_no_invented_model_maximum(self):
        # Semantic support/use-case approval is deliberately the skill's job.
        self.assertEqual(self.prepare(threads=1200)['final_threads'], 1200)

    def test_missing_source_and_existing_output_never_overwritten(self):
        with self.assertRaises(OSError):
            self.prepare(source=self.root / 'missing')
        self.prepare()
        with self.assertRaises(FileExistsError):
            self.prepare()
        self.assertEqual(self.source.read_text(), self.original)

    def test_cli_writes_receipt_and_fails_without_producing_config(self):
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/prepare_model_config.py'),
                                 '--source', str(self.source), '--output-dir', str(self.root / 'cli'),
                                 '--threads', '4', '--origin', 'default', '--reason', 'auto'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads((self.root / 'cli/configuration.json').read_text())
        self.assertEqual(receipt['final_threads'], 4)
        self.assertTrue((self.root / 'cli/model.json').exists())


class ResourceTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((ROOT / 'scripts/check_resources.py').is_file(),
                        'fail-closed resource sampling helper is missing')
        self.helper = load_helper('check_resources')

    def samples(self, busy=10, available=80):
        return [dict(cpu_percent=busy, total_bytes=100, available_bytes=available, logical_cpus=8)
                for _ in range(3)]

    def evaluate(self, **kwargs):
        options = dict(guest=self.samples(), host=None, wsl=False,
                       task_memory_bytes=30, probe=False, threads=4, effective_cpus=8)
        options.update(kwargs)
        import inspect
        self.assertIn('threads', inspect.signature(self.helper.evaluate).parameters,
                      'admission must consume the final thread budget')
        return self.helper.evaluate(**options)

    def test_idle_known_budget_passes(self):
        self.assertTrue(self.evaluate()['allowed'])

    def test_final_thread_budget_must_fit_current_idle_cpu(self):
        # CPU is below 80%, but adding six busy threads to eight CPUs does not fit.
        result = self.evaluate(guest=self.samples(busy=40), threads=6, effective_cpus=8)
        self.assertFalse(result['allowed'])
        self.assertTrue(self.evaluate(guest=self.samples(busy=40), threads=4, effective_cpus=8)['allowed'])

    def test_thread_budget_is_checked_against_host_capacity(self):
        host = self.samples(busy=60)
        for sample in host:
            sample['logical_cpus'] = 4
        self.assertFalse(self.evaluate(wsl=True, host=host, threads=2, effective_cpus=8)['allowed'])

    def test_unknown_or_invalid_capacity_never_passes(self):
        for threads, cpus in ((None, 8), (True, 8), (0, 8), (2, None), (2, 0), (2, 1.5)):
            with self.subTest(threads=threads, cpus=cpus):
                self.assertFalse(self.evaluate(threads=threads, effective_cpus=cpus)['allowed'])

    def test_any_busy_sample_blocks(self):
        samples = self.samples()
        samples[1]['cpu_percent'] = 80
        self.assertFalse(self.evaluate(guest=samples)['allowed'])

    def test_memory_reserve_and_budget_boundaries(self):
        self.assertTrue(self.evaluate(guest=self.samples(available=50))['allowed'])
        self.assertFalse(self.evaluate(guest=self.samples(available=49))['allowed'])
        self.assertFalse(self.evaluate(guest=self.samples(available=19), task_memory_bytes=0)['allowed'])

    def test_unknown_budget_requires_explicit_small_probe(self):
        self.assertFalse(self.evaluate(task_memory_bytes=None)['allowed'])
        result = self.evaluate(task_memory_bytes=None, probe=True)
        self.assertTrue(result['allowed'])
        self.assertEqual(result['max_new_tasks'], 1)
        self.assertFalse(result['memory_guaranteed'])

    def test_wsl_host_missing_or_busy_is_not_idle(self):
        self.assertFalse(self.evaluate(wsl=True)['allowed'])
        self.assertFalse(self.evaluate(wsl=True, host=self.samples(busy=95))['allowed'])
        self.assertFalse(self.evaluate(wsl=True, host=self.samples(available=5))['allowed'])
        self.assertTrue(self.evaluate(wsl=True, host=self.samples())['allowed'])

    def test_invalid_or_incomplete_samples_fail_closed(self):
        for value in ([], self.samples()[:2], [{}, {}, {}],
                      self.samples(busy=float('nan')), self.samples(busy=-1),
                      self.samples(available=101), self.samples(busy=True)):
            with self.subTest(value=value):
                self.assertFalse(self.evaluate(guest=value)['allowed'])
        self.assertFalse(self.evaluate(task_memory_bytes=-1)['allowed'])
        self.assertFalse(self.evaluate(task_memory_bytes=True)['allowed'])

    def test_cpu_deltas_ignore_guest_double_count_and_detect_bad_readings(self):
        start = 'cpu 100 0 100 800 0 0 0 0 50 0\ncpu0 1 2 3 4\n'
        end = 'cpu 120 0 110 870 0 0 0 0 60 0\ncpu0 2 3 4 5\n'
        self.assertAlmostEqual(self.helper.cpu_percent(start, end), 30)
        with self.assertRaises(ValueError):
            self.helper.cpu_percent(start, start)

    def test_memory_parser_requires_available(self):
        self.assertEqual(self.helper.memory('MemTotal: 100 kB\nMemAvailable: 40 kB\n'),
                         (102400, 40960))
        with self.assertRaises(ValueError):
            self.helper.memory('MemTotal: 100 kB\nMemFree: 40 kB\n')

    def test_sampler_takes_three_one_second_intervals(self):
        readings = iter(['cpu 0 0 0 100 0 0 0 0', 'cpu 10 0 0 190 0 0 0 0',
                         'cpu 20 0 0 280 0 0 0 0', 'cpu 30 0 0 370 0 0 0 0'])
        sleeps = []
        data = self.helper.sample_linux(read_cpu=lambda: next(readings),
                                       read_memory=lambda: 'MemTotal: 100 kB\nMemAvailable: 80 kB',
                                       sleep=sleeps.append)
        self.assertEqual(sleeps, [1, 1, 1])
        self.assertEqual(len(data), 3)
        self.assertEqual([s['cpu_percent'] for s in data], [10, 10, 10])

    def test_cli_non_linux_fails_closed_and_keeps_receipt(self):
        if sys.platform.startswith('linux'):
            self.skipTest('non-Linux failure path')
        with tempfile.TemporaryDirectory() as directory:
            receipt = pathlib.Path(directory) / 'resource.json'
            result = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/check_resources.py'),
                                     '--output', str(receipt), '--probe', '--threads', '2',
                                     '--effective-cpus', '8'], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(json.loads(receipt.read_text())['allowed'])

    def test_host_failure_receipt_retains_inputs_and_guest_samples(self):
        import contextlib
        import io
        from unittest.mock import patch
        for error in (FileNotFoundError('powershell.exe unavailable'),
                      subprocess.TimeoutExpired('powershell.exe', 30)):
            with self.subTest(error=type(error).__name__), tempfile.TemporaryDirectory() as directory:
                output = pathlib.Path(directory) / 'resource.json'
                argv = ['check_resources.py', '--output', str(output), '--threads', '2',
                        '--effective-cpus', '8', '--task-memory-bytes', '100', '--wsl']
                with patch.object(sys, 'argv', argv), patch.object(sys, 'platform', 'linux'), \
                     patch.object(self.helper.Path, 'read_text', return_value='microsoft'), \
                     patch.object(self.helper, 'check_scope'), \
                     patch.object(self.helper.os, 'sched_getaffinity', return_value=set(range(8)), create=True), \
                     patch.object(self.helper, 'sample_linux', return_value=self.samples()), \
                     patch.object(self.helper, 'sample_windows', side_effect=error), \
                     contextlib.redirect_stdout(io.StringIO()):
                    status = self.helper.main()
                receipt = json.loads(output.read_text())
                self.assertEqual(status, 2)
                self.assertFalse(receipt['allowed'])
                self.assertEqual(receipt['guest'], self.samples())
                self.assertIsNone(receipt['host'])
                self.assertTrue(receipt['wsl'])
                self.assertIn(str(error), receipt['reasons'])
                self.assertEqual({key: receipt.get(key) for key in
                                  ('final_threads', 'effective_cpus', 'task_memory_bytes', 'probe')},
                                 dict(final_threads=2, effective_cpus=8, task_memory_bytes=100, probe=False))

    def test_scope_failure_receipt_retains_probe_and_unknown_budget(self):
        import contextlib
        import io
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            output = pathlib.Path(directory) / 'resource.json'
            argv = ['check_resources.py', '--output', str(output), '--threads', '3',
                    '--effective-cpus', '6', '--probe']
            with patch.object(sys, 'argv', argv), patch.object(sys, 'platform', 'linux'), \
                 patch.object(self.helper.Path, 'read_text', return_value='linux'), \
                 patch.object(self.helper, 'check_scope', side_effect=ValueError('restricted scope')), \
                 contextlib.redirect_stdout(io.StringIO()):
                status = self.helper.main()
            receipt = json.loads(output.read_text())
            self.assertEqual(status, 2)
            self.assertFalse(receipt['allowed'])
            self.assertIn('restricted scope', receipt['reasons'])
            self.assertIsNone(receipt['guest'])
            self.assertIsNone(receipt['host'])
            self.assertIn('task_memory_bytes', receipt)
            self.assertIsNone(receipt['task_memory_bytes'])
            self.assertEqual(receipt.get('final_threads'), 3)
            self.assertEqual(receipt.get('effective_cpus'), 6)
            self.assertIs(receipt.get('probe'), True)

    # Synthetic fixture: parse stdout only; non-UTF-8 progress on stderr must
    # neither corrupt nor discard samples, nor be treated as sample data.
    HOST_STDOUT = json.dumps([
        dict(cpu_percent=cpu, total_bytes=1000, available_bytes=100, logical_cpus=8)
        for cpu in (10, 12, 11)
    ]).encode('utf-8') + b'\r\n'
    HOST_STDERR = ('#< CLIXML\r\n'
                   '<Objs><Obj S="progress"><S>合成进度</S></Obj></Objs>').encode('gb18030')

    def replay_host_process(self, stdout, stderr, status=0):
        from unittest.mock import patch
        real_run = subprocess.run
        code = ('import sys; sys.stdout.buffer.write(' + repr(stdout) + '); '
                'sys.stderr.buffer.write(' + repr(stderr) + '); sys.exit(' + str(status) + ')')
        def replay(command, **kwargs):
            # Reproduce WSL UTF-8 text mode if production requests text decoding.
            if kwargs.get('text'):
                kwargs['encoding'] = 'utf-8'
            errors = []
            with patch('threading.excepthook', side_effect=lambda args: errors.append(str(args.exc_value))):
                try:
                    return real_run([sys.executable, '-B', '-c', code], **kwargs)
                finally:
                    self.assertEqual(errors, [], 'subprocess reader must not lose binary output')
        with patch.object(self.helper.subprocess, 'run', side_effect=replay):
            return self.helper.sample_windows()

    def test_host_success_with_gb18030_progress_preserves_samples_and_rejects_low_memory(self):
        host = self.replay_host_process(self.HOST_STDOUT, self.HOST_STDERR)
        self.assertEqual(host, json.loads(self.HOST_STDOUT))
        result = self.evaluate(wsl=True, host=host, task_memory_bytes=1)
        self.assertFalse(result['allowed'])
        self.assertTrue(any(reason.startswith('host[') and 'insufficient memory' in reason
                            for reason in result['reasons']))

    def test_host_nonzero_exit_with_binary_stderr_is_reportable(self):
        with self.assertRaisesRegex((ValueError, subprocess.CalledProcessError),
                                    r'(?:exit|status).*7') as caught:
            self.replay_host_process(self.HOST_STDOUT, self.HOST_STDERR, status=7)
        self.assertNotIsInstance(caught.exception, UnicodeError)

    def test_host_bad_stdout_never_becomes_samples(self):
        for stdout in (b'not JSON', b'[{"cpu_percent":10}] trailing', b'\xff[]'):
            with self.subTest(stdout=stdout), self.assertRaises(ValueError):
                self.replay_host_process(stdout, b'')

    def test_host_probe_uses_encoded_command_to_avoid_shell_expansion(self):
        import base64
        from types import SimpleNamespace
        from unittest.mock import patch
        with patch.object(self.helper.subprocess, 'run',
                          return_value=SimpleNamespace(stdout=b'[]', stderr=b'', returncode=0)) as run:
            self.assertEqual(self.helper.sample_windows(), [])
        args = run.call_args.args[0]
        self.assertIn('-EncodedCommand', args)
        script = base64.b64decode(args[-1]).decode('utf-16-le')
        self.assertIn('$p = Cpu', script)
        self.assertIn('logical_cpus = $cpus', script)

    def test_zero_budget_cannot_disguise_unknown_memory(self):
        self.assertFalse(self.evaluate(task_memory_bytes=0)['allowed'])

    def test_empty_cpu_data_is_a_reportable_value_error(self):
        for text in ('', '\n', 'cpu'):
            with self.subTest(text=text):
                try:
                    self.helper.cpu_percent(text, text)
                except ValueError:
                    pass
                except Exception as error:
                    self.fail('unreportable counter failure: ' + repr(error))
                else:
                    self.fail('missing counters accepted')

    def test_empty_cgroup_scope_fails_closed(self):
        from unittest.mock import patch
        with patch.object(self.helper.os, 'sched_getaffinity', return_value={0, 1}, create=True), \
             patch.object(self.helper.os, 'cpu_count', return_value=2), \
             patch.object(self.helper.Path, 'read_text', return_value=''):
            with self.assertRaises(ValueError):
                self.helper.check_scope()

    def test_restricted_affinity_and_cgroup_quota_fail_closed(self):
        from unittest.mock import patch
        with patch.object(self.helper.os, 'sched_getaffinity', return_value={0}, create=True), \
             patch.object(self.helper.os, 'cpu_count', return_value=2):
            with self.assertRaisesRegex(ValueError, 'affinity'):
                self.helper.check_scope()
        def contents(path):
            return '0::/\n' if str(path).replace('\\', '/') == '/proc/self/cgroup' else '100000 100000'
        with patch.object(self.helper.os, 'sched_getaffinity', return_value={0, 1}, create=True), \
             patch.object(self.helper.os, 'cpu_count', return_value=2), \
             patch.object(self.helper.Path, 'read_text', contents), \
             patch.object(self.helper.Path, 'is_dir', return_value=True), \
             patch.object(self.helper.Path, 'exists', return_value=True):
            with self.assertRaisesRegex(ValueError, 'restricted cgroup'):
                self.helper.check_scope()


if __name__ == '__main__':
    unittest.main()
