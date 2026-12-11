#!/usr/bin/env python3
import os
import sys
import unittest

PARENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PARENT_DIR not in sys.path:
    sys.path.insert(0, PARENT_DIR)

from overlay.github import normalize_list_indents, palette, split_blockquotes, style_html
from overlay.md_render import render_markdown_tables_as_html

PAL = palette("#ffffff", "#24292e", 16)


class TestListIndents(unittest.TestCase):

    def test_two_space_nesting_becomes_four(self):
        text = "- a\n  - b\n    - c\n- d"
        self.assertEqual(normalize_list_indents(text), "- a\n    - b\n        - c\n- d")

    def test_ordered_children_and_continuations_move_with_their_item(self):
        text = "1. one\n   - sub\n   more\n2. two"
        self.assertEqual(normalize_list_indents(text), "1. one\n    - sub\n    more\n2. two")

    def test_fence_inside_an_item_moves_as_a_whole(self):
        text = "- item\n\n  ```\n  code\n  ```\n"
        self.assertEqual(normalize_list_indents(text), "- item\n\n    ```\n    code\n    ```\n")

    def test_text_outside_lists_is_untouched(self):
        text = "para\n\n    indented code\n"
        self.assertEqual(normalize_list_indents(text), text)


class TestBlockquotes(unittest.TestCase):

    def test_quotes_parted_by_a_blank_line_stay_apart(self):
        out = split_blockquotes("> [!NOTE]\n> a\n\n> [!TIP]\n> b")
        self.assertEqual(out, "> [!NOTE]\n> a\n\n<!-- -->\n\n> [!TIP]\n> b")

    def test_quotes_in_fences_are_left_alone(self):
        text = "```\n> a\n\n> b\n```"
        self.assertEqual(split_blockquotes(text), text)


class TestStyleHtml(unittest.TestCase):

    def test_alert_gets_its_colour_and_title(self):
        out = style_html('<blockquote>\n<p>[!WARNING]\nCareful</p>\n</blockquote>', PAL)
        self.assertIn(PAL["warning"], out)
        self.assertIn(">Warning</div>", out)
        self.assertNotIn("[!WARNING]", out)
        self.assertNotIn("<blockquote", out)

    def test_ordered_lists_are_numbered(self):
        out = style_html('<ol start="3">\n<li>a</li>\n<li>b</li>\n</ol>', PAL)
        self.assertIn("3.</span>a", out)
        self.assertIn("4.</span>b", out)
        self.assertNotIn("<ol", out)
        self.assertEqual(out.count("<div"), out.count("</div>"))

    def test_strikethrough_uses_combining_overlay(self):
        out = style_html('<p><del>ab</del></p>', PAL)
        self.assertIn("a̶b̶", out)

    def test_comments_are_dropped(self):
        self.assertNotIn("<!--", style_html("<p>a</p>\n<!-- -->\n<p>b</p>", PAL))

    def test_tasks_get_checkboxes(self):
        html = ('<ul class="task-list">\n<li class="task-list-item">'
                '<input type="checkbox" disabled checked/> done</li>\n</ul>')
        out = style_html(html, PAL, checkbox_uri=lambda checked: "CHECKED" if checked else "OPEN")
        self.assertIn('src="CHECKED"', out)
        self.assertNotIn("<input", out)

    def test_code_boxes_are_not_restyled(self):
        box = '<div class="markdown-preview-overlay-code" style="x"><p>keep</p></div>'
        self.assertIn(box, style_html("<h1>T</h1>\n" + box, PAL))


class TestGithubTable(unittest.TestCase):

    def test_cells_of_a_row_get_the_same_line_count(self):
        table = "| a | b |\n|---|---|\n| one two three four | x |\n"
        out = render_markdown_tables_as_html(table, 12, PAL)
        self.assertIn("markdown-preview-overlay-table", out)
        row = out.split("<div style=")[2]
        cells = row.split("<span style=\"display: inline-block")[1:]
        self.assertEqual(len({cell.count("<br>") for cell in cells}), 1)


if __name__ == "__main__":
    unittest.main()
