#!/usr/bin/env python3
"""
Markdown → HTML 渲染器（Python-200-days 静态站专用）

为什么不手写解析器：200 课真实教材文档里有嵌套列表、表格、`<details>` 原始 HTML、
以及 500+ 张 mermaid 图，手写必然漏。`markdown` + `pygments` 是成熟方案。

本模块负责三件"通用库不管"的事：
  ① mermaid 代码块 → 可渲染的 <div class="mermaid">
  ② ASCII 图（```text / ```）原样保留，绝不高亮、绝不换行
  ③ 每页注入 TOC 侧边栏、上下页导航、代码复制按钮

用法：
    from md2html import render_lesson
    html = render_lesson(md_text, day=day_obj, prev=prev_obj, next=next_obj, all_days=days)
"""

from __future__ import annotations

import html as htmllib
import posixpath
import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit, urlunsplit

import markdown
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name, TextLexer

_FMT = HtmlFormatter(nowrap=True, cssclass="hl")


# ---------------------------------------------------------------------------
# 预处理：把 mermaid / ASCII 块换成占位符，渲染后再放回
# ---------------------------------------------------------------------------
# 围栏行（行首允许引用块前缀 "> "，反引号允许被反斜杠转义）。
# CommonMark 允许反引号或波浪号，闭合围栏必须与开启围栏字符相同且长度不短。
QPREFIX = r"(?:[ \t]*>[ \t]?)*"
FENCE_OPEN = re.compile(
    rf"^(?P<pre>{QPREFIX})(?P<indent>[ \t]*)"
    r"(?P<fence>(?:\\`|`){3,}|~{3,})(?P<lang>[\w+.#-]*)[ \t]*$"
)
FENCE_CLOSE = re.compile(
    rf"^(?P<pre>{QPREFIX})(?P<indent>[ \t]*)"
    r"(?P<fence>(?:\\`|`){3,}|~{3,})[ \t]*$"
)

# 这些语言的块是"图"不是"代码"：不套等宽、不高亮、必须原样
PLAIN_LANGS = {"", "text", "txt", "ascii", "plain", "console", "output", "log", "none"}


@dataclass
class Block:
    lang: str
    body: str
    is_mermaid: bool = False
    is_plain: bool = False


def _fence_info(fence: str) -> tuple[str, int]:
    char = "~" if fence.startswith("~") else "`"
    return char, fence.count(char)


def extract_blocks(md: str) -> tuple[str, list[Block]]:
    r"""把围栏代码块抠出来，换成占位符。返回 (带占位符的 md, 块列表)。

    支持反引号/波浪号、被转义的反引号、引用块内围栏和 N>3 围栏。
    闭合围栏必须与开启围栏字符相同，且长度不短于开启围栏。
    """
    lines = md.split("\n")
    out: list[str] = []
    blocks: list[Block] = []
    i, n = 0, len(lines)

    while i < n:
        m = FENCE_OPEN.match(lines[i])
        if not m:
            out.append(lines[i])
            i += 1
            continue

        pre, indent = m.group("pre"), m.group("indent")
        fence_char, fencelen = _fence_info(m.group("fence"))
        escaped = "\\`" in m.group("fence")
        lang = (m.group("lang") or "").strip().lower()
        body_lines: list[str] = []
        i += 1

        while i < n:
            line = lines[i]
            cm = FENCE_CLOSE.match(line)
            if cm:
                close_char, closelen = _fence_info(cm.group("fence"))
                if close_char == fence_char and closelen >= fencelen:
                    i += 1
                    break
            s = line
            if pre and s.startswith(pre):
                s = s[len(pre):]
            s = re.sub(rf"^[ \t]{{0,{len(indent)}}}", "", s, count=1)
            if escaped:
                s = s.replace("\\`", "`")
            body_lines.append(s)
            i += 1
        # 未闭合的围栏按 CommonMark 处理：吞到文件末尾（旧版直接当纯文本展示）

        body = "\n".join(body_lines)
        idx = len(blocks)
        blocks.append(Block(
            lang=lang,
            body=body,
            is_mermaid=(lang == "mermaid"),
            is_plain=(lang in PLAIN_LANGS),
        ))
        out.append(f"{pre}{indent}@@BLOCK{idx}@@")

    return "\n".join(out), blocks


