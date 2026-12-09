"""一次性数据维护：修正异常的历史订单完成时间。

背景：此前完成历史日期订单时，完成时间记录为操作当下，导致部分订单
「完成日期与开始日期不同日」或「完成时分早于开始时分」。

规则（北京时间）：
- 命中：complete_at 非空，且完成日期 != 开始日期，或完成时分 < 开始时分；
- 修正：complete_at = start_at + 2 小时（跨午夜时自然落到次日）；
- 同步：该订单已返还船只的 returned_at 改为相同时间。

只执行一次：成功后写入 data/maintenance_complete_at_fix.json；
文件已存在则跳过，因此容器重启不会重复执行。
本模块与对应接口为临时维护代码，下一次发布将移除。
"""

from __future__ import annotations

import json
import logging
import os
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from app.core.config import SQLITE_PATH
from app.core.time_utils import BUSINESS_TZ, utc_now
from app.db.session import SessionLocal
from app.models.boat import BoatDispatch
from app.models.order import Order

logger = logging.getLogger(__name__)

FIX_HOURS = 2
FLAG_PATH = Path(SQLITE_PATH).parent / "maintenance_complete_at_fix.json"


def _write_flag(payload: dict) -> None:
    tmp = FLAG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, FLAG_PATH)


def read_fix_status() -> dict | None:
    """读取一次性维护的执行结果；未执行过返回 None。"""
    try:
        if not FLAG_PATH.is_file():
            return None
        return json.loads(FLAG_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - 读取失败按未执行处理，不影响业务
        logger.exception("读取完成时间维护状态失败")
        return None


def acknowledge_fix() -> bool:
    """标记提示已确认（只影响提示展示，不重复修改数据）。"""
    status = read_fix_status()
    if status is None:
        return False
    status["acknowledged"] = True
    _write_flag(status)
    return True


def _needs_fix(start_at, complete_at) -> bool:
    start_bj = start_at.astimezone(BUSINESS_TZ)
    complete_bj = complete_at.astimezone(BUSINESS_TZ)
    if complete_bj.date() != start_bj.date():
        return True
    return complete_bj.time() < start_bj.time()


def run_complete_at_fix() -> None:
    """应用启动时调用；已执行过则直接返回。"""
    if FLAG_PATH.exists():
        return

    affected_orders = 0
    affected_dispatches = 0
    db = SessionLocal()
    try:
        orders = db.scalars(
            select(Order).where(Order.complete_at.is_not(None), Order.start_at.is_not(None))
        ).all()
        for order in orders:
            if not _needs_fix(order.start_at, order.complete_at):
                continue
            new_complete_at = order.start_at + timedelta(hours=FIX_HOURS)
            order.complete_at = new_complete_at
            affected_orders += 1
            dispatches = db.scalars(
                select(BoatDispatch).where(
                    BoatDispatch.order_id == order.id,
                    BoatDispatch.returned.is_(True),
                    BoatDispatch.returned_at.is_not(None),
                )
            ).all()
            for dispatch in dispatches:
                dispatch.returned_at = new_complete_at
                affected_dispatches += 1
        db.commit()
    except Exception:  # noqa: BLE001 - 维护失败不能阻塞应用启动
        db.rollback()
        logger.exception("修正历史订单完成时间失败，将在下次启动时重试")
        return
    finally:
        db.close()

    _write_flag(
        {
            "executed_at": utc_now().astimezone(BUSINESS_TZ).isoformat(),
            "affected_orders": affected_orders,
            "affected_dispatches": affected_dispatches,
            "acknowledged": False,
        }
    )
    logger.info(
        "完成时间维护执行完毕：修正订单 %s 条，同步船只返还时间 %s 条",
        affected_orders,
        affected_dispatches,
    )
