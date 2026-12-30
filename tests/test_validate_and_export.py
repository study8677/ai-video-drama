import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "validate_and_export.py"

spec = importlib.util.spec_from_file_location("validate_and_export", SCRIPT)
validate_and_export = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validate_and_export)

CJK_2 = "\u4f60\u597d"
CJK_30 = "\u5b57" * 30
VALID_TWO = f"<d>[Chinese] {CJK_2}</d>"
MALFORMED_NO_CLOSE = f"<d>[Chinese] {CJK_30}"
MALFORMED_NO_LANG = f"<d>{CJK_30}</d>"


def make_prompt(*dialogue_blocks):
    body = "\n".join(dialogue_blocks)
    return (
        "integrated_multimodal_description:\n"
        "[Shot 1] A quiet room.\n"
        f"{body}\n"
        "overall_soundscape:\nRoom tone only.\n"
        "non_diegetic_music:\nNone."
    )


def make_project(*prompts):
    return {
        "project_name": "test",
        "project_slug": "test",
        "style_prefix": "test",
        "video_config": {
            "fps": 24,
            "video_frames": 124,
            "width": 864,
            "height": 480,
        },
        "characters": [{"code": "S1"}],
        "shots": [
            {
                "id": f"shot_{i}",
                "episode": 1,
                "shot_index": i,
                "title": "test shot",
                "scene_id": "scene_1",
                "seed": i,
                "use_prev_last_frame": False,
                "prompt": prompt,
            }
            for i, prompt in enumerate(prompts, start=1)
        ],
    }


class MalformedDialogueTest(unittest.TestCase):
    def test_malformed_block_alone_is_rejected(self):
        for block in (MALFORMED_NO_CLOSE, MALFORMED_NO_LANG):
            errors, _, _ = validate_and_export.validate_project(
                make_project(make_prompt(block))
            )
            self.assertTrue(errors)

    def test_malformed_block_beside_valid_block_is_rejected(self):
        for malformed in (MALFORMED_NO_CLOSE, MALFORMED_NO_LANG):
            for blocks in ((VALID_TWO, malformed), (malformed, VALID_TWO)):
                errors, _, _ = validate_and_export.validate_project(
                    make_project(make_prompt(*blocks))
                )
                self.assertTrue(errors, blocks)

    def test_valid_multi_block_counting_unchanged(self):
        prompt = make_prompt(VALID_TWO, f"<d>[Chinese] {CJK_2}</d>")
        errors, warnings, rows = validate_and_export.validate_project(
            make_project(prompt)
        )
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])
        self.assertEqual(rows[0]["cjk"], 4)

    def test_dialogue_free_shot_unchanged(self):
        errors, warnings, rows = validate_and_export.validate_project(
            make_project(make_prompt())
        )
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])
        self.assertEqual(rows[0]["cjk"], 0)

    def test_corrected_block_hits_character_limit(self):
        prompt = make_prompt(VALID_TWO, f"<d>[Chinese] {CJK_30}</d>")
        errors, _, _ = validate_and_export.validate_project(make_project(prompt))
        self.assertTrue(errors)

    def test_main_skips_markdown_sync_on_validation_error(self):
        with tempfile.TemporaryDirectory() as td:
            json_path = Path(td) / "episodes.json"
            md_path = Path(td) / "03_\u5206\u955c\u811a\u672c.md"
            data = make_project(make_prompt(VALID_TWO, MALFORMED_NO_CLOSE))
            json_path.write_text(json.dumps(data), encoding="utf-8")
            argv = [str(SCRIPT), str(json_path), "--sync-md"]
            with mock.patch.object(sys, "argv", argv), \
                    redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    validate_and_export.main()
            self.assertEqual(ctx.exception.code, 1)
            self.assertFalse(md_path.exists())

    def test_main_syncs_markdown_for_valid_project(self):
        with tempfile.TemporaryDirectory() as td:
            json_path = Path(td) / "episodes.json"
            md_path = Path(td) / "03_\u5206\u955c\u811a\u672c.md"
            json_path.write_text(
                json.dumps(make_project(make_prompt(VALID_TWO))),
                encoding="utf-8",
            )
            argv = [str(SCRIPT), str(json_path), "--sync-md"]
            with mock.patch.object(sys, "argv", argv), \
                    redirect_stdout(io.StringIO()):
                validate_and_export.main()
            self.assertTrue(md_path.is_file())
            self.assertIn("[Shot 1]", md_path.read_text(encoding="utf-8"))