# ---------------------------------------------------------------------------
# <details> 内嵌 markdown / 表格前缺空行：python-markdown 不管，这里兜底
# ---------------------------------------------------------------------------
DETAILS_RE = re.compile(
    r"<details[^>]*>(?:(?!<details)[\s\S]*?)</details>[ \t]*", re.I
)
SUMMARY_RE = re.compile(r"<summary[^>]*>[\s\S]*?</summary>", re.I)
TABLE_ROW = re.compile(r"^[ \t]{0,3}\|")


def fix_tables(md: str) -> str:
    """表格行直接跟在段落/标题后面时 python-markdown 不认（day-109），补空行。"""
    lines = md.split("\n")
    out: list[str] = []
    for ln in lines:
        if (TABLE_ROW.match(ln) and out and out[-1].strip()
                and not TABLE_ROW.match(out[-1])
                and not out[-1].lstrip().startswith(">")
                and "@@BLOCK" not in out[-1]):
            out.append("")
        out.append(ln)
    return "\n".join(out)


def extract_details(md: str) -> tuple[str, list[str]]:
    """把 <details>...</details> 段落抠出（最内层优先），返回 (md, 段落列表)。"""
    parts: list[str] = []
    while DETAILS_RE.search(md):
        def repl(m: re.Match) -> str:
            parts.append(m.group(0).rstrip())
            return f"@@DETAILS{len(parts) - 1}@@"
        md = DETAILS_RE.sub(repl, md)
    return md, parts


def _make_md(nl2br: bool) -> "markdown.Markdown":
    exts = ["extra", "tables", "fenced_code", "sane_lists", "toc", "attr_list"]
    if nl2br:
        exts.append("nl2br")
    return markdown.Markdown(extensions=exts, output_format="html")


def count_mermaid_blocks(md: str) -> int:
    return sum(block.is_mermaid for block in extract_blocks(md)[1])


_LINK_RE = re.compile(r'(?P<prefix>\bhref\s*=\s*)(?P<quote>["\'])(?P<url>.*?)(?P=quote)', re.I)


def rewrite_links(body_html: str, *, day, all_days, source_subdir: str = "",
                  code_routes: dict[str, str] | None = None) -> str:
    """把仓库内的相对链接映射为站点路由，外部链接和锚点保持不变。"""
    by_slug = {item.slug: item for item in all_days}
    source_dir = posixpath.join(day.slug, source_subdir) if source_subdir else day.slug
    code_prefix = posixpath.join(day.slug, "code")
    code_routes = code_routes or {}

    def replace(match: re.Match) -> str:
        raw = htmllib.unescape(match.group("url"))
        parts = urlsplit(raw)
        if parts.scheme or parts.netloc or not parts.path or parts.path.startswith("/"):
            return match.group(0)
        path = unquote(parts.path)
        target = posixpath.normpath(posixpath.join(source_dir, path))
        trailing = "/" if path.endswith("/") else ""
        segments = target.split("/")
        new_path: str | None = None

        if segments and segments[0] in by_slug and segments[0] != day.slug:
            target_day = by_slug[segments[0]]
            rest = "/".join(segments[1:])
            base = f"../{target_day.url_slug}/"
            if rest in ("", "README.md"):
                new_path = base
            elif rest == "diagrams/README.md":
                new_path = base + "diagrams.html"
            elif rest == "exercises/checklist.md":
                new_path = base + "exercises.html"
            elif rest.startswith("code/"):
                new_path = base + rest + trailing
        elif target == posixpath.join(day.slug, "README.md"):
            new_path = "index.html"
        elif target == posixpath.join(day.slug, "diagrams", "README.md"):
            new_path = "diagrams.html"
        elif target == posixpath.join(day.slug, "exercises", "checklist.md"):
            new_path = "exercises.html"
        elif target.startswith(code_prefix + "/"):
            rel = target[len(code_prefix) + 1:]
            new_path = "code/" + code_routes.get(rel, rel) + trailing

        if new_path is None:
            return match.group(0)
        mapped = urlunsplit(("", "", new_path, parts.query, parts.fragment))
        return (match.group("prefix") + match.group("quote")
                + htmllib.escape(mapped, quote=True) + match.group("quote"))

    return _LINK_RE.sub(replace, body_html)


