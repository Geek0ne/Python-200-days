#!/usr/bin/env python3
"""
生成 Python-200-days 静态站（B 版：首页 + 索引目录 + 进度）

用法：
    python3 site/build.py                  # 生成到 site/dist/
    python3 site/build.py --out /tmp/x    # 指定输出目录

设计原则：
  · 一切数据来自仓库真实文件，不写死任何数字
    - 天数/标题：扫描 days/ 目录 + 各日 README 的 H1
    - 阶段划分：解析根 README.md 的路线表格
    - 进度百分比：progress.json（缺失时回退为 days/ 目录数）
  · 构建依赖仅 markdown + pygments（CI 已安装：pip install markdown pygments），无框架依赖
  · 可重复执行（幂等），每天学习内容生成后重跑即可刷新站点
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import md2html  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
OUT_DEFAULT = REPO / "site" / "dist"

# GitHub Pages 自定义域名。改域名就改这一行，重跑 build.py 即可生效。
CUSTOM_DOMAIN = "python.geek0ne.com"


# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------
@dataclass
class Day:
    num: int
    slug: str                       # 目录名，如 day-166-系统监控-psutil
    title: str                      # 来自 README 的 H1
    url_slug: str                   # 站内链接用的安全 slug
    has_code: bool = False
    has_exercises: bool = False
    has_diagrams: bool = False
    readme_lines: int = 0
    code_files: int = 0
    phase: int = 0
    phase_name: str = ""
    notes: list[tuple[str, str]] = field(default_factory=list)
    headings: list[str] = field(default_factory=list)


@dataclass
class Phase:
    num: int
    name: str
    start: int
    end: int
    status: str                     # done | doing | todo
    days: list[Day] = field(default_factory=list)

    @property
    def count(self) -> int:
        return self.end - self.start + 1


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------
ROADMAP_ROW = re.compile(
    r"^\|\s*\*\*Phase\s+(\d+)\*\*\s*\|\s*([^|]+?)\s*\|\s*Day\s*(\d+)\s*[–\-]\s*(\d+)\s*\|\s*([^|]+?)\s*\|"
)


def parse_phases(readme: Path) -> list[Phase]:
    """从根 README 的「🗺️ 学习路线」表格里解析出 12 个阶段。"""
    if not readme.exists():
        return []
    phases: list[Phase] = []
    for line in readme.read_text(encoding="utf-8").splitlines():
        m = ROADMAP_ROW.match(line.strip())
        if not m:
            continue
        num, name, start, end, status_raw = m.groups()
        name = name.strip()
        # 去掉名字里的 emoji 与装饰性符号
        name = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\s]+", "", name).strip()
        s = status_raw.strip()
        if "已完成" in s:
            status = "done"
        elif "进行中" in s:
            status = "doing"
        else:
            status = "todo"
        phases.append(Phase(int(num), name, int(start), int(end), status))
    return phases


H1 = re.compile(r"^#\s+(.+?)\s*$", re.M)


def parse_day(day_dir: Path) -> Day | None:
    """从一个日期目录里抽出标题与内容完整度。"""
    m = re.match(r"day-(\d+)-(.*)$", day_dir.name)
    if not m:
        return None
    num = int(m.group(1))

    title = m.group(2).replace("-", " ").strip()
    readme = day_dir / "README.md"
    if readme.exists():
        h1 = H1.search(readme.read_text(encoding="utf-8"))
        if h1:
            # 去掉 "Day 166 — " 前缀，只留主题名
            t = h1.group(1).strip()
            t = re.sub(r"^Day\s*\d+\s*[—–\-:：]\s*", "", t)
            title = t.strip()

    headings: list[str] = []
    readme_lines = 0
    if readme.exists():
        readme_text = readme.read_text(encoding="utf-8")
        readme_lines = len(readme_text.splitlines())
        for hm in re.finditer(r"^#{2,3}\s+(.+?)\s*$", readme_text, re.M):
            cleaned = re.sub(r"[`*_]", "", hm.group(1)).strip()
            if cleaned and cleaned not in headings:
                headings.append(cleaned)

    code_dir = day_dir / "code"
    code_files = len([p for p in code_dir.rglob("*")
                      if p.is_file() and "__pycache__" not in p.parts
                      and p.suffix != ".pyc"]) if code_dir.is_dir() else 0
    return Day(
        num=num,
        slug=day_dir.name,
        title=title,
        url_slug=f"day-{num:03d}",
        has_code=code_files > 0,
        has_exercises=(day_dir / "exercises" / "checklist.md").exists(),
        has_diagrams=(day_dir / "diagrams" / "README.md").exists(),
        readme_lines=readme_lines,
        code_files=code_files,
        headings=headings[:40],
    )


def load_days(days_root: Path) -> list[Day]:
    if not days_root.is_dir():
        return []
    out = [d for d in (parse_day(p) for p in sorted(days_root.iterdir()) if p.is_dir()) if d]
    out.sort(key=lambda d: d.num)
    return out


def load_progress(repo: Path, days: list[Day], info: dict | None = None) -> dict:
    p = repo / "progress.json"
    data: dict = {}
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {}
    current = int(data.get("current_day") or (days[-1].num if days else 0))
    total = int(data.get("total_days") or 200)
    last_updated = data.get("last_updated", "") or (info.get("last_date", "") if info else "")
    total_commits = data.get("total_commits")
    if total_commits is None and info and info.get("commits"):
        total_commits = info["commits"]
    return {
        "current_day": current,
        "total_days": total,
        "phase": data.get("phase", ""),
        "last_updated": last_updated,
        "total_commits": total_commits,
        "total_files": data.get("total_files"),
        "total_lines": data.get("total_code_lines"),
    }


def git_info(repo: Path) -> dict:
    def run(args: list[str]) -> str:
        try:
            return subprocess.run(["git", *args], cwd=repo, capture_output=True,
                                  text=True, timeout=30).stdout.strip()
        except Exception:
            return ""
    remote = run(["remote", "get-url", "origin"])
    m = re.search(r"github\.com[:/]([^/]+)/([^/\s]+?)(?:\.git)?$", remote)
    commits = None
    if run(["rev-parse", "--is-shallow-repository"]) == "false":
        raw = run(["rev-list", "--count", "HEAD"])
        if raw.isdigit():
            commits = int(raw)
    return {
        "owner": m.group(1) if m else "",
        "repo": m.group(2) if m else "",
        "head": run(["rev-parse", "--short", "HEAD"]),
        "last_date": run(["log", "-1", "--format=%cs"]),
        "commits": commits,
    }


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------
def assign_phases(days: list[Day], phases: list[Phase]) -> None:
    for d in days:
        for p in phases:
            if p.start <= d.num <= p.end:
                d.phase = p.num
                d.phase_name = p.name
                p.days.append(d)
                break


CSS = """
:root {
  --bg: #0d1117; --panel: #161b22; --border: #30363d;
  --fg: #e6edf3; --muted: #8b949e; --accent: #58a6ff;
  --done: #3fb950; --doing: #d29922; --todo: #484f58;
  --radius: 10px;
}
@media (prefers-color-scheme: light) {
  :root {
    --bg: #ffffff; --panel: #f6f8fa; --border: #d0d7de;
    --fg: #1f2328; --muted: #656d76; --accent: #0969da;
    --done: #1a7f37; --doing: #9a6700; --todo: #8c959f;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--bg); color: var(--fg);
  font: 15px/1.65 -apple-system, "Segoe UI", "Noto Sans SC", "PingFang SC",
        "Microsoft YaHei", Roboto, Helvetica, Arial, sans-serif;
}
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
.wrap { max-width: 1100px; margin: 0 auto; padding: 0 20px 64px; }

header.hero { padding: 56px 0 32px; border-bottom: 1px solid var(--border); margin-bottom: 32px; }
.hero h1 { font-size: 2.3rem; margin: 0 0 8px; letter-spacing: -.02em; }
.hero .sub { color: var(--muted); font-size: 1.05rem; margin: 0 0 24px; }
.badges { display: flex; flex-wrap: wrap; gap: 8px; }
.badge {
  font-size: .8rem; padding: 3px 10px; border-radius: 999px;
  border: 1px solid var(--border); color: var(--muted);
}
.badge.on { border-color: var(--done); color: var(--done); }

.bar { height: 10px; background: var(--todo); border-radius: 999px; overflow: hidden; margin: 20px 0 8px; }
.bar > i { display: block; height: 100%; background: linear-gradient(90deg, var(--accent), var(--done)); }

.stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; margin: 28px 0 40px; }
.stat { background: var(--panel); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 16px; }
.stat b { display: block; font-size: 1.5rem; line-height: 1.3; }
.stat span { color: var(--muted); font-size: .82rem; }

