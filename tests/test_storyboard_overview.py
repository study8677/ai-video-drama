import html
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from validate_and_export import render_storyboard_md  # noqa: E402


def _split_md_row(row: str) -> list[str]:
    """Split a GFM table row on pipes preceded by an even number of backslashes."""
    assert row.startswith("|") and row.endswith("|"), f"Not a table row: {row!r}"
    inner = row[1:-1]
    cells: list[str] = []
    start = 0
    for i, ch in enumerate(inner):
        if ch != "|":
            continue
        backslashes = len(inner[:i]) - len(inner[:i].rstrip("\\"))
        if backslashes % 2 == 0:
            cells.append(inner[start:i])
            start = i + 1
    cells.append(inner[start:])
    return cells


def _unescape_gfm_cell(cell: str) -> str:
    """Undo GFM table-cell pipe escaping (pairs of backslashes before '|' and '\\|')."""
    return re.sub(r"(\\*)\|", lambda m: m.group(1)[: len(m.group(1)) // 2] + "|", cell.strip())


def _render_gfm_code_cell(cell: str) -> str:
    """Render the text content of a GFM table cell formatted with backticks or <code>."""
    stripped = cell.strip()
    if stripped.startswith("<code>") and stripped.endswith("</code>"):
        return html.unescape(stripped[len("<code>") : -len("</code>")])
    if stripped.startswith("`") and stripped.endswith("`"):
        # Inside GFM table code spans, table parsing only unescapes '\|' -> '|'.
        return stripped[1:-1].replace(r"\|", "|")
    return _unescape_gfm_cell(stripped)


def _extract_overview_rows(md: str) -> list[str]:
    lines = md.splitlines()
    start = lines.index("## 分镜总览表")
    table_lines = []
    for line in lines[start + 1 :]:
        if line == "---":
            break
        if line.strip():
            table_lines.append(line)
    # Skip header and alignment separator rows
    return table_lines[2:]


def _make_project(shots: list[dict]) -> dict:
    return {
        "project_name": "测试项目",
        "project_slug": "test-project",
        "style_prefix": "cinematic",
        "video_config": {"width": 864, "height": 480, "fps": 24, "video_frames": 124},
        "characters": [],
        "shots": shots,
    }


def _make_shot(
    shot_id: str,
    title: str,
    prompt: str,
    dialogue_zh: str | None = None,
) -> dict:
    shot: dict = {
        "id": shot_id,
        "episode": 1,
        "shot_index": 1,
        "title": title,
        "scene_id": "S01",
        "seed": 42,
        "use_prev_last_frame": False,
        "prompt": prompt,
    }
    if dialogue_zh is not None:
        shot["dialogue_zh"] = dialogue_zh
    return shot


class StoryboardOverviewTableTests(unittest.TestCase):
    def test_plain_title_keeps_seven_columns(self) -> None:
        md = render_storyboard_md(
            _make_project([_make_shot("E01S01", "普通标题", "integrated_multimodal_description:\n[Shot 1]")])
        )
        rows = _extract_overview_rows(md)
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(_split_md_row(rows[0])), 7)

    def test_pipe_in_title_is_escaped(self) -> None:
        md = render_storyboard_md(
            _make_project([_make_shot("E01S01", "甲 | 乙", "integrated_multimodal_description:\n[Shot 1]")])
        )
        rows = _extract_overview_rows(md)
        self.assertEqual(len(rows), 1)
        cells = _split_md_row(rows[0])
        self.assertEqual(len(cells), 7)
        self.assertEqual(cells[1].strip(), r"甲 \| 乙")
        self.assertEqual(_unescape_gfm_cell(cells[1]), "甲 | 乙")
        self.assertIn("## E01S01｜甲 | 乙", md)

    def test_backslash_escaped_pipes_keep_seven_columns_and_text(self) -> None:
        for title, expected_raw in (
            (r"a\|b", r"a\\\|b"),
            (r"a\\|b", r"a\\\\\|b"),
        ):
            with self.subTest(title=title):
                md = render_storyboard_md(
                    _make_project([_make_shot("E01S01", title, "integrated_multimodal_description:\n[Shot 1]")])
                )
                rows = _extract_overview_rows(md)
                self.assertEqual(len(rows), 1)
                cells = _split_md_row(rows[0])
                self.assertEqual(len(cells), 7)
                self.assertEqual(cells[1].strip(), expected_raw)
                self.assertEqual(_unescape_gfm_cell(cells[1]), title)
                self.assertIn(f"## E01S01｜{title}", md)

    def test_multiline_explicit_dialogue_stays_on_one_row_and_preserves_detail(self) -> None:
        dialogue = "第一行\n第二行\r\n第三行"
        md = render_storyboard_md(
            _make_project(
                [_make_shot("E01S01", "多行台词", "integrated_multimodal_description:\n[Shot 1]", dialogue_zh=dialogue)]
            )
        )
        rows = _extract_overview_rows(md)
        self.assertEqual(len(rows), 1)
        cells = _split_md_row(rows[0])
        self.assertEqual(len(cells), 7)
        self.assertEqual(cells[6].strip(), "第一行 / 第二行 / 第三行")
        self.assertIn(f"- **中文台词**：{dialogue}", md)

    def test_multiline_extracted_dialogue_stays_on_one_row_and_preserves_prompt(self) -> None:
        prompt = "integrated_multimodal_description:\n[Shot 1] (S1): <d>[Chinese] 你好\n世界 </d>"
        md = render_storyboard_md(_make_project([_make_shot("E01S01", "提取台词", prompt)]))
        rows = _extract_overview_rows(md)
        self.assertEqual(len(rows), 1)
        cells = _split_md_row(rows[0])
        self.assertEqual(len(cells), 7)
        self.assertEqual(cells[6].strip(), "你好 / 世界")
        self.assertIn(prompt, md)

    def test_code_cells_preserve_pipes_and_backslashes(self) -> None:
        for identifier, expected_cell in (
            ("a|b", r"`a\|b`"),
            (r"a\|b", "<code>a&#92;&#124;b</code>"),
            (r"a\\|b", "<code>a&#92;&#92;&#124;b</code>"),
        ):
            with self.subTest(identifier=identifier):
                shot = _make_shot(identifier, "普通标题", "integrated_multimodal_description:\n[Shot 1]")
                shot["scene_id"] = identifier
                md = render_storyboard_md(_make_project([shot]))
                rows = _extract_overview_rows(md)
                self.assertEqual(len(rows), 1)
                cells = _split_md_row(rows[0])
                self.assertEqual(len(cells), 7)
                self.assertEqual(cells[0].strip(), expected_cell)
                self.assertEqual(cells[2].strip(), expected_cell)
                self.assertEqual(_render_gfm_code_cell(cells[0]), identifier)
                self.assertEqual(_render_gfm_code_cell(cells[2]), identifier)


if __name__ == "__main__":
    unittest.main()