def render_body(md_text: str, *, nl2br: bool) -> tuple[str, list[Block]]:
    """markdown 文本 → 正文 HTML（代码块已放回、details 内 markdown 已渲染）。"""
    md_text, blocks = extract_blocks(md_text)
    md_text, detail_parts = extract_details(md_text)
    body = _make_md(nl2br).convert(fix_tables(md_text))

    # details 段落：内层占位符先组装，再注入外层（extract_details 保证内层序号更小）
    assembled: dict[int, str] = {}
    for idx, seg in enumerate(detail_parts):
        dm = re.match(r"(?is)(<details[^>]*>)([\s\S]*?)(</details>)\s*$", seg)
        if not dm:
            assembled[idx] = htmllib.escape(seg)
            continue
        open_tag, content, close_tag = dm.groups()
        sm = SUMMARY_RE.search(content)
        summary_html, rest = (sm.group(0), content[sm.end():]) if sm else ("", content)
        inner = _make_md(nl2br).convert(fix_tables(rest))
        html_seg = f"{open_tag}\n{summary_html}\n{inner}\n{close_tag}"
        for k in range(idx):
            html_seg = (html_seg
                        .replace(f"<p>@@DETAILS{k}@@</p>", assembled[k])
                        .replace(f"@@DETAILS{k}@@", assembled[k]))
        assembled[idx] = html_seg
        body = (body
                .replace(f"<p>@@DETAILS{idx}@@</p>", html_seg)
                .replace(f"@@DETAILS{idx}@@", html_seg))

    for idx, html_block in render_blocks_html(blocks).items():
        body = body.replace(f"<p>@@BLOCK{idx}@@</p>", html_block)
        body = body.replace(f"@@BLOCK{idx}@@", html_block)
    return body, blocks


def highlight_code(lang: str, body: str) -> str:
    """用 pygments 高亮；未知语言或非代码语言退回纯文本。"""
    if not lang or lang in PLAIN_LANGS:
        return htmllib.escape(body)
    try:
        lexer = get_lexer_by_name(lang, stripall=False)
    except Exception:
        return htmllib.escape(body)
    return highlight(body, lexer, _FMT)


_TAG_RE = re.compile(r"<[^>]+>")
_TAG_NAME_RE = re.compile(r"</?([a-zA-Z][\w-]*)")


def wrap_code_lines(hl: str) -> str:
    r"""把高亮结果按物理行切开，每行包一层 <span class="cl">。

    跨多行的 token span 在行边界先闭合、下一行重新打开，保证每行 HTML 自洽。
    行号由独立列渲染，不进入 pre.innerText，复制代码时不会带上行号。
    """
    hl = hl.rstrip("\n")
    if not hl:
        return hl
    out: list[str] = []
    open_tags: list[str] = []
    buf: list[str] = []

    def close_line() -> None:
        for tag in reversed(open_tags):
            buf.append(f"</{_TAG_NAME_RE.match(tag).group(1)}>")
        out.append('<span class="cl">' + "".join(buf) + "</span>")
        buf.clear()
        buf.extend(open_tags)

    i, n = 0, len(hl)
    while i < n:
        ch = hl[i]
        if ch == "<":
            m = _TAG_RE.match(hl, i)
            if m:
                tag = m.group(0)
                buf.append(tag)
                if tag.startswith("</"):
                    if open_tags:
                        open_tags.pop()
                elif not tag.endswith("/>"):
                    open_tags.append(tag)
                i = m.end()
                continue
        if ch == "\n":
            close_line()
        else:
            buf.append(ch)
        i += 1
    close_line()
    return "".join(out)


