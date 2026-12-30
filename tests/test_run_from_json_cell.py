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


def load_functions(*names):
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    wanted = set(names)
    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in wanted
    ]
    missing = wanted - {node.name for node in functions}
    if missing:
        raise AssertionError(f"missing functions: {sorted(missing)}")
    module = ast.Module(body=functions, type_ignores=[])
    ast.fix_missing_locations(module)
    return module


def load_run_shot():
    return load_functions("run_shot")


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

    def test_cached_shot_accepts_boolean_and_omitted_values(self):
        for only_ids, skip_existing in ((["shot_1"], False), ([], True)):
            self.namespace["ONLY_IDS"] = only_ids
            self.namespace["SKIP_EXISTING"] = skip_existing
            for extra in ({"use_prev_last_frame": True}, {"use_prev_last_frame": False}, {}):
                with redirect_stdout(io.StringIO()):
                    mp4, _, _, duration = self.run_shot(self.shot(**extra), None)
                self.assertEqual(mp4, self.out_dir / "shot_2.mp4")
                self.assertEqual(duration, 0.0)


class TargetedRedrawPreflightTest(unittest.TestCase):
    def setUp(self):
        self.namespace = {"Path": Path}
        exec(
            compile(
                load_functions(
                    "reusable_shot_mp4",
                    "missing_reusable_shots",
                    "preflight_targeted_redraw",
                ),
                str(SOURCE),
                "exec",
            ),
            self.namespace,
        )
        self.preflight = self.namespace["preflight_targeted_redraw"]
        self.out_dir = Path("/outputs/demo")
        self.shots = [{"id": "ep01_s01"}, {"id": "ep01_s02"}, {"id": "ep01_s03"}]

    def listing(self, *names):
        present = {self.out_dir / name for name in names}
        return lambda path: path in present

    def run_preflight(self, only_ids, exists, process):
        self.preflight(self.shots, only_ids, self.out_dir, exists)
        process()

    def test_missing_later_files_are_reported_before_processing(self):
        started = []
        with self.assertRaises(AssertionError) as raised:
            self.run_preflight(
                ["ep01_s01"],
                self.listing("ep01_s01.mp4"),
                lambda: started.append("generated"),
            )
        self.assertEqual(started, [])
        message = str(raised.exception)
        self.assertIn("ep01_s02", message)
        self.assertIn(str(self.out_dir / "ep01_s02.mp4"), message)
        self.assertIn("ep01_s03", message)
        self.assertIn(str(self.out_dir / "ep01_s03.mp4"), message)

    def test_mixed_selection_requires_only_unselected_mp4s(self):
        started = []
        self.run_preflight(
            ["ep01_s02"],
            self.listing("ep01_s01.mp4", "ep01_s03.mp4"),
            lambda: started.append("processed"),
        )
        self.assertEqual(started, ["processed"])

    def test_present_mp4_does_not_require_cached_frames(self):
        started = []
        self.run_preflight(
            ["ep01_s02"],
            self.listing("ep01_s01.mp4", "ep01_s03.mp4"),
            lambda: started.append("processed"),
        )
        self.assertEqual(started, ["processed"])

    def test_all_selected_does_not_require_reusable_files(self):
        started = []
        self.run_preflight(
            ["ep01_s01", "ep01_s02", "ep01_s03"],
            self.listing(),
            lambda: started.append("processed"),
        )
        self.assertEqual(started, ["processed"])

    def test_empty_selection_skips_preflight(self):
        started = []
        self.run_preflight([], self.listing(), lambda: started.append("processed"))
        self.assertEqual(started, ["processed"])


if __name__ == "__main__":
    unittest.main()
