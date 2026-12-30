import ast
import io
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "colab" / "run_from_json_cell.py"


def load_run_shot():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in {"resolve_steps", "run_shot"}
    ]
    module = ast.Module(body=functions, type_ignores=[])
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


    def test_invalid_effective_steps_fail_before_cached_shot_reuse(self):
        for only_ids, skip_existing in ((["shot_1"], False), ([], True)):
            self.namespace["ONLY_IDS"] = only_ids
            self.namespace["SKIP_EXISTING"] = skip_existing
            for level in ("global", "shot"):
                for value in (None, True, False, 0, -1, 1.5, 2.0, "20"):
                    with self.subTest(level=level, value=value, only_ids=only_ids):
                        self.namespace["VCFG"] = {"steps": value if level == "global" else 20}
                        shot = self.shot(**({"steps": value} if level == "shot" else {}))
                        with self.assertRaisesRegex(ValueError, r"shot_2.*steps"):
                            self.run_shot(shot, None)

    def test_effective_steps_are_forwarded_to_renderer(self):
        # Stop as soon as the real command is constructed. Never launch a
        # model, ffmpeg or GPU workload.
        class CommandCaptured(Exception):
            pass

        for global_config, extra, expected in (
            ({}, {}, "20"),
            ({"steps": 32}, {}, "32"),
            ({"steps": None}, {"steps": 1}, "1"),
        ):
            self.namespace["VCFG"] = global_config
            with mock.patch.object(subprocess, "Popen", side_effect=CommandCaptured) as popen, \
                    redirect_stdout(io.StringIO()):
                with self.assertRaises(CommandCaptured):
                    self.run_shot(self.shot(**extra), None)
            command = popen.call_args.args[0]
            self.assertEqual(command[command.index("--steps") + 1], expected)


if __name__ == "__main__":
    unittest.main()
