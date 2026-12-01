"""Synthetic logs and real documented bash only; never import or run a model."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / 'scripts/preserve_logs.py'


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(HELPER.is_file(), 'synchronous retention helper is missing')
        spec = importlib.util.spec_from_file_location('preserve_logs', HELPER)
        assert spec is not None and spec.loader is not None
        self.helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.helper)
        tmp = tempfile.TemporaryDirectory(prefix="retention ' fixture ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cwd = self.root / 'user cwd'
        self.cwd.mkdir()
        self.ca = self.root / ("model ' logs" if os.name == 'nt' else 'model \' " logs')
        for directory in (self.cwd / 'log', self.cwd / 'run_log', self.ca):
            directory.mkdir()
        self.output = self.root / "preserved ' logs"
        previous = Path.cwd()
        os.chdir(self.cwd)
        self.addCleanup(os.chdir, previous)
        env = patch.dict(os.environ, CAMODEL_LOG_PATH=str(self.ca))
        env.start()
        self.addCleanup(env.stop)

    def log(self):
        path = self.ca / "last ' record.bin"
        path.write_bytes(b'\x00last record\xff\n')
        return path

    def preserve(self, app_exit=0):
        result = self.helper.preserve(self.output, app_exit)
        receipt = json.loads((self.output / 'retention-receipt.json').read_text())
        self.assertEqual(receipt, result)
        return receipt

    def test_empty_auxiliary_directories_do_not_block_real_logs_or_identity(self):
        source = self.log()
        (self.cwd / 'log' / 'empty child').mkdir()
        receipt = self.preserve()
        self.assertEqual(receipt['retention_rc'], 0, receipt)
        copied = self.output / 'log_ca' / source.name
        self.assertEqual(copied.read_bytes(), source.read_bytes())
        self.assertTrue((self.output / 'log' / 'empty child').is_dir())
        self.assertTrue((self.output / 'run_log').is_dir())
        manifests = [json.loads((self.output / name).read_text()) for name in
                     ('retention-source-before.json', 'retention-source-after.json',
                      'retention-copy.json')]
        self.assertEqual(manifests[0], manifests[1])
        self.assertEqual(manifests[0], manifests[2])
        self.assertEqual(manifests[2]['log_ca'][source.name], {
            'type': 'file', 'bytes': len(source.read_bytes()),
            'sha256': hashlib.sha256(source.read_bytes()).hexdigest()})

    def test_app_failure_does_not_change_retention_status(self):
        self.log()
        receipt = self.preserve(app_exit=23)
        self.assertEqual(receipt['app_rc'], 23)
        self.assertEqual(receipt['retention_rc'], 0)

    def test_all_empty_fails_after_copying_empty_directories(self):
        receipt = self.preserve()
        self.assertNotEqual(receipt['retention_rc'], 0)
        self.assertIn('nonempty', str(receipt['errors']))
        self.assertTrue((self.output / 'log_ca').is_dir())

    def test_missing_required_source_still_rescues_existing_logs(self):
        source = self.log()
        (self.cwd / 'log').rmdir()
        receipt = self.preserve()
        self.assertNotEqual(receipt['retention_rc'], 0)
        self.assertIn('log', str(receipt['errors']))
        self.assertEqual((self.output / 'log_ca' / source.name).read_bytes(), source.read_bytes())

    def test_missing_model_environment_still_rescues_other_logs(self):
        (self.cwd / 'log' / 'available.txt').write_text('evidence')
        with patch.dict(os.environ):
            del os.environ['CAMODEL_LOG_PATH']
            receipt = self.preserve()
        self.assertNotEqual(receipt['retention_rc'], 0)
        self.assertIn('CAMODEL_LOG_PATH', str(receipt['errors']))
        self.assertEqual((self.output / 'log' / 'available.txt').read_text(), 'evidence')

    def test_destination_collision_never_overwrites(self):
        self.log()
        self.output.mkdir()
        sentinel = self.output / 'retention-receipt.json'
        sentinel.write_text('existing evidence')
        result = self.helper.preserve(self.output, 0)
        self.assertNotEqual(result['retention_rc'], 0)
        self.assertEqual(sentinel.read_text(), 'existing evidence')
        self.assertEqual(list(self.output.iterdir()), [sentinel])

    def test_copy_error_keeps_partial_output_and_continues_other_sources(self):
        source = self.log()
        (self.cwd / 'log' / 'first.txt').write_text('saved')
        (self.cwd / 'log' / 'second.txt').write_text('cannot copy')
        original = shutil.copy2

        def fail_one(src, dst, **kwargs):
            if Path(src).name == 'second.txt':
                raise OSError('synthetic copy failure')
            return original(src, dst, **kwargs)

        with patch.object(self.helper.shutil, 'copy2', side_effect=fail_one):
            receipt = self.preserve()
        self.assertNotEqual(receipt['retention_rc'], 0)
        self.assertIn('synthetic copy failure', str(receipt['errors']))
        self.assertEqual((self.output / 'log' / 'first.txt').read_text(), 'saved')
        self.assertEqual((self.output / 'log_ca' / source.name).read_bytes(), source.read_bytes())

    def test_changed_source_is_not_reported_as_equal(self):
        source = self.log()
        original = shutil.copy2

        def change_after_copy(src, dst, **kwargs):
            result = original(src, dst, **kwargs)
            if Path(src) == source:
                source.write_bytes(b'changed after copy')
            return result

        with patch.object(self.helper.shutil, 'copy2', side_effect=change_after_copy):
            receipt = self.preserve()
        self.assertNotEqual(receipt['retention_rc'], 0)
        self.assertFalse(receipt['all_manifests_equal'])

    def test_output_inside_source_rejected_without_recursion(self):
        self.log()
        self.output = self.ca / 'unsafe output'
        result = self.helper.preserve(self.output, 0)
        self.assertNotEqual(result['retention_rc'], 0)
        self.assertFalse(self.output.exists())

    def test_cli_exit_is_retention_status_not_app_status(self):
        self.log()
        result = subprocess.run([sys.executable, '-B', str(HELPER), '--output',
                                 str(self.output), '--app-exit', '19'], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads((self.output / 'retention-receipt.json').read_text())
        self.assertEqual(receipt['app_rc'], 19)
        failed = subprocess.run([sys.executable, '-B', str(HELPER), '--output',
                                 str(self.output), '--app-exit', '0'], capture_output=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn(b'RETENTION_RECEIPT', failed.stdout)


class DocumentedShellTests(unittest.TestCase):
    def run_snippet(self, app_exit=0, gate_exit=0, mode='normal'):
        bash = shutil.which('bash')
        assert bash is not None, 'bash required for real snippet validation'
        text = (ROOT / 'triton/SKILL.md').read_text(encoding='utf-8')
        match = re.search(r'# 配置与资源子skill.*?\n```', text, re.S)
        assert match is not None, 'documented record block is missing'
        block = match.group().rsplit('\n```', 1)[0]
        tmp = tempfile.TemporaryDirectory(prefix="shell ' fixture ")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        skill = root / "skill ' directory"
        (skill / 'scripts').mkdir(parents=True)
        if HELPER.exists() and mode != 'missing-helper':
            shutil.copy2(HELPER, skill / 'scripts' / HELPER.name)
        run = root / "run ' directory"
        run.mkdir()
        (run / 'config.json').write_text('{}')
        # atexit creates the final log: copying before natural exit loses it.
        (run / 'user_app.py').write_text(
            'import atexit, os, sys\nfrom pathlib import Path\n'
            'p = Path(os.environ["CAMODEL_LOG_PATH"]) / "exit tail.bin"\n'
            'atexit.register(lambda: p.write_bytes(b"natural exit tail"))\n'
            'Path("app-observed.json").write_text(__import__("json").dumps('
            '{"cwd": str(Path.cwd()), "argv": sys.argv}))\n'
            'sys.exit(' + str(app_exit) + ')\n', encoding='utf-8')
        # Stand-in for the SDK wait/cleanup boundary only; no installed SDK import.
        fake_sdk = root / 'synthetic_sdk.py'
        fake_sdk.write_text('''import json, os, shlex, shutil, subprocess, sys
from pathlib import Path
command = sys.argv[1]
run = Path.cwd()
(run / 'launch.json').write_text(json.dumps({'tokens': shlex.split(command), 'cwd': str(run)}))
ca = run / "actual model ' logs"
for p in (run / 'log', run / 'run_log', ca):
    p.mkdir()
env = dict(os.environ, CAMODEL_LOG_PATH=str(ca))
result = subprocess.run([shutil.which('bash'), '-c', command], env=env)
(run / 'user-exit').write_text(str(result.returncode))
for p in (run / 'log', run / 'run_log', ca):
    shutil.rmtree(p)
if os.environ['FIXTURE_MODE'] == 'missing-receipt':
    (run / 'preserved' / 'retention-receipt.json').unlink(missing_ok=True)
sys.exit(0)
''', encoding='utf-8')
        if mode == 'collision':
            (run / 'preserved').mkdir()
            (run / 'preserved' / 'sentinel').write_text('unchanged')
        env = dict(os.environ, A6_SKILL_DIR=skill.as_posix(), A6_RUN=run.as_posix(),
                   MODEL_CONFIG=(run / 'config.json').as_posix(), A6_FINAL_THREADS='1',
                   A6_EFFECTIVE_CPUS='2', A6_RESOURCE_MODE='synthetic',
                   A6_SIM_MODULE='synthetic_sdk', A6_SIM_SOC='synthetic',
                   REAL_PYTHON=Path(sys.executable).as_posix(),
                   FAKE_SDK=fake_sdk.as_posix(), GATE_EXIT=str(gate_exit),
                   FIXTURE_MODE=mode, PYTHONDONTWRITEBYTECODE='1')
        # Emulate the documentation's non-exported A6_RUN before the record block.
        setup = '''export -n A6_RUN
A6_RESOURCE_ARGS=(--synthetic)
python() {
    if [[ "$1" == -B && "$2" == */check_resources.py ]]; then
        return "$GATE_EXIT"
    elif [[ "$1" == -u && "$2" == -m && "$3" == synthetic_sdk ]]; then
        "$REAL_PYTHON" -B "$FAKE_SDK" "$5"
    else
        "$REAL_PYTHON" "$@"
    fi
}
export -f python
'''
        result = subprocess.run([bash, '-s'], input=(setup + block + '\n').encode(),
                                cwd=run, env=env, capture_output=True)
        return result, run

    def test_actual_documented_command_copies_exit_tail_before_sdk_cleanup(self):
        result, run = self.run_snippet()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((run / 'preserved' / 'log_ca' / 'exit tail.bin').is_file(),
                        'documented record command did not retain the exit tail')
        self.assertEqual((run / 'preserved' / 'log_ca' / 'exit tail.bin').read_bytes(),
                         b'natural exit tail')
        self.assertFalse((run / "actual model ' logs").exists())
        launch = json.loads((run / 'launch.json').read_text())
        self.assertEqual(launch['tokens'][:3], ['python', '-u', 'user_app.py'])
        app = json.loads((run / 'app-observed.json').read_text())
        self.assertEqual(Path(app['cwd']), run)
        self.assertEqual(app['argv'], ['user_app.py'])
        self.assertEqual((run / 'user-exit').read_text(), '0')

    def test_documented_tail_preserves_nonzero_app_exit_even_if_sdk_returns_zero(self):
        result, run = self.run_snippet(app_exit=23)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((run / 'user-exit').read_text(), '23')
        self.assertTrue((run / 'preserved' / 'retention-receipt.json').is_file(),
                        'app failure skipped retention')
        receipt = json.loads((run / 'preserved' / 'retention-receipt.json').read_text())
        self.assertEqual((receipt['app_rc'], receipt['retention_rc']), (23, 0))

    def test_outer_shell_detects_retention_failure_despite_sdk_zero(self):
        for mode in ('collision', 'missing-helper', 'missing-receipt'):
            with self.subTest(mode=mode):
                result, run = self.run_snippet(mode=mode)
                self.assertNotEqual(result.returncode, 0, (mode, result.stdout, result.stderr))
                self.assertEqual((run / 'exitcode').read_text().strip(), '0')
                if mode == 'collision':
                    self.assertEqual((run / 'preserved' / 'sentinel').read_text(), 'unchanged')

    def test_actual_block_does_not_launch_when_resource_gate_fails(self):
        result, run = self.run_snippet(gate_exit=2)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((run / 'launch.json').exists())


if __name__ == '__main__':
    unittest.main()
