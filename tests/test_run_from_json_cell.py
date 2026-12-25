import ast
import io
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "colab" / "run_from_json_cell.py"


def load_run_shot():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    run_shot = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "run_shot"
    )
    module = ast.Module(body=[run_shot], type_ignores=[])
    ast.fix_missing_locations(module)
    return module


def fail_extract(*args, **kwargs):
    raise AssertionError("cached shot should not extract frames")


class CachedShotValidationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out_dir = Path(tmp.name)
        mp4 = self.out_dir / "shot_2.mp4"
        mp4.write_bytes(b"0" * 20_000)
        (self.out_dir / "shot_2_first.png").write_bytes(b"png")
        (self.out_dir / "shot_2_last.png").write_bytes(b"png")
        self.namespace = {
            "OUT_DIR": self.out_dir,
            "ONLY_IDS": [],
            "SKIP_EXISTING": False,
            "VCFG": {},
            "SD_CLI": "sd-cli",
            "MODELS": "models",
            "Path": Path,
            "subprocess": subprocess,
            "time": time,
            "extract_first_last_frames": fail_extract,
        }
        exec(compile(load_run_shot(), str(SOURCE), "exec"), self.namespace)
        self.run_shot = self.namespace["run_shot"]

    def shot(self, **extra):
        shot = {"id": "shot_2", "title": "t", "seed": 1, "prompt": "p"}
        shot.update(extra)
        return shot

    def test_cached_shot_rejects_non_boolean_value(self):
        for only_ids, skip_existing in ((["shot_1"], False), ([], True)):
            self.namespace["ONLY_IDS"] = only_ids
            self.namespace["SKIP_EXISTING"] = skip_existing
            with self.assertRaises(ValueError):
                self.run_shot(self.shot(use_prev_last_frame="false"), None)

    def test_only_ids_selection_compares_ids_as_strings(self):
        # 1 and 1.0 write distinct files, so ONLY_IDS = [1] selects only the
        # integer shot; the cached 1.0 shot takes the reuse branch.
        for name in ("1.0.mp4", "1.0_first.png", "1.0_last.png"):
            (self.out_dir / name).write_bytes(b"0" * 20_000)
        self.namespace["ONLY_IDS"] = [1]
        with redirect_stdout(io.StringIO()):
            mp4, _, _, duration = self.run_shot(self.shot(id=1.0), None)
        self.assertEqual(mp4, self.out_dir / "1.0.mp4")
        self.assertEqual(duration, 0.0)

    def test_cached_shot_accepts_boolean_and_omitted_values(self):
        for only_ids, skip_existing in ((["shot_1"], False), ([], True)):
            self.namespace["ONLY_IDS"] = only_ids
            self.namespace["SKIP_EXISTING"] = skip_existing
            for extra in ({"use_prev_last_frame": True}, {"use_prev_last_frame": False}, {}):
                with redirect_stdout(io.StringIO()):
                    mp4, _, _, duration = self.run_shot(self.shot(**extra), None)
                self.assertEqual(mp4, self.out_dir / "shot_2.mp4")
                self.assertEqual(duration, 0.0)


def load_check_unique_output_names():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "check_unique_output_names"
    )
    module = ast.Module(body=[function], type_ignores=[])
    ast.fix_missing_locations(module)
    namespace = {}
    exec(compile(module, str(SOURCE), "exec"), namespace)
    return namespace["check_unique_output_names"]


class OutputNameUniquenessTest(unittest.TestCase):
    def setUp(self):
        self.check = load_check_unique_output_names()

    def test_mixed_type_ids_with_same_output_name_are_rejected(self):
        with self.assertRaises(ValueError) as caught:
            self.check([{"id": 1}, {"id": "1"}])
        self.assertIn("1.mp4", str(caught.exception))

    def test_distinct_output_names_are_accepted(self):
        for ids in (["01", "1"], ["A", "B"], [1, 2]):
            self.check([{"id": sid} for sid in ids])


if __name__ == "__main__":
    unittest.main()
