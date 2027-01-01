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
CJK_12 = "\u5b57" * 12
CJK_24 = "\u5b57" * 24
CJK_30 = "\u5b57" * 30
EXT_A = "\u3400"
EXT_B = "\U00020bb7"
EXT_I = "\U0002ebf0"
EXT_J = "\U000323b0"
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


class ExtendedIdeographTest(unittest.TestCase):
    def test_each_ideograph_counts_once(self):
        for text, expected in (
            (CJK_2, 2),
            (EXT_A, 1),
            (EXT_B, 1),
            (EXT_I, 1),
            (EXT_J, 1),
            (CJK_2 + EXT_B + EXT_A, 4),
        ):
            self.assertEqual(validate_and_export.count_cjk(text), expected, text)

    def test_punctuation_latin_and_emoji_are_not_counted(self):
        self.assertEqual(validate_and_export.count_cjk("Hello, " + CJK_2 + "\uff01\U0001f642 123"), 2)
        self.assertEqual(validate_and_export.count_cjk(EXT_I + "\uff0c" + EXT_J + "\U0001f642!"), 2)

    def test_twenty_four_characters_pass_and_the_twenty_fifth_fails(self):
        prompt = make_prompt(f"<d>[Chinese] {CJK_24}</d>")
        errors, _, rows = validate_and_export.validate_project(make_project(prompt))
        self.assertEqual(errors, [])
        self.assertEqual(rows[0]["cjk"], 24)

        prompt = make_prompt(f"<d>[Chinese] {CJK_24}{EXT_A}</d>")
        errors, _, rows = validate_and_export.validate_project(make_project(prompt))
        self.assertTrue(errors)
        self.assertIn("25", errors[0])
        self.assertEqual(rows[0]["cjk"], 25)

    def test_the_last_two_extensions_reach_the_same_limits(self):
        # Extension I and J are the newest blocks of Unified ideographs, and
        # both sit above the ranges that end at extension B.
        for name, ideograph in (("I", EXT_I), ("J", EXT_J)):
            prompt = make_prompt(f"<d>[Chinese] {ideograph * 24}</d>")
            errors, _, rows = validate_and_export.validate_project(make_project(prompt))
            self.assertEqual(errors, [], name)
            self.assertEqual(rows[0]["cjk"], 24, name)

            prompt = make_prompt(f"<d>[Chinese] {ideograph * 25}</d>")
            errors, _, rows = validate_and_export.validate_project(make_project(prompt))
            self.assertTrue(errors, name)
            self.assertIn("25", errors[0], name)
            self.assertEqual(rows[0]["cjk"], 25, name)

    def test_the_count_adds_up_over_several_dialogue_blocks(self):
        prompt = make_prompt(f"<d>[Chinese] {CJK_12}</d>", f"<d>[Chinese] {CJK_12}{EXT_B}</d>")
        errors, _, rows = validate_and_export.validate_project(make_project(prompt))
        self.assertTrue(errors)
        self.assertEqual(rows[0]["cjk"], 25)

    def test_an_invalid_shot_does_not_overwrite_the_markdown(self):
        with tempfile.TemporaryDirectory() as td:
            json_path = Path(td) / "episodes.json"
            md_path = Path(td) / "03_\u5206\u955c\u811a\u672c.md"
            md_path.write_text("OLD", encoding="utf-8")
            data = make_project(make_prompt(f"<d>[Chinese] {CJK_24}{EXT_A}</d>"))
            json_path.write_text(json.dumps(data), encoding="utf-8")
            argv = [str(SCRIPT), str(json_path), "--sync-md"]
            with mock.patch.object(sys, "argv", argv), \
                    redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    validate_and_export.main()
            self.assertEqual(ctx.exception.code, 1)
            self.assertEqual(md_path.read_text(encoding="utf-8"), "OLD")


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


if __name__ == "__main__":
    unittest.main()