h2 { font-size: 1.35rem; margin: 40px 0 14px; padding-bottom: 8px; border-bottom: 1px solid var(--border); }
h2 .muted { font-weight: 400; color: var(--muted); font-size: .9rem; }

.phase { background: var(--panel); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 18px; margin-bottom: 10px; }
.phase > summary { cursor: pointer; list-style: none; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.phase > summary::-webkit-details-marker { display: none; }
.phase .pname { font-weight: 600; flex: 1; min-width: 180px; }
.phase .prange { color: var(--muted); font-size: .85rem; font-variant-numeric: tabular-nums; }
.pill { font-size: .74rem; padding: 2px 9px; border-radius: 999px; border: 1px solid currentColor; }
.pill.done { color: var(--done); } .pill.doing { color: var(--doing); } .pill.todo { color: var(--todo); }

.days { list-style: none; margin: 14px 0 0; padding: 0; display: grid; gap: 1px;
        background: var(--border); border: 1px solid var(--border); border-radius: 8px; overflow: hidden; }
.days li { background: var(--panel); padding: 9px 14px; display: flex; align-items: center; gap: 12px; }
.days .dnum { color: var(--muted); font-variant-numeric: tabular-nums; min-width: 62px; font-size: .86rem; }
.days .dtitle { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--fg); text-decoration: none; }
.days li:hover { background: color-mix(in srgb, var(--panel) 60%, var(--accent) 8%); }
.days a.dtitle:hover { color: var(--accent); text-decoration: none; }
.days .tags { display: flex; gap: 5px; }
.tag { font-size: .68rem; color: var(--muted); border: 1px solid var(--border); border-radius: 4px; padding: 1px 5px; }

