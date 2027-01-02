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


INIT_IMAGE_MESSAGE = "init_image 必须是首帧图片的路径字符串"


def init_image_errors(errors):
    return [e for e in errors if INIT_IMAGE_MESSAGE in e]


class InitImageValidationTest(unittest.TestCase):
    def test_absent_null_and_legacy_empty_are_accepted(self):
        for value in (), (None,), ("",):
            project = make_project(make_prompt())
            if value:
                project["shots"][0]["init_image"] = value[0]
            errors, _, _ = validate_and_export.validate_project(project)
            self.assertEqual(init_image_errors(errors), [], value)

    def test_path_strings_are_accepted(self):
        for value in ("assets/first.png", "  assets/first.png  ", "首帧/开场.png"):
            project = make_project(make_prompt(f"{validate_and_export.PICTURE_REF_LINE}\n"))
            project["shots"][0]["init_image"] = value
            errors, _, _ = validate_and_export.validate_project(project)
            self.assertEqual(init_image_errors(errors), [], value)

    def test_values_that_are_not_paths_are_rejected(self):
        for value in (True, False, 0, 1, 1.5, [], ["assets/first.png"], {}, {"path": "a.png"}):
            project = make_project(make_prompt())
            project["shots"][0]["init_image"] = value
            errors, _, _ = validate_and_export.validate_project(project)
            self.assertEqual(
                init_image_errors(errors),
                [
                    f"[shot_1] shots[0].{INIT_IMAGE_MESSAGE}，"
                    f"可省略、为 null 或为空字符串，当前为 {value!r}"
                ],
                value,
            )

    def test_whitespace_only_paths_are_rejected(self):
        for value in (" ", "   ", "\t", "\n", "\u3000"):
            project = make_project(make_prompt())
            project["shots"][0]["init_image"] = value
            errors, _, _ = validate_and_export.validate_project(project)
            self.assertEqual(len(init_image_errors(errors)), 1, value)

    def test_every_invalid_shot_is_reported(self):
        project = make_project(make_prompt(), make_prompt())
        project["shots"][0]["init_image"] = 7
        project["shots"][1]["init_image"] = "   "
        errors, _, _ = validate_and_export.validate_project(project)
        self.assertEqual(
            [e.split("]")[0] for e in init_image_errors(errors)], ["[shot_1", "[shot_2"]
        )

    def test_a_repeated_id_still_points_at_the_shot_that_holds_the_field(self):
        # Two shots share the ID, so the ID alone cannot say which init_image is
        # wrong: the position in shots[] has to carry it.
        project = make_project(make_prompt(), make_prompt())
        project["shots"][0]["id"] = "shot_7"
        project["shots"][1]["id"] = "shot_7"
        project["shots"][0]["shot_index"] = 1
        project["shots"][1]["shot_index"] = 3
        project["shots"][0]["init_image"] = 7
        project["shots"][1]["init_image"] = ["assets/first.png"]

        errors, _, _ = validate_and_export.validate_project(project)

        self.assertEqual(
            init_image_errors(errors),
            [
                "[shot_7] shots[0].init_image 必须是首帧图片的路径字符串，"
                "可省略、为 null 或为空字符串，当前为 7",
                "[shot_7] shots[1].init_image 必须是首帧图片的路径字符串，"
                "可省略、为 null 或为空字符串，当前为 ['assets/first.png']",
            ],
        )
        self.assertIn("[shot_7] 镜头 ID 重复", errors)

    def test_the_field_location_follows_a_non_sequential_id(self):
        project = make_project(make_prompt(), make_prompt())
        project["shots"][0]["id"] = "shot_9"
        project["shots"][1]["id"] = "shot_2"
        project["shots"][1]["init_image"] = {"path": "a.png"}

        errors, _, _ = validate_and_export.validate_project(project)

        self.assertEqual(
            [e.split(" ")[0] + " " + e.split(" ")[1] for e in init_image_errors(errors)],
            ["[shot_2] shots[1].init_image"],
        )

    def test_a_valid_positive_fixture_reports_no_errors(self):
        # The shipped projects are the positive fixtures: nothing about them is
        # reported, so the new location only shows up on real mistakes.
        projects = sorted((ROOT / "projects").glob("*/episodes.json"))
        self.assertTrue(projects)
        for path in projects:
            data = json.loads(path.read_text(encoding="utf-8"))
            errors, _, rows = validate_and_export.validate_project(data)
            self.assertEqual(errors, [], path)
            self.assertEqual(len(rows), len(data["shots"]), path)

        picture_prompt = make_prompt(validate_and_export.PICTURE_REF_LINE + "\n")
        with_path = make_project(picture_prompt)
        with_path["shots"][0]["init_image"] = "assets/first.png"
        errors, _, _ = validate_and_export.validate_project(with_path)
        self.assertEqual(errors, [])

    def test_a_rejected_path_does_not_expect_a_picture(self):
        # An unusable path is not a reason to demand a <Picture 1> declaration.
        project = make_project(make_prompt())
        project["shots"][0]["init_image"] = ["assets/first.png"]
        errors, _, _ = validate_and_export.validate_project(project)
        self.assertEqual(len(init_image_errors(errors)), 1)
        self.assertEqual([e for e in errors if "<Picture 1>" in e], [])

    def test_an_unsupported_path_stops_the_export_without_writing(self):
        with tempfile.TemporaryDirectory() as td:
            json_path = Path(td) / "episodes.json"
            md_path = Path(td) / "03_\u5206\u955c\u811a\u672c.md"
            project = make_project(make_prompt(VALID_TWO))
            project["shots"][0]["init_image"] = {"path": "a.png"}
            json_path.write_text(json.dumps(project), encoding="utf-8")
            md_path.write_text("kept", encoding="utf-8")

            argv = [str(SCRIPT), str(json_path), "--sync-md"]
            out = io.StringIO()
            code = None
            with mock.patch.object(sys, "argv", argv), redirect_stdout(out):
                try:
                    validate_and_export.main()
                except SystemExit as exit_:
                    code = exit_.code

            self.assertEqual(code, 1)
            self.assertIn("init_image", out.getvalue())
            self.assertEqual(md_path.read_text(encoding="utf-8"), "kept")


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