def render_blocks_html(blocks: list[Block]) -> dict[int, str]:
    out: dict[int, str] = {}
    for i, b in enumerate(blocks):
        if b.is_mermaid:
            # mermaid 文本里不能有会破坏解析的裸 < > &，交给 mermaid.js 自己处理
            out[i] = (
                f'<div class="mermaid-wrap">'
                f'<div class="mermaid">{htmllib.escape(b.body)}</div>'
                f'<button class="mermaid-raw" type="button" '
                f"onclick=\"this.parentNode.classList.toggle('show-raw')\">查看源码</button>"
                f'<pre class="mermaid-src"><code>{htmllib.escape(b.body)}</code></pre>'
                f"</div>"
            )
        elif b.is_plain:
            out[i] = f'<pre class="plain"><code>{htmllib.escape(b.body)}</code></pre>'
        else:
            label = htmllib.escape(b.lang)
            line_count = max(1, len(b.body.rstrip("\n").split("\n")))
            numbers = "".join(f'<span>{n}</span>' for n in range(1, line_count + 1))
            out[i] = (
                f'<div class="codeblock">'
                f'<div class="cb-head"><span class="cb-lang">{label}</span>'
                f'<button class="copy" type="button" onclick="copyCode(this)">复制</button></div>'
                f'<div class="cb-scroll">'
                f'<div class="line-numbers" aria-hidden="true">{numbers}</div>'
                f'<pre class="hl-pre"><code class="hl">{wrap_code_lines(highlight_code(b.lang, b.body))}</code></pre>'
                f'</div></div>'
            )
    return out


# ---------------------------------------------------------------------------
# 页面组装
# ---------------------------------------------------------------------------
def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "-", text.lower()).strip("-") or "x"


def build_toc(body_html: str) -> str:
    """从渲染后的 h2/h3 里抽 TOC。"""
    items: list[str] = []
    for m in re.finditer(r'<h([23]) id="([^"]+)"[^>]*>(.*?)</h\1>', body_html, re.S):
        level, hid, inner = m.group(1), m.group(2), m.group(3)
        text = re.sub(r"<[^>]+>", "", inner)
        items.append(
            f'<a class="toc-l{level}" href="#{hstrip(hid)}" '
            f'title="{htmllib.escape(text, quote=True)}">{htmllib.escape(text)}</a>'
        )
    return "\n".join(items)


def hstrip(s: str) -> str:
    return s


# 目录滚动跟随脚本：滚到哪个小节，左侧 TOC 对应项点亮。
# 写成常量而非模板 f-string 内联，避免 JS 花括号全部要转义成 {{}}。
SCROLLSPY_JS = """
(function () {
  var links = Array.prototype.slice.call(document.querySelectorAll('.toc a[href^="#"]'));
  if (!links.length) return;
  var byId = {};
  links.forEach(function (a) { byId[a.getAttribute('href').slice(1)] = a; });
  var heads = [];
  document.querySelectorAll('.lbody h2[id], .lbody h3[id]').forEach(function (h) {
    if (byId[h.id]) heads.push([h, byId[h.id]]);
  });
  if (!heads.length) return;
  function apply() {
    var cur = null;
    for (var i = 0; i < heads.length; i++) {
      if (!heads[i][0].offsetParent) continue;  // 折叠 details 里的标题不可见
      if (heads[i][0].getBoundingClientRect().top <= 96) cur = heads[i][1];
      else break;
    }
    var atBottom = window.innerHeight + window.scrollY >=
                   document.documentElement.scrollHeight - 2;
    if (atBottom) cur = heads[heads.length - 1][1];
    links.forEach(function (a) { a.classList.toggle('active', a === cur); });
  }
  window.addEventListener('scroll', apply, { passive: true });
  apply();
})();
"""

