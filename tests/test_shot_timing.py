import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.validate_and_export import render_storyboard_md, validate_project


def project(**config):
    return {
        "project_name": "Test", "project_slug": "test", "style_prefix": "",
        "video_config": config, "characters": [{"code": "S1"}],
        "shots": [{
            "id": "A", "episode": 1, "shot_index": 1, "title": "Test",
            "scene_id": "room", "seed": 1, "use_prev_last_frame": False,
            "prompt": "integrated_multimodal_description: [Shot 1]\noverall_soundscape:\nnon_diegetic_music:",
        }],
    }


class ShotTimingTests(unittest.TestCase):
    def test_invalid_config_even_with_shot_override(self):
        for field in ("fps", "video_frames"):
            for value in (0, -1, None, True):
                with self.subTest(field=field, value=value):
                    data = project(**{field: value})
                    data["shots"][0]["video_frames"] = 48
                    errors, _, rows = validate_project(data)
                    self.assertIn(f"video_config.{field}", " ".join(errors))
                    self.assertEqual(rows, [])

    def test_bad_override_identifies_shot_and_skips_its_duration(self):
        for value in (0, -1):
            with self.subTest(value=value):
                data = project()
                data["shots"].append(dict(data["shots"][0], id="B", shot_index=2, video_frames=value))
                errors, _, rows = validate_project(data)
                self.assertIn("[B] video_frames", " ".join(errors))
                self.assertEqual([row["id"] for row in rows], ["A"])

    def test_defaults_and_override(self):
        data = project()
        data["shots"].append(dict(data["shots"][0], id="B", shot_index=2, video_frames=48))
        errors, _, rows = validate_project(data)
        self.assertEqual(errors, [])
        self.assertEqual([row["dur"] for row in rows], [124 / 24, 2.0])

    def test_explicit_config(self):
        errors, _, rows = validate_project(project(fps=24, video_frames=48))
        self.assertEqual(errors, [])
        self.assertEqual(rows[0]["dur"], 2.0)

    def test_invalid_timing_in_defaults_and_overrides(self):
        cases = (
            ("video_frames", 0.5), ("video_frames", 10**400),
            ("fps", 0), ("fps", True), ("fps", 1e-308), ("fps", 1e-306),
        )
        for field, value in cases:
            for override in (False, True):
                with self.subTest(field=field, value=value, override=override):
                    data = project()
                    target = data["shots"][0] if override else data["video_config"]
                    target[field] = value
                    errors, _, rows = validate_project(data)
                    self.assertIn("[A]" if override else "video_config", " ".join(errors))
                    self.assertEqual(rows, [])

    def test_bad_timing_keeps_independent_prompt_errors(self):
        data = project()
        shot = data["shots"][0]
        shot["video_frames"] = 0
        shot["prompt"] = shot["prompt"].replace("overall_soundscape:", "")
        errors, _, rows = validate_project(data)
        self.assertIn("[A] video_frames", " ".join(errors))
        self.assertIn("overall_soundscape:", " ".join(errors))
        self.assertEqual(rows, [])

    def test_shot_fps_controls_dialogue_limits_and_storyboard_total(self):
        data = project(fps=24, video_frames=48)
        second = dict(data["shots"][0], id="B", shot_index=2, fps=12)
        second["prompt"] += "\n<d>[Chinese] " + "字" * 12 + "</d>"
        data["shots"].append(second)
        errors, warnings, rows = validate_project(data)
        self.assertEqual((errors, warnings), ([], []))
        self.assertEqual([r["dur"] for r in rows], [2.0, 4.0])
        self.assertIn("`6.0s`", render_storyboard_md(data))

    def test_invalid_timing_preserves_existing_storyboard(self):
        script = Path(__file__).resolve().parents[1] / "scripts" / "validate_and_export.py"
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "episodes.json"
            output = Path(tmp) / "03_分镜脚本.md"
            output.write_bytes(b"existing storyboard")
            data = project()
            data["shots"][0]["fps"] = 0
            source.write_text(json.dumps(data), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-X", "utf8", str(script), str(source), "--sync-md"],
                capture_output=True, encoding="utf-8",
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("[A] fps", result.stdout)
            self.assertEqual(output.read_bytes(), b"existing storyboard")
