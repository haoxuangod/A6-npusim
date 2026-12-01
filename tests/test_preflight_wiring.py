"""Static wiring plus real bash validation, without sourcing an SDK."""
import ast
from pathlib import Path
from types import SimpleNamespace
import re
import shutil
import shlex
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PreflightWiringTests(unittest.TestCase):
    def test_examples_ignore_retired_binary_override(self):
        # Execute only host setup, omitting external imports and all kernel code.
        class WithoutImports(ast.NodeTransformer):
            def visit_Import(self, node):
                return None

            def visit_ImportFrom(self, node):
                return None

        for rel in ('assets/tests/support.py', 'assets/vector_add.py'):
            with self.subTest(file=rel):
                tree = ast.parse((ROOT / rel).read_text(encoding='utf-8'))
                if rel.endswith('support.py'):
                    setup = [next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                                  and n.name == 'prepare_runtime')]
                else:
                    setup = tree.body[:next(i for i, n in enumerate(tree.body)
                                            if isinstance(n, ast.FunctionDef))]
                module = WithoutImports().visit(ast.Module(body=setup, type_ignores=[]))
                native = object()
                utils = SimpleNamespace(_build_or_get_cached_so=native)
                namespace = dict(os=SimpleNamespace(environ={'PROBE_NPU_UTILS':
                                 '/nonexistent/retired-npu_utils.so'}), Path=Path,
                                 shutil=shutil, NPUUtils=utils)
                try:
                    exec(compile(module, rel, 'exec'), namespace)
                    if 'prepare_runtime' in namespace:
                        namespace['prepare_runtime']()
                except Exception as error:
                    self.fail(f'{rel} still consumes retired override: {error}')
                self.assertIs(utils._build_or_get_cached_so, native)

    def test_source_repair_is_documented_once_and_linked(self):
        doc = (ROOT / 'references/environment.md').read_text(encoding='utf-8')
        self.assertEqual(doc.count('static inline cann_error cann_set_device('), 1)
        self.assertIn('export TRITON_ALWAYS_COMPILE=1', doc)
        self.assertIn('_build_npu_ext', doc)
        for rel in ('README.md', 'triton/SKILL.md', 'references/cv-cases.md'):
            text = (ROOT / rel).read_text(encoding='utf-8')
            self.assertIn('environment.md#triton-native-context', text)
            self.assertNotIn('A6_NPU_UTILS_SO', text)
        for rel in ('config/environment.example.sh', 'scripts/activate.sh'):
            text = (ROOT / rel).read_text(encoding='utf-8')
            self.assertNotIn('A6_NPU_UTILS_SO', text)
            self.assertNotIn('PROBE_NPU_UTILS', text)

    def test_template_does_not_choose_threads_for_the_user(self):
        template = (ROOT / 'config/environment.example.sh').read_text(encoding='utf-8')
        self.assertRegex(template, r'(?m)^A6_MODEL_THREADS=\s*$')

    def test_activation_accepts_unset_or_empty_but_rejects_invalid_threads(self):
        bash = shutil.which('bash')
        if not bash:
            self.skipTest('bash required for shell validation')
        script = (ROOT / 'scripts/activate.sh').read_text(encoding='utf-8')
        # Exercise the production validation block only, not installation/env setup.
        block = re.search(r'    if \[\[ ! -d .*?\n    fi', script, re.S).group()
        block += '\n' + re.search(r'    for key in A6_MODEL_ENV_SCRIPT .*?\n    done',
                                  script, re.S).group()
        code = 'A6_TOOLCHAIN=/usr; A6_SIM_SOC=synthetic; check() {\n' + block + '\n}; check'
        code = 'A6_NPU_UTILS_SO=retired-missing-file; ' + code
        for value in ('', '4', '16', '1000'):
            result = subprocess.run([bash, '-s'],
                                    input=('A6_MODEL_THREADS=' + shlex.quote(value) + '; ' + code + '\n').encode(),
                                    capture_output=True)
            self.assertEqual(result.returncode, 0, (value, result.stderr))
        for value in ('0', '-2', 'true', '4.0', ' 4', '4 '):
            result = subprocess.run([bash, '-s'],
                                    input=('A6_MODEL_THREADS=' + shlex.quote(value) + '; ' + code + '\n').encode(),
                                    capture_output=True)
            self.assertNotEqual(result.returncode, 0, value)

    def test_both_entries_consume_common_configuration_and_gate(self):
        for name in ('triton', 'camodel'):
            text = (ROOT / name / 'SKILL.md').read_text(encoding='utf-8')
            with self.subTest(entry=name):
                self.assertIn('../configuration/SKILL.md', text)
                self.assertIn('../resources/SKILL.md', text)
                self.assertIn('CAMODEL_CONFIG_PATH="$MODEL_CONFIG"', text)
                self.assertIn('check_resources.py', text)
                self.assertIn('--threads "$A6_FINAL_THREADS"', text)
                self.assertIn('--effective-cpus "$A6_EFFECTIVE_CPUS"', text)
                self.assertIn('"${A6_RESOURCE_ARGS[@]}" || exit 1', text)

    def test_service_prerequisites_are_conditional_on_task_management(self):
        # 服务/监督器/机器锁/槽位只在“本任务确由其管理”时是前提；不能写成
        # 本机独立运行的前置条件。
        unconditional = {
            'README.md': ('既有机器槽内的即时资源门', '再在既有机器槽内执行'),
            'SKILL.md': ('在既有机器槽内', '沿既有任务服务/监督器及机器执行锁运行'),
            'resources/SKILL.md': ('在既有槽内', '先取得现有机器执行槽'),
            'triton/SKILL.md': ('经既有服务取得机器执行槽后，才执行',),
            'camodel/SKILL.md': ('经原任务服务或现有监督器执行此脚本，先取得同一机器执行槽',),
        }
        for rel, phrases in unconditional.items():
            text = (ROOT / rel).read_text(encoding='utf-8')
            for phrase in phrases:
                with self.subTest(file=rel, phrase=phrase):
                    self.assertNotIn(phrase, text)

    def test_standalone_local_run_uses_local_config_without_service(self):
        expected = {
            'README.md': ('任务由服务管理时在其执行槽内', '本机独立运行时直接用本机容量'),
            'SKILL.md': ('本机独立运行直接使用本机配置', '不是通用前提'),
            'configuration/SKILL.md': ('本机独立运行或服务未声明时',),
            'resources/SKILL.md': ('本机独立运行不查询服务API', '否则直接在本机运行目录采样'),
            'triton/SKILL.md': ('本机独立运行时直接采样',),
            'camodel/SKILL.md': ('本机独立运行时直接执行',),
        }
        for rel, phrases in expected.items():
            text = (ROOT / rel).read_text(encoding='utf-8')
            for phrase in phrases:
                with self.subTest(file=rel, phrase=phrase):
                    self.assertIn(phrase, text)

    def test_root_routes_to_both_subskills(self):
        text = (ROOT / 'SKILL.md').read_text(encoding='utf-8')
        self.assertIn('configuration/SKILL.md', text)
        self.assertIn('resources/SKILL.md', text)

    def test_real_gate_snippets_stop_before_launch_on_failure(self):
        bash = shutil.which('bash')
        if not bash:
            self.skipTest('bash required')
        for name in ('triton', 'camodel'):
            text = (ROOT / name / 'SKILL.md').read_text(encoding='utf-8')
            gate = re.search(r'python -B "\$A6_SKILL_DIR/scripts/check_resources.py".*?\|\| exit 1',
                             text, re.S).group()
            # Stub only the external sampler. No model command is executed.
            for code in (0, 2):
                script = ('python() { printf "args:%s\\n" "$*"; return ' + str(code) + '; }\n'
                          'A6_SKILL_DIR=/skill; A6_RUN=/run; A6_FINAL_THREADS=3; '
                          'A6_EFFECTIVE_CPUS=8; A6_RESOURCE_ARGS=(--probe)\n' + gate +
                          '\nprintf "launch-boundary-reached\\n"\n')
                result = subprocess.run([bash, '-s'], input=script.encode(), capture_output=True)
                with self.subTest(entry=name, gate_status=code):
                    self.assertEqual(result.returncode, 0 if code == 0 else 1)
                    self.assertEqual(b'launch-boundary-reached' in result.stdout, code == 0)
                    self.assertIn(b'--threads 3 --effective-cpus 8 --probe', result.stdout)


if __name__ == '__main__':
    unittest.main()