# 回到顶部按钮：滚动超过一屏后淡入，点击平滑滚回顶部。
BACKTOP_JS = """
(function () {
  var btn = document.querySelector('.backtop');
  if (!btn) return;
  var reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  function toggle() { btn.classList.toggle('show', window.scrollY > 400); }
  window.addEventListener('scroll', toggle, { passive: true });
  toggle();
  btn.addEventListener('click', function () {
    window.scrollTo({ top: 0, behavior: reduced ? 'auto' : 'smooth' });
  });
})();
"""

COPY_JS = """
function copyCode(btn) {
  var pre = btn.closest('.codeblock').querySelector('pre');
  var original = btn.textContent;
  function show(text) {
    btn.textContent = text;
    setTimeout(function () { btn.textContent = original; }, 1800);
  }
  function fallback() {
    var area = document.createElement('textarea');
    area.value = pre.innerText;
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    var copied = false;
    try { copied = document.execCommand('copy'); } catch (e) { copied = false; }
    area.remove();
    show(copied ? '已复制' : '复制失败，请手动选择');
  }
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(pre.innerText).then(function () {
      show('已复制');
    }).catch(fallback);
  } else {
    fallback();
  }
}
"""


THEME_INIT_JS = """(function(){try{var t=localStorage.getItem('py200-theme');if(t==='dark'||t==='light')document.documentElement.setAttribute('data-theme',t);}catch(e){}})();"""

THEME_JS = """
(function () {
  var btn = document.querySelector('.theme-btn');
  if (!btn) return;
  function current() {
    var attr = document.documentElement.getAttribute('data-theme');
    if (attr === 'dark' || attr === 'light') return attr;
    return (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches) ? 'light' : 'dark';
  }
  function paint(t) {
    btn.textContent = t === 'dark' ? '☀️ 浅色' : '🌙 深色';
    btn.setAttribute('aria-label', t === 'dark' ? '切换到浅色模式' : '切换到深色模式');
  }
  function rerenderMermaid(t) {
    if (!window.mermaid) return;
    var nodes = document.querySelectorAll('.mermaid[data-src]');
    if (!nodes.length) return;
    nodes.forEach(function (el) {
      el.removeAttribute('data-processed');
      el.textContent = el.getAttribute('data-src');
    });
    mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', theme: t === 'dark' ? 'dark' : 'default' });
    mermaid.run();
  }
  paint(current());
  btn.addEventListener('click', function () {
    var next = current() === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    try { localStorage.setItem('py200-theme', next); } catch (e) {}
    paint(next);
    rerenderMermaid(next);
  });
})();
"""

DONE_JS = """
(function () {
  var btn = document.querySelector('.done-btn');
  if (!btn) return;
  var num = Number(btn.getAttribute('data-day'));
  function load() {
    try {
      var raw = localStorage.getItem('py200-done');
      var arr = raw ? JSON.parse(raw) : [];
      return Array.isArray(arr) ? arr : [];
    } catch (e) { return []; }
  }
  function save(arr) {
    try { localStorage.setItem('py200-done', JSON.stringify(arr)); } catch (e) {}
  }
  function paint(done) {
    btn.classList.toggle('is-done', done);
    btn.setAttribute('aria-pressed', done ? 'true' : 'false');
    btn.textContent = done ? '✓ 已学完' : '标记为已学';
  }
  var list = load();
  paint(list.indexOf(num) !== -1);
  btn.addEventListener('click', function () {
    var arr = load();
    var idx = arr.indexOf(num);
    if (idx === -1) arr.push(num);
    else arr.splice(idx, 1);
    arr.sort(function (a, b) { return a - b; });
    save(arr);
    paint(idx === -1);
  });
})();
"""

