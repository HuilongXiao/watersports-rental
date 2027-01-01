#!/usr/bin/env python3
"""版本号一致性检查（只读脚本，不修改任何文件）。

检查四处版本号是否完全一致：
  1. frontend/src/pages/CatalogSettings.tsx 的 APP_VERSION
  2. CHANGELOG.md 最新一条标题
  3. docker-compose.nas.yml 的镜像标签
  4. docker-compose.cloud.yml 的镜像标签

额外检查：本地是否存在对应的 vX.Y.Z git 标签（不存在只提示，不算失败）。

用法：
    python scripts/check_version.py

退出码：全部一致 0；任一处不一致或文件缺失 1。
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

APP_VERSION_FILE = "frontend/src/pages/CatalogSettings.tsx"
CHANGELOG_FILE = "CHANGELOG.md"
NAS_COMPOSE_FILE = "docker-compose.nas.yml"
CLOUD_COMPOSE_FILE = "docker-compose.cloud.yml"

VERSION_PATTERN = r"\d+\.\d+\.\d+"


def read_text(relative_path: str) -> str | None:
    """读取文件文本；文件不存在返回 None，读取失败抛给调用方处理。"""
    path = ROOT / relative_path
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def find_app_version() -> str | None:
    text = read_text(APP_VERSION_FILE)
    if text is None:
        return None
    match = re.search(r"APP_VERSION\s*=\s*['\"](" + VERSION_PATTERN + r")['\"]", text)
    return match.group(1) if match else None


def find_changelog_version() -> str | None:
    text = read_text(CHANGELOG_FILE)
    if text is None:
        return None
    match = re.search(r"^##\s*v(" + VERSION_PATTERN + r")", text, re.MULTILINE)
    return match.group(1) if match else None


def find_compose_version(relative_path: str) -> str | None:
    text = read_text(relative_path)
    if text is None:
        return None
    match = re.search(
        r"^\s*image:\s*watersports-rental:(" + VERSION_PATTERN + r")", text, re.MULTILINE
    )
    return match.group(1) if match else None


def local_tags() -> list[str]:
    """读取本地 git 标签；git 不可用时返回空列表。"""
    try:
        result = subprocess.run(
            ["git", "-C", str(ROOT), "tag", "-l"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def main() -> int:
    checks = [
        ("设置页 APP_VERSION", APP_VERSION_FILE, find_app_version()),
        ("CHANGELOG 最新版本", CHANGELOG_FILE, find_changelog_version()),
        ("NAS compose 镜像标签", NAS_COMPOSE_FILE, find_compose_version(NAS_COMPOSE_FILE)),
        ("腾讯云 compose 镜像标签", CLOUD_COMPOSE_FILE, find_compose_version(CLOUD_COMPOSE_FILE)),
    ]

    print("版本号一致性检查")
    print("-" * 56)

    missing: list[str] = []
    found: dict[str, str] = {}

    for label, path, version in checks:
        if version is None:
            missing.append(label)
            print(f"[FAIL] {label:<20} {path} —— 未找到版本号或文件缺失")
        else:
            found[label] = version
            print(f"[OK]   {label:<20} {path} = {version}")

    print("-" * 56)

    if missing:
        print(f"结论：{len(missing)} 处无法读取版本号，检查失败。")
        return 1

    distinct = sorted(set(found.values()))
    if len(distinct) > 1:
        print("结论：版本号不一致。")
        for label, version in found.items():
            print(f"  - {label}：{version}")
        newest = max(distinct, key=lambda v: tuple(int(p) for p in v.split(".")))
        print(f"建议：统一为 {newest}（四处必须完全一致）")
        return 1

    version = distinct[0]
    print(f"结论：四处版本号一致，均为 {version}。")

    tag_name = f"v{version}"
    tags = local_tags()
    if not tags:
        print(f"[提示] 未能读取本地 git 标签（git 不可用或不在仓库内），请手动确认 {tag_name} 是否存在。")
    elif tag_name in tags:
        print(f"[OK]   本地已存在 git 标签 {tag_name}")
    else:
        print(f"[提示] 本地没有 git 标签 {tag_name}")
        print(f"       发布时请执行：git tag -a {tag_name} -m \"{tag_name}\" && git push origin {tag_name}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
