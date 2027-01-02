import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_validate_and_export import (
    SCRIPT,
    VALID_TWO,
    make_project,
    make_prompt,
    validate_and_export,
)


class StoryboardPromptFenceTest(unittest.TestCase):
    def test_fence_contains_backtick_runs_and_indented_lines(self):
        # Every run from three to eight must fit inside the generated block.
        for run_length in range(3, 9):
            for indent in ("", "   ", "    ", "\t"):
                with self.subTest(run_length=run_length, indent=indent):
                    inner = "`" * run_length
                    prompt = make_prompt(
                        f"{indent}{inner}python\n  example\n{indent}{inner}  "
                    )
                    project = make_project(prompt)
                    self.assertEqual(validate_and_export.validate_project(project)[0], [])
                    md = validate_and_export.render_storyboard_md(project)
                    outer = "`" * (run_length + 1)
                    self.assertIn(f"\n{outer}text\n{prompt}\n{outer}\n", md)

    def test_longest_run_can_be_between_shorter_runs(self):
        prompt = make_prompt("```\nstart\n````````\n  middle\n````")
        md = validate_and_export.render_storyboard_md(make_project(prompt))
        self.assertIn(f"\n`````````text\n{prompt}\n`````````\n", md)

    def test_ordinary_inline_backticks_keep_three_backtick_fence(self):
        for body in ("A quiet room.", "Use `camera` and ``angle``."):
            with self.subTest(body=body):
                prompt = "\n  " + make_prompt(body) + "  \n\t"
                md = validate_and_export.render_storyboard_md(make_project(prompt))
                self.assertIn(f"\n```text\n{prompt.strip()}\n```\n", md)

    def test_multiple_shots_and_existing_dialogue_overview(self):
        normal = make_prompt(VALID_TWO)
        first_prompt = make_prompt(VALID_TWO, "```\nfirst\n```")
        second_prompt = make_prompt(VALID_TWO, "````````\nsecond\n````````")
        project = make_project(first_prompt, second_prompt, normal)
        project["shots"][0]["dialogue_zh"] = "明确台词"
        control = make_project(normal, normal, normal)
        control["shots"][0]["dialogue_zh"] = "明确台词"
        md = validate_and_export.render_storyboard_md(project)
        unchanged = validate_and_export.render_storyboard_md(control)
        # Neither the overview nor the metadata preceding each prompt change.
        self.assertEqual(
            md.split("\n## shot_1", 1)[0],
            unchanged.split("\n## shot_1", 1)[0],
        )
        for number in (1, 2, 3):
            heading = f"\n## shot_{number}｜test shot"
            self.assertEqual(
                md.split(heading, 1)[1].split("\n```", 1)[0],
                unchanged.split(heading, 1)[1].split("\n```", 1)[0],
            )
        for number, prompt, length in (
            (1, first_prompt, 4), (2, second_prompt, 9)
        ):
            outer = "`" * length
            self.assertIn(
                f"\n{outer}text\n{prompt}\n{outer}\n\n## shot_{number + 1}｜test shot",
                md,
            )
        self.assertTrue(md.endswith(f"\n```text\n{normal}\n```\n"))

    def test_cli_sync_preserves_prompt_whitespace_and_following_heading(self):
        prompt = "  \n" + make_prompt("`````\n  a\n\n  b \t\n`````") + " \n"
        second = make_prompt()
        data = make_project(prompt, second)
        with tempfile.TemporaryDirectory() as td:
            json_path = Path(td) / "episodes.json"
            original = json.dumps(data, ensure_ascii=False).encode("utf-8")
            json_path.write_bytes(original)
            result = subprocess.run(
                [sys.executable, "-X", "utf8", str(SCRIPT), str(json_path), "--sync-md"],
                capture_output=True, encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json_path.read_bytes(), original)
            md = (Path(td) / "03_分镜脚本.md").read_text(encoding="utf-8")
            self.assertIn(
                f"\n``````text\n{prompt.strip()}\n``````\n\n## shot_2｜test shot",
                md,
            )
            self.assertTrue(md.endswith(f"\n```text\n{second}\n```\n"))


if __name__ == "__main__":
    unittest.main()
