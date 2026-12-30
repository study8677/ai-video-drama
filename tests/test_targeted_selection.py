"""Exercise targeted-selection validation without media or filesystem access."""

import ast
import json
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock

SOURCE = Path(__file__).resolve().parents[1] / "colab" / "run_from_json_cell.py"


def processing_code():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                 and node.name == "validate_targeted_ids"]
    start = next(i for i, node in enumerate(tree.body)
                 if isinstance(node, ast.Assign) and any(
                     isinstance(target, ast.Name) and target.id == "t_all"
                     for target in node.targets))
    if functions:
        start -= 1
    end = next(i for i, node in enumerate(tree.body)
               if isinstance(node, ast.Assign) and any(
                   isinstance(target, ast.Name) and target.id == "fps_val"
                   for target in node.targets))
    concat = next(node for node in tree.body if isinstance(node, ast.Expr)
                  and isinstance(node.value, ast.Call)
                  and isinstance(node.value.func, ast.Name)
                  and node.value.func.id == "concat_shots")
    module = ast.Module(body=functions + tree.body[start:end] + [concat], type_ignores=[])
    ast.fix_missing_locations(module)
    return compile(module, str(SOURCE), "exec")


class TargetedSelectionTests(unittest.TestCase):
    def namespace(self, selected):
        return {
            "SHOTS": [{"id": "s1", "title": "First"}, {"id": "s2", "title": "Second"}],
            "ONLY_IDS": selected, "time": time, "json": json,
            "run_shot": MagicMock(return_value=("shot.mp4", "first.png", "last.png", 0.0)),
            "OUT_DIR": MagicMock(), "concat_shots": MagicMock(),
            "full_mp4": "synthetic.mp4", "fps_val": 24,
        }

    def test_unknown_and_mixed_selections_stop_before_any_processing(self):
        for selected in (["s3"], ["s1", "s3"], ["s3", "s1"], [1]):
            with self.subTest(selected=selected):
                namespace = self.namespace(selected)
                with self.assertRaises(ValueError) as error:
                    exec(processing_code(), namespace)
                self.assertIn(str(selected[0] if len(selected) == 1 else "s3"), str(error.exception))
                namespace["run_shot"].assert_not_called()
                namespace["OUT_DIR"].__truediv__.assert_not_called()
                namespace["concat_shots"].assert_not_called()

    def test_empty_valid_and_repeated_selections_keep_existing_processing(self):
        for selected in ([], ["s1"], ["s2", "s1"], ["s1", "s1"]):
            with self.subTest(selected=selected):
                namespace = self.namespace(selected)
                exec(processing_code(), namespace)
                self.assertEqual(namespace["run_shot"].call_count, 2)
                self.assertEqual(namespace["OUT_DIR"].__truediv__.return_value.write_text.call_count, 2)
                namespace["concat_shots"].assert_called_once()

    def test_id_comparisons_do_not_coerce_strings_or_require_hashable_ids(self):
        namespace = self.namespace([1, ["nested"]])
        namespace["SHOTS"] = [{"id": 1, "title": "First"}, {"id": ["nested"], "title": "Second"}]
        exec(processing_code(), namespace)
        namespace = self.namespace(["1"])
        namespace["SHOTS"] = [{"id": 1, "title": "First"}]
        with self.assertRaises(ValueError):
            exec(processing_code(), namespace)


if __name__ == "__main__":
    unittest.main()