#q { width: 100%; padding: 10px 14px; border-radius: 8px; border: 1px solid var(--border);
     background: var(--panel); color: var(--fg); font-size: .95rem; margin-bottom: 14px; }
#count { color: var(--muted); font-size: .85rem; margin: -6px 0 14px; }

footer { margin-top: 56px; padding-top: 20px; border-top: 1px solid var(--border);
         color: var(--muted); font-size: .85rem; display: flex; gap: 16px; flex-wrap: wrap; }
code { background: var(--panel); border: 1px solid var(--border); border-radius: 4px; padding: 1px 5px; font-size: .88em; }
"""


def render_index_html(days: list[Day], phases: list[Phase], prog: dict, info: dict) -> str:
    done = prog["current_day"]
    total = prog["total_days"]
    pct = (done / total * 100) if total else 0
    e = html.escape

    badges = [f'<span class="badge on">已更新 Day {done}</span>']
    if info.get("owner") and info.get("repo"):
        badges.append(f'<span class="badge">{e(info["owner"])}/{e(info["repo"])}</span>')
    if info.get("head"):
        badges.append(f'<span class="badge">commit {e(info["head"])}</span>')
    if prog.get("last_updated"):
        badges.append(f'<span class="badge">{e(prog["last_updated"])}</span>')

    stats = [
        (f"{done} / {total}", "已学天数"),
        (f"{pct:.1f}%", "完成度"),
        (len(days), "已生成课程目录"),
        (sum(1 for d in days if d.has_code), "含可运行代码"),
        (sum(d.code_files for d in days), "代码文件总数"),
    ]
    if prog.get("total_commits"):
        stats.append((f"{prog['total_commits']:,}", "累计提交"))
    stat_html = "".join(
        f'<div class="stat"><b>{e(str(v))}</b><span>{e(lbl)}</span></div>' for v, lbl in stats
    )

    # 阶段折叠块
    ph_html = []
    for p in phases:
        cls = {"done": "done", "doing": "doing", "todo": "todo"}[p.status]
        label = {"done": "已完成", "doing": "进行中", "todo": "未开始"}[p.status]
        open_attr = " open" if p.status == "doing" else ""
        if p.days:
            lis = "".join(
                f'<li data-t="{e((d.title + " " + d.slug).lower())}">'
                f'<span class="dnum">Day {d.num}</span>'
                f'<a class="dtitle" href="{d.url_slug}/">{e(d.title)}</a>'
                f'<span class="tags">'
                + ('<span class="tag">code</span>' if d.has_code else "")
                + ('<span class="tag">ex</span>' if d.has_exercises else "")
                + ('<span class="tag">diag</span>' if d.has_diagrams else "")
                + '</span></li>'
                for d in p.days
            )
        else:
            lis = '<li><span class="dnum">—</span><span class="dtitle muted">尚未生成</span><span></span></li>'
        ph_html.append(
            f'<details class="phase"{open_attr}>'
            f'<summary><span class="pname">Phase {p.num} · {e(p.name)}</span>'
            f'<span class="prange">Day {p.start:03d}–{p.end:03d} · {len(p.days)}/{p.count}</span>'
            f'<span class="pill {cls}">{label}</span></summary>'
            f'<ul class="days">{lis}</ul></details>'
        )

    repo_url = f"https://github.com/{info['owner']}/{info['repo']}" if info.get("owner") else "#"
    phase_name = prog.get("phase") or ("已全部完成" if done >= total and total else "—")
    site_url = f"https://{CUSTOM_DOMAIN}/"
    meta_desc = f"200 天 Python 从入门到生产实践的完整教程，{done} 天已交付，含可运行代码、Mermaid 图解与练习清单。"

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Python 200 天 · {e(phase_name)}</title>
<meta name="description" content="{e(meta_desc, quote=True)}">
<meta property="og:type" content="website">
<meta property="og:title" content="Python 200 天 · 从零基础到生产实践">
<meta property="og:description" content="{e(meta_desc, quote=True)}">
<meta property="og:url" content="{e(site_url, quote=True)}">
<meta name="twitter:card" content="summary">
<link rel="canonical" href="{e(site_url, quote=True)}">
<link rel="icon" type="image/svg+xml" href="assets/favicon.svg">
<script>{md2html.THEME_INIT_JS}</script>
<link rel="stylesheet" href="assets/style.css">
</head>
<body>
<div class="wrap">

<header class="hero">
  <div class="hero-top">
    <div>
      <h1>Python 200 天</h1>
      <p class="sub">从语法基础到生产级实战 —— 每天一课，每课都有真机跑过的代码、图解与练习。</p>
    </div>
    <button class="theme-btn" type="button">☀️ 浅色</button>
  </div>
  <div class="badges">{''.join(badges)}</div>
  <div class="bar"><i style="width:{pct:.2f}%"></i></div>
  <p class="sub" style="margin:0">教材交付 <b>{done}</b> / {total} 天（{pct:.1f}%）· 状态：{e(phase_name)}</p>
</header>

<div class="my-prog" id="my-prog">
  <span>我的学习进度：<b id="my-done">0</b> / {total} 天（<span id="my-pct">0.0%</span>）</span>
  <div class="bar"><i id="my-bar" style="width:0%"></i></div>
  <button type="button" id="my-reset" title="清空本地学习记录">重置</button>
</div>

<div class="stats">{stat_html}</div>

<h2>全部课程 <span class="muted">按阶段分组</span></h2>
<input id="q" type="search" placeholder="输入天数、主题或知识点过滤，例如 170、装饰器、JWT、Docker…" autocomplete="off">
<p id="count"></p>
{''.join(ph_html)}

<footer>
  <span>本站由 <code>site/build.py</code> 依据仓库真实数据生成</span>
  <span>·</span>
  <a href="{repo_url}" rel="noopener">GitHub 源码仓库</a>
  <span>·</span>
  <span>全部课程正文、代码、图解与练习清单均已构建</span>
</footer>

</div>
<script>
(function () {{
  var q = document.getElementById('q');
  var count = document.getElementById('count');
  var items = [].slice.call(document.querySelectorAll('.days li[data-t]'));
  var indexMap = {{}};

  function apply() {{
    var v = q.value.trim().toLowerCase();
    var hit = 0;
    items.forEach(function (li) {{
      var hay = li.dataset.t + ' ' + (indexMap[li.dataset.d] || '');
      var show = !v || hay.indexOf(v) !== -1;
      li.style.display = show ? '' : 'none';
      if (show) hit++;
    }});
    [].slice.call(document.querySelectorAll('details.phase')).forEach(function (d) {{
      var vis = [].slice.call(d.querySelectorAll('.days li[data-t]'))
        .some(function (li) {{ return li.style.display !== 'none'; }});
      d.style.display = (v && !vis) ? 'none' : '';
      if (v && vis) d.open = true;
    }});
    count.textContent = v ? ('匹配 ' + hit + ' 门课程') : ('共 ' + items.length + ' 门课程');
  }}
  q.addEventListener('input', apply);
  apply();

  fetch('search-index.json').then(function (r) {{ return r.ok ? r.json() : []; }}).then(function (rows) {{
    rows.forEach(function (row) {{
      indexMap[String(row.num)] = (row.headings || []).join(' ').toLowerCase();
    }});
    if (q.value.trim()) apply();
  }}).catch(function () {{}});

  // 本地学习进度（localStorage）
  var totalDays = {total};
  function loadDone() {{
    try {{
      var raw = localStorage.getItem('py200-done');
      var arr = raw ? JSON.parse(raw) : [];
      return Array.isArray(arr) ? arr : [];
    }} catch (e) {{ return []; }}
  }}
  function renderDone() {{
    var arr = loadDone();
    var set = {{}};
    arr.forEach(function (n) {{ set[String(n)] = true; }});
    var doneCount = 0;
    items.forEach(function (li) {{
      var ok = !!set[li.dataset.d];
      li.classList.toggle('is-done', ok);
      if (ok) doneCount++;
    }});
    var pct = totalDays ? (doneCount / totalDays * 100) : 0;
    document.getElementById('my-done').textContent = String(doneCount);
    document.getElementById('my-pct').textContent = pct.toFixed(1) + '%';
    document.getElementById('my-bar').style.width = pct.toFixed(2) + '%';
  }}
  document.getElementById('my-reset').addEventListener('click', function () {{
    if (!confirm('确定清空本地已学标记？')) return;
    try {{ localStorage.removeItem('py200-done'); }} catch (e) {{}}
    renderDone();
  }});
  renderDone();

  // 手动主题切换
  var btn = document.querySelector('.theme-btn');
  function currentTheme() {{
    var attr = document.documentElement.getAttribute('data-theme');
    if (attr === 'dark' || attr === 'light') return attr;
    return (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches) ? 'light' : 'dark';
  }}
  function paintTheme(t) {{
    btn.textContent = t === 'dark' ? '☀️ 浅色' : '🌙 深色';
  }}
  paintTheme(currentTheme());
  btn.addEventListener('click', function () {{
    var next = currentTheme() === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    try {{ localStorage.setItem('py200-theme', next); }} catch (e) {{}}
    paintTheme(next);
  }});
}})();
</script>
</body>
</html>
"""


