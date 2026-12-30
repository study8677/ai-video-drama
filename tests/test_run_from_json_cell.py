import ast
import io
import json
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock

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

    def test_cached_shot_accepts_boolean_and_omitted_values(self):
        for only_ids, skip_existing in ((["shot_1"], False), ([], True)):
            self.namespace["ONLY_IDS"] = only_ids
            self.namespace["SKIP_EXISTING"] = skip_existing
            for extra in ({"use_prev_last_frame": True}, {"use_prev_last_frame": False}, {}):
                with redirect_stdout(io.StringIO()):
                    mp4, _, _, duration = self.run_shot(self.shot(**extra), None)
                self.assertEqual(mp4, self.out_dir / "shot_2.mp4")
                self.assertEqual(duration, 0.0)


class TransitionTimingTest(unittest.TestCase):
    def run_pipeline(self, shots, config):
        # Execute the record loop and concatenation only, without Colab or media.
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        body = [
            node for node in tree.body
            if (isinstance(node, ast.FunctionDef) and node.name == "concat_shots")
            or (isinstance(node, ast.For) and isinstance(node.iter, ast.Name)
                and node.iter.id == "SHOTS")
        ]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        namespace = {
            "Path": Path, "OUT_DIR": Path(tmp.name), "json": json,
            "VCFG": config, "SHOTS": shots, "results": [], "prev_last": None,
            "run_shot": Mock(return_value=("shot.mp4", "first.png", "last.png", 0.0)),
            "subprocess": Mock(),
        }
        exec(compile(ast.Module(body=body, type_ignores=[]), str(SOURCE), "exec"), namespace)
        namespace["concat_shots"](namespace["results"], Path("out.mp4"), **config)
        cmd = namespace["subprocess"].run.call_args.args[0]
        return namespace["results"], cmd[cmd.index("-filter_complex") + 1]

    def test_incoming_fps_controls_both_streams(self):
        records, filters = self.run_pipeline([
            {"id": "a", "title": "a", "use_prev_last_frame": True},
            {"id": "b", "title": "b", "use_prev_last_frame": True, "fps": 50},
            {"id": "c", "title": "c", "use_prev_last_frame": True},
            {"id": "d", "title": "d", "use_prev_last_frame": False, "fps": 50},
        ], {"fps": 25})
        self.assertIn("[1:v]trim=start=0.02,setpts", filters)
        self.assertIn("[1:a]atrim=start=0.02,asetpts", filters)
        self.assertIn("[2:v]trim=start=0.04,setpts", filters)
        self.assertIn("[2:a]atrim=start=0.04,asetpts", filters)
        for i in (0, 3):
            self.assertIn(f"[{i}:v]setpts", filters)
            self.assertIn(f"[{i}:a]asetpts", filters)
        self.assertEqual([r.get("fps") for r in records], [25, 50, 25, 50])

    def test_default_fps(self):
        records, filters = self.run_pipeline([
            {"id": "a", "title": "a"},
            {"id": "b", "title": "b", "use_prev_last_frame": True},
        ], {})
        self.assertIn("[1:v]trim=start=0.042,setpts", filters)
        self.assertIn("[1:a]atrim=start=0.042,asetpts", filters)
        self.assertEqual([r.get("fps") for r in records], [24, 24])


if __name__ == "__main__":
    unittest.main()
