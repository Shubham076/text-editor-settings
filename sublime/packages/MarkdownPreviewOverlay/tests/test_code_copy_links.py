#!/usr/bin/env python3
import os
import sys
import unittest

PARENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PARENT_DIR not in sys.path:
    sys.path.insert(0, PARENT_DIR)

from overlay.md_render import add_code_copy_links, style_inline_code, style_text_blocks


class TestCodeCopyLinks(unittest.TestCase):

    def test_each_fence_gets_a_link_and_its_code(self):
        text = "# T\n\n```bash\nnpm install\nnpm run dev\n```\n\ntext\n\n~~~~\na ``` b\n~~~~\n"
        out, blocks = add_code_copy_links(text)
        self.assertEqual(blocks, ["npm install\nnpm run dev", "a ``` b"])
        self.assertIn('href="overlay:copy:0"', out)
        self.assertIn('href="overlay:copy:1"', out)
        self.assertNotIn("```bash", out)
        self.assertIn("npm install<br>npm run dev", out)

    def test_language_is_passed_to_the_highlighter(self):
        seen = []
        add_code_copy_links("```py\nx\n```\n```{.sh}\ny\n```\n```\nz\n```",
                            code_html=lambda code, lang: seen.append(lang) or code)
        self.assertEqual(seen, ["py", "sh", None])

    def test_nested_and_inline_are_left_alone(self):
        text = "- item\n\n    ```\n    x\n    ```\n\n> ```\n> y\n> ```\n\n```js `x`\n"
        out, blocks = add_code_copy_links(text)
        self.assertEqual(blocks, [])
        self.assertEqual(out, text)

    def test_unclosed_fence_runs_to_the_end(self):
        out, blocks = add_code_copy_links("  ```\n  a\n b\n")
        self.assertEqual(blocks, ["a\nb\n"])

    def test_empty_block(self):
        _, blocks = add_code_copy_links("```\n```")
        self.assertEqual(blocks, [""])

    def test_inline_code_gets_the_style_and_blocks_do_not(self):
        html = '<p><code class="highlight"><span>a</span></code> <code>b</code></p><div class="highlight"><pre>c</pre></div>'
        out = style_inline_code(html, "color: red;")
        self.assertEqual(out.count('<code class="highlight" style="color: red;">'), 2)
        self.assertIn('<div class="highlight"><pre>c</pre></div>', out)
        self.assertEqual(style_inline_code(html, ""), html)

    def test_paragraphs_and_list_items_get_the_style(self):
        out = style_text_blocks('<p>a</p><ul><li>b</li></ul><pre>c</pre>', "line-height: 2;")
        self.assertEqual(out, '<p style="line-height: 2;">a</p><ul><li style="line-height: 2;">b</li></ul><pre>c</pre>')


if __name__ == "__main__":
    unittest.main()