class UsePrevLastFrameValidationTest(unittest.TestCase):
    def test_boolean_values_are_accepted(self):
        for value in (True, False):
            followup = make_prompt()
            if value:
                followup = (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> "
                    "(from [Shot 1]) is fully referenced.\n" + followup
                )
            project = make_project(make_prompt(), followup)
            project["shots"][1]["use_prev_last_frame"] = value
            errors, _, _ = validate_and_export.validate_project(project)
            self.assertEqual(errors, [])

    def test_non_boolean_values_are_rejected(self):
        for value in ("false", "true", "", 0, 1, None, [], {}):
            project = make_project(make_prompt())
            project["shots"][0]["use_prev_last_frame"] = value
            errors, _, _ = validate_and_export.validate_project(project)
            self.assertTrue(
                any("shot_1" in e and "use_prev_last_frame" in e for e in errors),
                (value, errors),
            )

    def test_omitted_field_still_reports_missing_required_key(self):
        project = make_project(make_prompt())
        del project["shots"][0]["use_prev_last_frame"]
        errors, _, _ = validate_and_export.validate_project(project)
        self.assertTrue(
            any("use_prev_last_frame" in e and "缺少必填字段" in e for e in errors),
            errors,
        )


class PromptTypeValidationTest(unittest.TestCase):
    def test_non_string_prompts_report_error_and_continue_other_checks(self):
        project = make_project(
            make_prompt(), None, 17, True, [], {}, make_prompt(VALID_TWO),
            make_prompt(MALFORMED_NO_CLOSE),
        )

        errors, warnings, rows = validate_and_export.validate_project(project)

        type_errors = [error for error in errors if "prompt 必须是文本字符串" in error]
        self.assertEqual(
            [error.split("]")[0].lstrip("[") for error in type_errors],
            ["shot_2", "shot_3", "shot_4", "shot_5", "shot_6"],
        )
        # A bad type gives one error, not a list of missing sections too.
        self.assertEqual(
            [error for error in errors if "shot_2" in error], type_errors[:1]
        )
        self.assertFalse(
            [error for error in errors if "shot_1" in error or "shot_7" in error]
        )
        project["shots"][1].pop("title")
        errors, warnings, rows = validate_and_export.validate_project(project)
        self.assertTrue(
            any("shot_2" in error and "缺少必填字段: title" in error
                for error in errors),
            errors,
        )
        self.assertTrue(any("shot_8" in error for error in errors), errors)
        self.assertEqual(len(rows), 8)
        self.assertEqual(rows[6]["cjk"], 2)
        self.assertEqual(rows[7]["cjk"], 0)
        self.assertIsInstance(warnings, list)

    def test_main_preserves_markdown_on_non_string_prompt(self):
        with tempfile.TemporaryDirectory() as td:
            json_path = Path(td) / "episodes.json"
            md_path = Path(td) / "03_分镜脚本.md"
            original_md = "existing storyboard\n"
            md_path.write_text(original_md, encoding="utf-8")
            data = make_project(make_prompt())
            data["shots"][0]["prompt"] = None
            json_path.write_text(json.dumps(data), encoding="utf-8")
            argv = [str(SCRIPT), str(json_path), "--sync-md"]
            with mock.patch.object(sys, "argv", argv), \
                    redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    validate_and_export.main()
            self.assertEqual(ctx.exception.code, 1)
            self.assertEqual(md_path.read_text(encoding="utf-8"), original_md)


if __name__ == "__main__":
    unittest.main()
