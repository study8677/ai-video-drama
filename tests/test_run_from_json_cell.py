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


def load_validate_shot_episodes():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    fn = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "validate_shot_episodes"
    )
    module = ast.Module(body=[fn], type_ignores=[])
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


class EpisodeNumberValidationTest(unittest.TestCase):
    def setUp(self):
        ns = {}
        exec(compile(load_validate_shot_episodes(), str(SOURCE), "exec"), ns)
        self.validate_shot_episodes = ns["validate_shot_episodes"]

    def test_accepts_integer_and_omitted_episodes(self):
        self.validate_shot_episodes([{"id": "s1"}, {"id": "s2", "episode": 1}, {"id": "s3", "episode": 2}])

    def test_rejects_string_bool_and_mixed_episode_types(self):
        for bad in ("1", "2", True, False, 0, -1, None):
            with self.assertRaises(ValueError) as ctx:
                self.validate_shot_episodes([{"id": "s1", "episode": 1}, {"id": "s2", "episode": bad}])
            self.assertIn("s2", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
