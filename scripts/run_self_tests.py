#!/usr/bin/env python3
"""运行纯标准库离线 --self-test 脚本，用于本地回归与 CI 校验。"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DAYS = REPO / "days"
STDLIB = set(sys.stdlib_module_names)

# 已知耗时较长的基准测试、本地监听实验或依赖特定外部环境的脚本
SKIP_SCRIPTS = {
    "days/day-162-安全审计工具箱-一/code/03-audit-toolkit.py",
    "days/day-175-ansible-批量部署/code/03-healthcheck.py",
    "days/day-181-发布管理/code/04-release-pipeline.py",
    "days/day-184-运维平台-日志收集与可视化/code/05-bench-insert.py",
    "days/day-185-运维平台-一键部署与验收/code/02-deploy-oneclick.py",
    "days/day-192-代理池-ip-轮换/code/02-pitfall-connect-and-env.py",
    "days/day-192-代理池-ip-轮换/code/03-production-proxy-pool.py",
    "days/day-193-浏览器渲染与验证码识别/code/00-lab-target.py",
}


def is_pure_stdlib(path: Path, visited: set[Path] | None = None) -> bool:
    """递归检查脚本及其同目录本地模块是否仅依赖 Python 标准库。"""
    if visited is None:
        visited = set()
    resolved = path.resolve()
    if resolved in visited:
        return True
    visited.add(resolved)

    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            mods = [node.module.split(".")[0]]
        else:
            mods = []
        for mod in mods:
            if mod in STDLIB:
                continue
            sibling_py = path.parent / f"{mod}.py"
            sibling_pkg = path.parent / mod / "__init__.py"
            if sibling_py.exists():
                if not is_pure_stdlib(sibling_py, visited):
                    return False
                continue
            if sibling_pkg.exists():
                if not is_pure_stdlib(sibling_pkg, visited):
                    return False
                continue
            return False
    return True


def main() -> int:
    candidates: list[Path] = []
    for path in sorted(DAYS.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(REPO).as_posix()
        if rel in SKIP_SCRIPTS:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "--self-test" not in text or "if __name__" not in text:
            continue
        if is_pure_stdlib(path):
            candidates.append(path)

    failed: list[tuple[str, str]] = []
    for path in candidates:
        rel = path.relative_to(REPO).as_posix()
        try:
            res = subprocess.run(
                [sys.executable, path.name, "--self-test"],
                cwd=path.parent,
                capture_output=True,
                text=True,
                timeout=15,
            )
            if res.returncode != 0:
                msg = (res.stderr or res.stdout).strip().splitlines()
                failed.append((rel, msg[-1] if msg else f"exit {res.returncode}"))
        except subprocess.TimeoutExpired:
            failed.append((rel, "timeout"))

    passed = len(candidates) - len(failed)
    print(f"离线自测完成：{passed}/{len(candidates)} 通过（跳过 {len(SKIP_SCRIPTS)} 个）")
    for rel, reason in failed:
        print(f"  FAIL {rel}: {reason}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
