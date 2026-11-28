"""Check only FA path selection; never import the operator or initialize NPU."""
import ast
import os
from pathlib import Path
from types import SimpleNamespace
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "assets/tests/sources/fa_all.py"


def resolve_data_path(environment, index=3):
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    function = next(node for node in tree.body
                    if isinstance(node, ast.FunctionDef) and node.name == "_run_fa_case")
    # Execute the real assignment and intervening guards, not the device setup.
    start = next(i for i, node in enumerate(function.body)
                 if isinstance(node, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id == "data_root"
                         for t in node.targets))
    end = next(i for i, node in enumerate(function.body[start:], start)
               if isinstance(node, ast.Assign)
               and any(isinstance(t, ast.Name) and t.id == "root_dir"
                       for t in node.targets))
    module = ast.Module(body=function.body[start:end + 1], type_ignores=[])
    namespace = {"os": SimpleNamespace(environ=dict(environment), path=os.path), "idx": index}
    exec(compile(module, str(SOURCE), "exec"), namespace)
    return namespace["data_root"], namespace["root_dir"]


class PortableFADataPathTests(unittest.TestCase):
    def test_missing_root_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "FA_TEST_DATA_ROOT"):
            resolve_data_path({})

    def test_empty_root_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "FA_TEST_DATA_ROOT"):
            resolve_data_path({"FA_TEST_DATA_ROOT": ""})

    def test_explicit_root_and_case_layout_are_preserved(self):
        root = "user-supplied-full-fa-data"
        selected, case = resolve_data_path({"FA_TEST_DATA_ROOT": root}, index=7)
        self.assertEqual(selected, root)
        self.assertEqual(case, os.path.join(os.path.abspath(root), "dump1_case7"))


if __name__ == "__main__":
    unittest.main()
