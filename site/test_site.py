from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import build
import md2html


def day(num: int, slug: str) -> SimpleNamespace:
    return SimpleNamespace(
        num=num,
        slug=slug,
        url_slug=f"day-{num:03d}",
        title=f"课程 {num}",
        phase_name="测试",
        readme_lines=10,
        code_files=1,
        has_code=True,
        has_exercises=True,
        has_diagrams=True,
    )


class RendererTests(unittest.TestCase):
    def test_tilde_fence_requires_matching_character_and_length(self):
        md = "~~~~python\n~~~\nprint('ok')\n~~~~\n"
        _, blocks = md2html.extract_blocks(md)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].lang, "python")
        self.assertIn("~~~", blocks[0].body)

    def test_tilde_mermaid_is_detected(self):
        md = "~~~mermaid\ngraph TD\nA-->B\n~~~\n"
        _, blocks = md2html.extract_blocks(md)
        self.assertTrue(blocks[0].is_mermaid)
        self.assertEqual(md2html.count_mermaid_blocks(md), 1)

    def test_rewrite_links_maps_repository_paths(self):
        d1, d2 = day(1, "day-001-基础"), day(2, "day-002-进阶")
        html = (
            '<a href="../day-002-进阶/">跨课</a>'
            '<a href="diagrams/README.md">图解</a>'
            '<a href="exercises/checklist.md">练习</a>'
            '<a href="code/脚本.py">代码</a>'
            '<a href="https://example.com">外部</a>'
            '<a href="#section">锚点</a>'
        )
        result = md2html.rewrite_links(
            html, day=d1, all_days=[d1, d2],
            code_routes={"脚本.py": "main.py"},
        )
        self.assertIn('href="../day-002/"', result)
        self.assertIn('href="diagrams.html"', result)
        self.assertIn('href="exercises.html"', result)
        self.assertIn('href="code/main.py"', result)
        self.assertIn('href="https://example.com"', result)
        self.assertIn('href="#section"', result)

    def test_subpage_readme_link_maps_to_lesson(self):
        d1 = day(1, "day-001-基础")
        result = md2html.rewrite_links(
            '<a href="../README.md">答案</a>',
            day=d1, all_days=[d1], source_subdir="exercises",
        )
        self.assertIn('href="index.html"', result)

    def test_lesson_only_loads_mermaid_when_needed(self):
        d1 = day(1, "day-001-基础")
        plain = md2html.render_lesson("~~~python\nprint('ok')\n~~~\n", day=d1, all_days=[d1])
        self.assertNotIn("mermaid.min.js", plain)
        self.assertIn('class="line-numbers"', plain)
        self.assertIn(".catch(fallback)", plain)
        self.assertIn("prefers-reduced-motion: reduce", plain)

        diagram = md2html.render_lesson(
            "~~~mermaid\ngraph TD\nA-->B\n~~~\n", day=d1, all_days=[d1]
        )
        self.assertIn('<script defer src="../assets/mermaid.min.js"></script>', diagram)
        self.assertIn('class="mermaid-wrap"', diagram)

    def test_build_writes_nojekyll_and_nested_code_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            out = Path(tmp) / "out"
            lesson = repo / "days" / "day-001-基础"
            (lesson / "code" / "nested").mkdir(parents=True)
            (lesson / "exercises").mkdir()
            (lesson / "diagrams").mkdir()
            (repo / "README.md").write_text("# Python 200 天\n", encoding="utf-8")
            (lesson / "README.md").write_text(
                "# Day 001 — 基础\n\n[代码](code/nested/main.py)\n",
                encoding="utf-8",
            )
            (lesson / "code" / "nested" / "main.py").write_text(
                "print('ok')\n", encoding="utf-8"
            )
            (lesson / "exercises" / "checklist.md").write_text("# 练习\n", encoding="utf-8")
            (lesson / "diagrams" / "README.md").write_text("# 图解\n", encoding="utf-8")

            build.build(repo, out)

            self.assertTrue((out / ".nojekyll").is_file())
            self.assertTrue((out / "day-001" / "code" / "index.html").is_file())
            self.assertTrue((out / "day-001" / "code" / "nested" / "index.html").is_file())
            self.assertTrue((out / "assets" / "favicon.svg").is_file())
            self.assertTrue((out / "robots.txt").is_file())
            self.assertTrue((out / "sitemap.xml").is_file())
            self.assertTrue((out / "search-index.json").is_file())
            page = (out / "day-001" / "index.html").read_text(encoding="utf-8")
            self.assertIn('href="code/nested/main.py"', page)
            self.assertIn('property="og:title"', page)
            self.assertIn('py200-done', page)
            self.assertIn('ArrowRight', page)

    def test_mermaid_uses_strict_security_and_dynamic_theme(self):
        d1 = day(1, "day-001-基础")
        diagram = md2html.render_lesson(
            "~~~mermaid\ngraph TD\nA-->B\n~~~\n", day=d1, all_days=[d1]
        )
        self.assertIn("securityLevel: 'strict'", diagram)
        self.assertNotIn("securityLevel: 'loose'", diagram)
        self.assertIn("isDark ? 'dark' : 'default'", diagram)

    def test_build_renders_notes_subpages(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            out = Path(tmp) / "out"
            lesson = repo / "days" / "day-023-装饰器入门"
            (lesson / "notes").mkdir(parents=True)
            (repo / "README.md").write_text("# Python 200 天\n", encoding="utf-8")
            (lesson / "README.md").write_text(
                "# Day 023 — 装饰器入门\n\n## 核心概念\n\n见 [避坑](notes/traps.md)\n",
                encoding="utf-8",
            )
            (lesson / "notes" / "traps.md").write_text("# 常见陷阱\n\n内容\n", encoding="utf-8")

            build.build(repo, out)

            self.assertTrue((out / "day-023" / "notes-traps.html").is_file())
            page = (out / "day-023" / "index.html").read_text(encoding="utf-8")
            self.assertIn('href="notes-traps.html"', page)
            idx = (out / "search-index.json").read_text(encoding="utf-8")
            self.assertIn("核心概念", idx)


if __name__ == "__main__":
    unittest.main()