KEYS_JS = """
(function () {
  document.addEventListener('keydown', function (e) {
    if (e.metaKey || e.ctrlKey || e.altKey || e.shiftKey) return;
    var tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : '';
    if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
    if (e.key === 'ArrowLeft') {
      var prev = document.querySelector('a.nav-prev');
      if (prev) location.href = prev.getAttribute('href');
    } else if (e.key === 'ArrowRight') {
      var next = document.querySelector('a.nav-next');
      if (next) location.href = next.getAttribute('href');
    }
  });
})();
"""


def mermaid_assets(site_root: str, blocks: list[Block]) -> str:
    if not any(block.is_mermaid for block in blocks):
        return ""
    return f"""<script defer src="{site_root}/assets/mermaid.min.js"></script>
<script>
window.addEventListener('DOMContentLoaded', function () {{
  if (!window.mermaid) return;
  document.querySelectorAll('.mermaid').forEach(function (el) {{
    if (!el.hasAttribute('data-src')) el.setAttribute('data-src', el.textContent);
  }});
  var attr = document.documentElement.getAttribute('data-theme');
  var isDark = attr ? attr === 'dark' : !(window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches);
  mermaid.initialize({{ startOnLoad: false, securityLevel: 'strict', theme: isDark ? 'dark' : 'default' }});
  mermaid.run();
}});
</script>"""


BACKTOP_BTN = ('<button class="backtop" type="button" '
               'aria-label="回到顶部" title="回到顶部">↑</button>')


def _rewrite_note_links(html_text: str, notes_routes: dict[str, str] | None) -> str:
    if not notes_routes:
        return html_text
    for orig, target in notes_routes.items():
        html_text = html_text.replace(f'href="notes/{orig}"', f'href="{target}"')
        html_text = html_text.replace(f'href="./notes/{orig}"', f'href="{target}"')
    return html_text


def render_lesson(md_text: str, *, day, prev_day=None, next_day=None,
                  all_days=None, site_root: str = "..",
                  code_routes: dict[str, str] | None = None,
                  notes_routes: dict[str, str] | None = None,
                  site_url: str = "https://python.geek0ne.com") -> str:
    """渲染一节课为完整 HTML 页面。"""
    body, blocks = render_body(md_text, nl2br=True)
    body = rewrite_links(body, day=day, all_days=all_days or [day],
                         code_routes=code_routes)
    body = _rewrite_note_links(body, notes_routes)
    toc = build_toc(body)
    title = f"Day {day.num} — {day.title}"
    e = htmllib.escape
    desc = f"Python 200 天第 {day.num} 课：{day.title}（{day.phase_name}），含原理笔记、可运行代码、图解与练习清单。"
    canonical = f"{site_url.rstrip('/')}/{day.url_slug}/"

    nav_items = []
    if prev_day:
        nav_items.append(
            f'<a class="nav-prev" href="../{prev_day.url_slug}/index.html">← Day {prev_day.num} {e(prev_day.title)}</a>'
        )
    else:
        nav_items.append('<span class="nav-prev disabled">已是第一课</span>')
    if next_day:
        nav_items.append(
            f'<a class="nav-next" href="../{next_day.url_slug}/index.html">Day {next_day.num} {e(next_day.title)} →</a>'
        )
    else:
        nav_items.append('<span class="nav-next disabled">已是最后一课</span>')

    extras = []
    if day.has_code:
        extras.append('<a class="pill-link" href="code/" download>📦 下载本课代码（{n} 个文件）</a>'.format(n=day.code_files))
    if day.has_exercises:
        extras.append('<a class="pill-link" href="exercises.html">✍️ 练习与清单</a>')
    if day.has_diagrams:
        extras.append('<a class="pill-link" href="diagrams.html">🗺️ 图解</a>')
    day_notes = getattr(day, "notes", None) or []
    for href, label in day_notes:
        extras.append(f'<a class="pill-link" href="{e(href, quote=True)}">📝 {e(label)}</a>')

    raw_link = f'<a class="pill-link" href="https://github.com/Geek0ne/Python-200-days/tree/main/days/{day.slug}" rel="noopener">📁 GitHub 源文件</a>'

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta name="description" content="{e(desc, quote=True)}">
<meta property="og:type" content="article">
<meta property="og:title" content="{e(title, quote=True)}">
<meta property="og:description" content="{e(desc, quote=True)}">
<meta property="og:url" content="{e(canonical, quote=True)}">
<meta name="twitter:card" content="summary">
<link rel="canonical" href="{e(canonical, quote=True)}">
<link rel="icon" type="image/svg+xml" href="{site_root}/assets/favicon.svg">
<script>{THEME_INIT_JS}</script>
<link rel="stylesheet" href="{site_root}/assets/style.css">
<link rel="stylesheet" href="{site_root}/assets/lesson.css">
</head>
<body class="lesson">
<a class="skip" href="#content">跳到正文</a>

