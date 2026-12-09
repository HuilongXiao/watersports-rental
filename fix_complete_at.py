#!/usr/bin/env python3
"""一次性维护脚本：修正「完成时间早于开始时间」或「完成日期与开始日期不同日」的订单。

规则（北京时间）：
- 命中条件：complete_at 非空，且
    1) 完成日期 != 开始日期；或
    2) 完成时分 < 开始时分。
- 修正：complete_at = start_at + 2 小时（日期随计算结果；跨午夜时自然落到次日）。
- 同步：该订单所有已返还船只的 boat_dispatches.returned_at 一并改为新的完成时间。

用法（在应用容器内执行）：
  docker cp fix_complete_at.py watersports-rental:/tmp/fix_complete_at.py
  # 先预览，不做任何修改
  docker exec watersports-rental python /tmp/fix_complete_at.py --dry-run
  # 确认后执行（执行前会自动备份数据库文件）
  docker exec watersports-rental python /tmp/fix_complete_at.py --apply

脚本幂等：修正后不再命中条件，重复执行不会重复修改。
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

BJ = timezone(timedelta(hours=8), name="Asia/Shanghai")
FIX_DELTA = timedelta(hours=2)


def default_db_path() -> str:
    url = os.getenv("DATABASE_URL", "")
    if url.startswith("sqlite:///"):
        return url[len("sqlite:///") :]
    if os.getenv("STATIC_DIR"):  # 容器内运行（Dockerfile.allinone 设置了 STATIC_DIR）
        return "/app/data/rental_app.db"
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "rental_app.db")


def parse_utc(value: str) -> datetime:
    """SQLite 中 UtcDateTime 存的是不带时区的 UTC 字符串。"""
    text = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def fmt_bj(dt_utc: datetime) -> str:
    return dt_utc.astimezone(BJ).strftime("%Y-%m-%d %H:%M")


def needs_fix(start_utc: datetime, complete_utc: datetime) -> bool:
    start_bj = start_utc.astimezone(BJ)
    complete_bj = complete_utc.astimezone(BJ)
    if complete_bj.date() != start_bj.date():
        return True
    return complete_bj.time() < start_bj.time()


def backup_database(db_path: str) -> str:
    stamp = datetime.now(BJ).strftime("%Y%m%d-%H%M%S")
    backup_path = f"{db_path}.bak-{stamp}"
    shutil.copy2(db_path, backup_path)
    return backup_path


def main() -> int:
    parser = argparse.ArgumentParser(description="修正异常完成时间的订单（一次性脚本）")
    parser.add_argument("--db", default=default_db_path(), help="SQLite 数据库文件路径")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="仅预览，不修改（默认）")
    mode.add_argument("--apply", action="store_true", help="执行修改（会先备份数据库）")
    args = parser.parse_args()

    db_path = os.path.abspath(args.db)
    if not os.path.exists(db_path):
        print(f"数据库不存在：{db_path}")
        return 2

    print(f"数据库：{db_path}")
    print(f"模式：{'执行修改' if args.apply else '仅预览（--dry-run）'}")

    con = sqlite3.connect(db_path)
    try:
        rows = con.execute(
            "SELECT id, order_number, start_at, complete_at FROM orders "
            "WHERE complete_at IS NOT NULL AND start_at IS NOT NULL"
        ).fetchall()

        affected: list[tuple[str, str, datetime, datetime, datetime]] = []
        for order_id, order_number, start_raw, complete_raw in rows:
            start_utc = parse_utc(start_raw)
            complete_utc = parse_utc(complete_raw)
            if not needs_fix(start_utc, complete_utc):
                continue
            affected.append(
                (order_id, order_number, start_utc, complete_utc, start_utc + FIX_DELTA)
            )

        print(f"扫描订单：{len(rows)} 条，命中需修正：{len(affected)} 条")
        if affected:
            print("\n订单号            开始时间(北京)      原完成时间(北京)    修正后完成时间(北京)")
            for _, order_number, start_utc, complete_utc, new_complete in affected:
                print(
                    f"{order_number:<18}{fmt_bj(start_utc):<20}"
                    f"{fmt_bj(complete_utc):<20}{fmt_bj(new_complete)}"
                )

        if not affected:
            print("无需修改。")
            return 0
        if not args.apply:
            print("\n未做任何修改。确认无误后加 --apply 执行。")
            return 0

        backup_path = backup_database(db_path)
        print(f"\n已备份数据库：{backup_path}")

        dispatch_updates = 0
        with con:  # 单事务
            for order_id, _, _, _, new_complete in affected:
                value = new_complete.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")
                con.execute(
                    "UPDATE orders SET complete_at = ? WHERE id = ?", (value, order_id)
                )
                cur = con.execute(
                    "UPDATE boat_dispatches SET returned_at = ? "
                    "WHERE order_id = ? AND returned = 1 AND returned_at IS NOT NULL",
                    (value, order_id),
                )
                dispatch_updates += cur.rowcount

        print(f"已修正订单：{len(affected)} 条；同步船只返还时间：{dispatch_updates} 条")
        print("完成。无需重启服务；如页面仍显示旧数据，刷新页面即可。")
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
