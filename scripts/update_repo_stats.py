#!/usr/bin/env python3
"""按 Git 跟踪文件刷新 README 统计；--check 用于 CI 检查是否过期。"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
README = REPO / "README.md"


def tracked_files() -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=REPO, check=True, capture_output=True
    )
    return [name for name in result.stdout.decode("utf-8").split("\0") if name]


def collect_stats() -> tuple[int, int]:
    files = tracked_files()
    python_files = [name for name in files if name.endswith(".py")]
    newlines = 0
    for name in python_files:
        newlines += (REPO / name).read_bytes().count(b"\n")
    return len(files), newlines


def refresh(text: str, files: int, lines: int) -> str:
    text, file_count = re.subn(
        r"(\| 📂 总文件数 \| \*\*)[\d,]+( 个\*\* \|)",
        rf"\g<1>{files:,}\2",
        text,
    )
    text, line_count = re.subn(
        r"(\| 📄 总代码行数 \| \*\*)[\d,]+( 行\*\* \|)",
        rf"\g<1>{lines:,}\2",
        text,
    )
    if file_count != 1 or line_count != 1:
        raise SystemExit("README 统计表格式不符合预期，未写入")
    return text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="只检查，不修改文件")
    args = parser.parse_args()
    files, lines = collect_stats()
    current = README.read_text(encoding="utf-8")
    updated = refresh(current, files, lines)
    if args.check:
        if current != updated:
            print(f"统计已过期：应为 {files:,} 个文件、{lines:,} 行 Python 代码")
            return 1
        print(f"统计一致：{files:,} 个文件、{lines:,} 行 Python 代码")
        return 0
    if current != updated:
        README.write_text(updated, encoding="utf-8")
        print(f"已更新：{files:,} 个文件、{lines:,} 行 Python 代码")
    else:
        print(f"无需更新：{files:,} 个文件、{lines:,} 行 Python 代码")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