<header class="lhead">
  <div class="lhead-top">
    <a class="back" href="{site_root}/index.html">← 返回总目录</a>
    <div class="head-actions">
      <button class="done-btn" type="button" data-day="{day.num}" aria-pressed="false">标记为已学</button>
      <button class="theme-btn" type="button">☀️ 浅色</button>
    </div>
  </div>
  <h1>{e(title)}</h1>
  <div class="lmeta">
    <span class="badge">{e(day.phase_name)}</span>
    <span class="badge">{day.readme_lines} 行</span>
    {'<span class="badge">{} 个可运行脚本</span>'.format(day.code_files) if day.has_code else ''}
    {'<div class="pills">{}</div>'.format(''.join(extras) + raw_link)}
  </div>
</header>

<div class="lwrap">
  <nav class="toc" aria-label="目录">
    <div class="toc-h">本页目录</div>
    {toc}
  </nav>
  <main id="content" class="lbody">
{body}
  </main>
</div>

<nav class="pager" aria-label="课程翻页">
  {''.join(nav_items)}
</nav>
<p class="kbd-hint">提示：可使用键盘 ← / → 切换上下课</p>

{BACKTOP_BTN}

{mermaid_assets(site_root, blocks)}
<script>
{COPY_JS}
{SCROLLSPY_JS}
{BACKTOP_JS}
{THEME_JS}
{DONE_JS}
{KEYS_JS}
</script>
</body>
</html>
"""


def render_subpage(md_text: str, *, title: str, day, site_root: str = "..",
                   all_days=None, source_subdir: str = "",
                   code_routes: dict[str, str] | None = None,
                   notes_routes: dict[str, str] | None = None) -> str:
    """渲染练习 / 图解 / 补充笔记这类附属页面。"""
    body, blocks = render_body(md_text, nl2br=False)
    body = rewrite_links(body, day=day, all_days=all_days or [day],
                         source_subdir=source_subdir, code_routes=code_routes)
    body = _rewrite_note_links(body, notes_routes)
    e = htmllib.escape
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<link rel="icon" type="image/svg+xml" href="{site_root}/assets/favicon.svg">
<script>{THEME_INIT_JS}</script>
<link rel="stylesheet" href="{site_root}/assets/style.css">
<link rel="stylesheet" href="{site_root}/assets/lesson.css">
</head>
<body class="lesson">
<header class="lhead">
  <div class="lhead-top">
    <a class="back" href="index.html">← 返回 Day {day.num} 正文</a>
    <div class="head-actions">
      <button class="theme-btn" type="button">☀️ 浅色</button>
    </div>
  </div>
  <h1>{e(title)}</h1>
</header>
<div class="lwrap"><main class="lbody">{body}</main></div>
{BACKTOP_BTN}
{mermaid_assets(site_root, blocks)}
<script>
{COPY_JS}
{BACKTOP_JS}
{THEME_JS}
</script>
</body>
</html>
"""
