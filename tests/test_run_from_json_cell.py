import ast
import io
import re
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


class ProgressFilterTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out_dir = Path(tmp.name)
        self.namespace = {
            "OUT_DIR": self.out_dir,
            "ONLY_IDS": [],
            "SKIP_EXISTING": False,
            "VCFG": {},
            "SD_CLI": "sd-cli",
            "MODELS": "models",
            "Path": Path,
            "re": re,
            "subprocess": subprocess,
            "time": time,
            "extract_first_last_frames": lambda *args, **kwargs: None,
        }
        exec(compile(load_run_shot(), str(SOURCE), "exec"), self.namespace)
        self.run_shot = self.namespace["run_shot"]

    def run_with_lines(self, lines, *, shot_id="shot_1", shot_extra=None, vcfg=None):
        self.namespace["VCFG"] = {} if vcfg is None else dict(vcfg)
        shot = {"id": shot_id, "title": "t", "seed": 1, "prompt": "p"}
        if shot_extra:
            shot.update(shot_extra)
        recorded = {}
        avi_path = self.out_dir / f"{shot_id}.avi"

        class FakeProc:
            def __init__(self, cmd, **kwargs):
                recorded["cmd"] = cmd
                self.stdout = io.StringIO("".join(lines))

            def wait(self):
                avi_path.write_bytes(b"avi")
                return 0

        buf = io.StringIO()
        with mock.patch.object(subprocess, "Popen", FakeProc), \
                mock.patch.object(subprocess, "run", return_value=None), \
                redirect_stdout(buf):
            self.run_shot(shot, None)

        all_lines = buf.getvalue().splitlines(True)
        self.assertTrue(
            any(line.startswith(f"[{shot_id}] sd-cli exit=0 ") for line in all_lines),
            all_lines,
        )
        filtered = [
            line for line in all_lines
            if line.startswith(f"[{shot_id}] ")
            and not line.startswith(f"[{shot_id}] sd-cli exit=")
        ]
        steps_arg = recorded["cmd"][recorded["cmd"].index("--steps") + 1]
        return filtered, steps_arg

    def test_milestones_for_effective_step_counts(self):
        cases = [
            (1, [1]),
            (2, [1, 2]),
            (3, [1, 2, 3]),
            (20, [1, 10, 20]),
            (31, [1, 16, 31]),
            (32, [1, 16, 32]),
            (200, [1, 100, 200]),
        ]
        for total, expected_steps in cases:
            with self.subTest(total=total):
                lines = [f"  |==| {i}/{total} - 1.0s/it\n" for i in range(1, total + 1)]
                filtered, steps_arg = self.run_with_lines(
                    lines,
                    shot_extra={"steps": total},
                )
                self.assertEqual(steps_arg, str(total))
                self.assertEqual(
                    filtered,
                    [f"[shot_1]   |==| {i}/{total} - 1.0s/it\n" for i in expected_steps],
                )

    def test_effective_steps_precedence_and_string_value(self):
        lines = [
            "  |==| 1/20 - 1.0s/it\n",
            "  |==| 10/20 - 1.0s/it\n",
            "  |==| 20/20 - 1.0s/it\n",
            "  |==| 1/31 - 1.0s/it\n",
            "  |==| 15/31 - 1.0s/it\n",
            "  |==| 16/31 - 1.0s/it\n",
            "  |==| 31/31 - 1.0s/it\n",
            "  |==| 1/32 - 1.0s/it\n",
            "  |==| 16/32 - 1.0s/it\n",
            "  |==| 32/32 - 1.0s/it\n",
            "  |==| 1/200 - 1.0s/it\n",
            "  |==| 100/200 - 1.0s/it\n",
            "  |==| 200/200 - 1.0s/it\n",
        ]
        default_filtered, default_arg = self.run_with_lines(lines)
        self.assertEqual(default_arg, "20")
        self.assertEqual(
            default_filtered,
            [
                "[shot_1]   |==| 1/20 - 1.0s/it\n",
                "[shot_1]   |==| 10/20 - 1.0s/it\n",
                "[shot_1]   |==| 20/20 - 1.0s/it\n",
            ],
        )

        vcfg_filtered, vcfg_arg = self.run_with_lines(lines, vcfg={"steps": 32})
        self.assertEqual(vcfg_arg, "32")
        self.assertEqual(
            vcfg_filtered,
            [
                "[shot_1]   |==| 1/32 - 1.0s/it\n",
                "[shot_1]   |==| 16/32 - 1.0s/it\n",
                "[shot_1]   |==| 32/32 - 1.0s/it\n",
            ],
        )

        shot_filtered, shot_arg = self.run_with_lines(
            lines,
            shot_extra={"steps": 31},
            vcfg={"steps": 20},
        )
        self.assertEqual(shot_arg, "31")
        self.assertEqual(
            shot_filtered,
            [
                "[shot_1]   |==| 1/31 - 1.0s/it\n",
                "[shot_1]   |==| 16/31 - 1.0s/it\n",
                "[shot_1]   |==| 31/31 - 1.0s/it\n",
            ],
        )

        str_filtered, str_arg = self.run_with_lines(
            lines,
            shot_extra={"steps": "200"},
            vcfg={"steps": 20},
        )
        self.assertEqual(str_arg, "200")
        self.assertEqual(
            str_filtered,
            [
                "[shot_1]   |==| 1/200 - 1.0s/it\n",
                "[shot_1]   |==| 100/200 - 1.0s/it\n",
                "[shot_1]   |==| 200/200 - 1.0s/it\n",
            ],
        )

    def test_rejects_partial_substring_and_embedded_counters(self):
        false_positives = [
            "  |==| 11/20 - 4.0s/it\n",
            "  |==| 21/20 - 4.0s/it\n",
            "  |==| 1/200 - 4.0s/it\n",
            "  |==| 1/205 - 4.0s/it\n",
            "  |==| 110/20 - 4.0s/it\n",
            "  |==| 10/200 - 4.0s/it\n",
            "  |==| 120/20 - 4.0s/it\n",
            "  |==| 20/200 - 4.0s/it\n",
            "  |==| 01/20 - 4.0s/it\n",
            "  |==| a1/20 - 4.0s/it\n",
            "  |==| 1/20a - 4.0s/it\n",
            "  |==| s1/20 - 4.0s/it\n",
            "  |==| 1/20_tmp - 4.0s/it\n",
            "  |==| 0.1/20 - 4.0s/it\n",
            "  |==| 1/20.5 - 4.0s/it\n",
            "  date 2026/1/20\n",
            "  ratio 1/20/2026\n",
        ]
        valid_lines = [
            "1/20\n",
            "[10/20] ok\n",
            "step=20/20.\n",
            "进度1/20完成\n",
            "| 10/20 | 3.5s/it\n",
            "(20/20)\n",
        ]
        filtered, _ = self.run_with_lines(false_positives + valid_lines, shot_extra={"steps": 20})
        self.assertEqual(filtered, [f"[shot_1] {line}" for line in valid_lines])

    def test_rejects_partial_counters_for_1_and_200_steps(self):
        one_false = [
            "  |==| 0/1 - 1.0s/it\n",
            "  |==| 11/1 - 1.0s/it\n",
            "  |==| 1/10 - 1.0s/it\n",
            "  |==| 1/100 - 1.0s/it\n",
            "  |==| 01/1 - 1.0s/it\n",
            "  |==| 1/20 - 1.0s/it\n",
            "  |==| 20/20 - 1.0s/it\n",
        ]
        one_valid = ["  |==| 1/1 - 1.0s/it\n"]
        filtered_one, _ = self.run_with_lines(one_false + one_valid, shot_extra={"steps": 1})
        self.assertEqual(filtered_one, [f"[shot_1] {line}" for line in one_valid])

        two_hundred_false = [
            "  |==| 10/200 - 1.0s/it\n",
            "  |==| 20/200 - 1.0s/it\n",
            "  |==| 1100/200 - 1.0s/it\n",
            "  |==| 1/2000 - 1.0s/it\n",
            "  |==| 200/2000 - 1.0s/it\n",
            "  |==| 100/200.5 - 1.0s/it\n",
        ]
        two_hundred_valid = [
            "  |==| 1/200 - 1.0s/it\n",
            "  |==| 100/200 - 1.0s/it\n",
            "  |==| 200/200 - 1.0s/it\n",
        ]
        filtered_200, _ = self.run_with_lines(
            two_hundred_false + two_hundred_valid,
            shot_extra={"steps": 200},
        )
        self.assertEqual(filtered_200, [f"[shot_1] {line}" for line in two_hundred_valid])

    def test_preserves_keywords_and_single_line_emission(self):
        lines = [
            "building condition graph\n",
            "start sampling\n",
            "sampling 1/1 completed\n",
            "loading tensor 3/9\n",
            "error: minor warning\n",
            "Error: retry\n",
            "ERROR: fatal\n",
            "save result to out.avi\n",
        ]
        expected = [line for line in lines if "loading tensor" not in line]
        filtered, _ = self.run_with_lines(lines, shot_extra={"steps": 1})
        self.assertEqual(filtered, [f"[shot_1] {line}" for line in expected])

    def test_non_positive_or_non_integer_steps_do_not_crash_progress_filter(self):
        lines = [
            "  |==| 1/20 - 1.0s/it\n",
            "  |==| 1/1 - 1.0s/it\n",
            "  |==| 1/0 - 1.0s/it\n",
            "error: bad steps\n",
            "completed\n",
        ]
        for bad_steps in (0, -5, "abc", None, True, False, 20.5, "1_000"):
            with self.subTest(steps=bad_steps):
                filtered, _ = self.run_with_lines(lines, shot_extra={"steps": bad_steps})
                self.assertEqual(
                    filtered,
                    [
                        "[shot_1] error: bad steps\n",
                        "[shot_1] completed\n",
                    ],
                )


if __name__ == "__main__":
    unittest.main()