def ascii_name(name: str, used: set) -> str:
    """把文件名转成纯 ASCII，避免 GitHub Pages 整站构建失败。

    实测教训：全量版首次发布时，站点里有 33 个含中文名的文件
    （如 `01-ast基础操作.py`），GitHub Pages 直接不重建——**整站挂掉**，
    连完全没有中文名的目录也 404。B 版能上是因为它只有 4 个 ASCII 文件名。

    所以站点副本一律用 ASCII 名，原始中文名以注释形式保留在文件头，
    不丢信息。冲突时补 -2 / -3 序号。
    """
    import re as _re
    stem, ext = os.path.splitext(name)
    safe = _re.sub(r"[^A-Za-z0-9._-]", "", stem) or "file"
    safe = safe.strip("-.") or "file"
    cand, n = safe, 1
    while cand.lower() in used:
        n += 1
        cand = f"{safe}-{n}"
    used.add(cand.lower())
    return cand + ext


def build_lessons(repo: Path, out: Path, days: list[Day]) -> dict:
    """为每一门课生成独立 HTML 页面，并把 code/ 源码拷进去供下载。"""
    ordered = sorted(days, key=lambda d: d.num)
    stats = {"pages": 0, "code_files": 0, "subpages": 0, "mermaid": 0, "errors": []}

    for i, day in enumerate(ordered):
        src = repo / "days" / day.slug
        dst = out / day.url_slug
        dst.mkdir(parents=True, exist_ok=True)

        prev_day = ordered[i - 1] if i > 0 else None
        next_day = ordered[i + 1] if i < len(ordered) - 1 else None

        # 代码拷进站点，可直接下载（含嵌套目录与非 .py 文件，如 Dockerfile/requirements）
        cdir = src / "code"
        code_routes: dict[str, str] = {}
        if cdir.is_dir():
            target = dst / "code"
            target.mkdir(exist_ok=True)
            used: dict[str, set] = {}
            dir_used: dict[str, set] = {}
            dir_map: dict[tuple, str] = {}
            listing = []
            for f in sorted(cdir.rglob("*")):
                if not f.is_file() or "__pycache__" in f.parts or f.suffix == ".pyc":
                    continue
                rel = f.relative_to(cdir)
                try:
                    # 逐段转 ASCII。目录名单独注册一次并复用（否则每个文件都会
                    # 让同名目录"撞名"加序号）；目录与文件用各自的冲突集合，
                    # 避免 broken/ 与 broken.py 这类合法共存被误判。
                    ascii_parts = []
                    for depth, comp in enumerate(rel.parts[:-1], start=1):
                        key = ("/".join(ascii_parts), comp)
                        if key not in dir_map:
                            dir_map[key] = ascii_name(
                                comp, dir_used.setdefault("/".join(ascii_parts), set()))
                        ascii_parts.append(dir_map[key])
                        code_routes["/".join(rel.parts[:depth])] = "/".join(ascii_parts)
                    ascii_parts.append(
                        ascii_name(rel.name, used.setdefault("/".join(ascii_parts), set())))
                    ascii_rel = Path(*ascii_parts)
                    code_routes[rel.as_posix()] = ascii_rel.as_posix()
                    dest = target / ascii_rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if f.suffix == ".py":
                        text = f.read_text(encoding="utf-8")
                        if ascii_rel.name != f.name:
                            # 原始中文名写进文件头，信息不丢
                            text = f"# 原文件名：{f.name}\n{text}"
                        dest.write_text(text, encoding="utf-8")
                    else:
                        shutil.copy2(f, dest)
                    stats["code_files"] += 1
                    listing.append((ascii_rel.as_posix(), rel.as_posix()))
                except Exception as e:
                    stats["errors"].append(f"{day.slug}/{rel.as_posix()} 拷贝失败: {e}")
            if listing:
                parents = {Path(".")}
                parents.update(Path(a).parent for a, _ in listing)
                for parent in sorted(parents,
                                     key=lambda p: (len(p.parts), p.as_posix())):
                    prefix = parent.as_posix()
                    if prefix == ".":
                        prefix = ""
                    rows = []
                    for ascii_rel, orig_rel in listing:
                        if prefix and not ascii_rel.startswith(prefix + "/"):
                            continue
                        rel_link = ascii_rel[len(prefix) + 1:] if prefix else ascii_rel
                        rows.append(
                            f'<li><a href="{html.escape(rel_link, quote=True)}">'
                            f'{html.escape(rel_link)}</a>'
                            + (f'<span class="orig">原名：{html.escape(orig_rel)}</span>'
                               if ascii_rel != orig_rel else "")
                            + "</li>"
                        )
                    depth = 0 if parent == Path(".") else len(parent.parts)
                    index = target / parent / "index.html"
                    index.parent.mkdir(parents=True, exist_ok=True)
                    index.write_text(
                        f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
                        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
                        f'<title>Day {day.num} 代码</title>'
                        f'<link rel="stylesheet" href="{"../" * (depth + 2)}assets/style.css"></head>'
                        f'<body><div class="wrap"><p><a href="{"../" * (depth + 1)}index.html">'
                        f'← 返回 Day {day.num} 正文</a></p>'
                        f'<h2>Day {day.num} · {html.escape(day.title)}</h2>'
                        f'<ul class="days">{"".join(rows)}</ul></div></body></html>',
                        encoding="utf-8")

        # 附加笔记页：notes/*.md（如 Day 023–027）
        notes_dir = src / "notes"
        notes_routes: dict[str, str] = {}
        notes_entries: list[tuple[str, str, Path]] = []
        if notes_dir.is_dir():
            used_notes: set[str] = set()
            for nf in sorted(notes_dir.glob("*.md")):
                safe = ascii_name(nf.stem, used_notes)
                out_name = f"notes-{safe}.html"
                notes_routes[nf.name] = out_name
                ntitle = nf.stem.replace("-", " ").strip()
                ntext = nf.read_text(encoding="utf-8")
                nh1 = H1.search(ntext)
                if nh1:
                    ntitle = nh1.group(1).strip()
                day.notes.append((out_name, f"笔记：{ntitle}"))
                notes_entries.append((out_name, ntitle, nf))

        # 正文
        readme = src / "README.md"
        if readme.exists():
            md = readme.read_text(encoding="utf-8")
            stats["mermaid"] += md2html.count_mermaid_blocks(md)
            try:
                page = md2html.render_lesson(
                    md, day=day, prev_day=prev_day, next_day=next_day,
                    all_days=ordered, site_root="..", code_routes=code_routes,
                    notes_routes=notes_routes,
                    site_url=f"https://{CUSTOM_DOMAIN}",
                )
                (dst / "index.html").write_text(page, encoding="utf-8")
                stats["pages"] += 1
            except Exception as e:
                stats["errors"].append(f"{day.slug} 正文渲染失败: {type(e).__name__}: {e}")

        # 附属页：练习 / 图解
        for sub, fname in (("exercises", "checklist.md"), ("diagrams", "README.md")):
            p = src / sub / fname
            if not p.exists():
                continue
            try:
                title = "练习与清单" if sub == "exercises" else "图解"
                (dst / f"{sub}.html").write_text(
                    md2html.render_subpage(
                        p.read_text(encoding="utf-8"),
                        title=f"Day {day.num} · {title}", day=day,
                        all_days=ordered, source_subdir=sub,
                        code_routes=code_routes, notes_routes=notes_routes,
                    ),
                    encoding="utf-8")
                stats["subpages"] += 1
            except Exception as e:
                stats["errors"].append(f"{day.slug}/{sub} 渲染失败: {type(e).__name__}: {e}")

        for out_name, ntitle, nf in notes_entries:
            try:
                (dst / out_name).write_text(
                    md2html.render_subpage(
                        nf.read_text(encoding="utf-8"),
                        title=f"Day {day.num} · {ntitle}", day=day,
                        all_days=ordered, source_subdir="notes",
                        code_routes=code_routes, notes_routes=notes_routes,
                    ),
                    encoding="utf-8")
                stats["subpages"] += 1
            except Exception as e:
                stats["errors"].append(f"{day.slug}/notes/{nf.name} 渲染失败: {type(e).__name__}: {e}")

    return stats


FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <rect width="64" height="64" rx="14" fill="#0d1117"/>
  <rect x="4" y="4" width="56" height="56" rx="11" fill="none" stroke="#30363d" stroke-width="2"/>
  <text x="32" y="41" text-anchor="middle" font-family="ui-monospace, monospace" font-size="24" font-weight="700" fill="#58a6ff">Py</text>
</svg>
"""


def build(repo: Path, out: Path) -> dict:
    days = load_days(repo / "days")
    phases = parse_phases(repo / "README.md")
    assign_phases(days, phases)
    info = git_info(repo)
    prog = load_progress(repo, days, info)

    (out / "assets").mkdir(parents=True, exist_ok=True)
    (out / "assets" / "style.css").write_text(CSS, encoding="utf-8")
    (out / "assets" / "favicon.svg").write_text(FAVICON_SVG, encoding="utf-8")

    # 静态资源：课程页样式 + 本地 mermaid（不依赖 CDN）
    src_assets = Path(__file__).resolve().parent / "assets"
    for name in ("lesson.css", "mermaid.min.js"):
        s = src_assets / name
        if s.exists():
            shutil.copy2(s, out / "assets" / name)
        elif name == "mermaid.min.js":
            print(f"⚠️ 缺少 {s}，mermaid 图将无法渲染")

    lesson_stats = {"pages": 0, "code_files": 0, "subpages": 0, "mermaid": 0, "errors": []}
    if days and not (out / ".index-only").exists():
        lesson_stats = build_lessons(repo, out, days)
    if lesson_stats["errors"]:
        for err in lesson_stats["errors"]:
            print(f"❌ {err}", file=sys.stderr)
        raise SystemExit(f"站点构建失败：{len(lesson_stats['errors'])} 个渲染/拷贝错误")

    (out / "index.html").write_text(render_index_html(days, phases, prog, info), encoding="utf-8")

    out.joinpath("CNAME").write_text(CUSTOM_DOMAIN + "\n", encoding="utf-8")
    out.joinpath(".nojekyll").touch()

    site_url = f"https://{CUSTOM_DOMAIN}"
    out.joinpath("robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {site_url}/sitemap.xml\n",
        encoding="utf-8",
    )

    lastmod = prog.get("last_updated") or ""
    urls = [f"{site_url}/"] + [f"{site_url}/{d.url_slug}/" for d in days]
    sm_lines = ['<?xml version="1.0" encoding="UTF-8"?>',
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        lm = f"<lastmod>{html.escape(lastmod)}</lastmod>" if lastmod else ""
        sm_lines.append(f"  <url><loc>{html.escape(u)}</loc>{lm}</url>")
    sm_lines.append("</urlset>\n")
    out.joinpath("sitemap.xml").write_text("\n".join(sm_lines), encoding="utf-8")

    search_index = [
        {"num": d.num, "title": d.title, "phase": d.phase_name, "headings": d.headings}
        for d in days
    ]
    out.joinpath("search-index.json").write_text(
        json.dumps(search_index, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    # 便于机器读取的清单
    manifest = {
        "generated_for_day": prog["current_day"],
        "total_days": prog["total_days"],
        "phase": prog.get("phase", ""),
        "days": [
            {"num": d.num, "title": d.title, "slug": d.slug,
             "code": d.has_code, "exercises": d.has_exercises,
             "diagrams": d.has_diagrams, "notes": len(d.notes)}
            for d in days
        ],
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 404 页
    (out / "404.html").write_text(
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>404</title><style>body{font-family:sans-serif;background:#0d1117;color:#e6edf3;"
        "display:flex;align-items:center;justify-content:center;height:100vh;margin:0;text-align:center}"
        "a{color:#58a6ff}</style></head><body><div><h1>404</h1>"
        "<p>这一课还没写，或者地址不对。</p><p><a href='/'>回到首页</a></p></div></body></html>",
        encoding="utf-8",
    )
    return prog


def main() -> int:
    # Windows 控制台默认 GBK，emoji/中文打印会抛 UnicodeEncodeError
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="生成 Python-200-days 静态站")
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    prog = build(REPO, out)
    print(f"✅ 站点已生成：{out}")
    print(f"   Day {prog['current_day']}/{prog['total_days']} · {prog.get('phase','')}")
    for f in sorted(out.rglob("*")):
        if f.is_file():
            print(f"   {f.relative_to(out)}  ({f.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
