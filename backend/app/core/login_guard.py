"""登录失败锁定：按来源 IP + 按账号两个维度。

IP 维度规则：
- 同一 IP 5 分钟内失败 5 次：锁定 24 小时；
- 同一 IP 10 分钟内失败 10 次：永久锁定。

账号维度规则（防止换 IP 撞同一账号）：
- 同一用户名 10 分钟内累计失败 10 次：该用户名暂时拒绝登录，窗口滑过后自动恢复。

失败计数保存在进程内存（重启后清空）；IP 锁定记录写入
``data/login_ip_blocks.json``，容器重启后依然生效。
永久锁定可通过删除该文件中对应 IP 的条目解除。
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

SHORT_WINDOW_SECONDS = 5 * 60
LONG_WINDOW_SECONDS = 10 * 60
SHORT_WINDOW_LIMIT = 5
LONG_WINDOW_LIMIT = 10
LOCK_SECONDS = 24 * 60 * 60

# 账号维度：同一用户名 10 分钟内失败 10 次后暂时拒绝登录。
ACCOUNT_WINDOW_SECONDS = 10 * 60
ACCOUNT_LIMIT = 10
ACCOUNT_MAX_TRACKED = 2000

BLOCK_FILE = Path(os.getenv("LOGIN_IP_BLOCK_FILE", "data/login_ip_blocks.json"))

_lock = threading.Lock()
_failures: dict[str, list[float]] = {}
_account_failures: dict[str, list[float]] = {}


@dataclass(frozen=True)
class BlockStatus:
    permanent: bool
    retry_after: int | None = None


def _load_blocks() -> dict:
    try:
        return json.loads(BLOCK_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        logger.warning("读取登录 IP 锁定文件失败，本次按无锁定处理：%s", BLOCK_FILE)
        return {}


def _save_blocks(blocks: dict) -> None:
    BLOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = BLOCK_FILE.with_name(BLOCK_FILE.name + ".tmp")
    tmp.write_text(json.dumps(blocks, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(BLOCK_FILE)


def check_block(client_ip: str) -> BlockStatus | None:
    """返回当前 IP 的锁定状态；未锁定或已到期时返回 None。"""
    now = time.time()
    with _lock:
        blocks = _load_blocks()
        entry = blocks.get(client_ip)
        if not entry:
            return None
        if entry.get("permanent"):
            return BlockStatus(permanent=True)
        until = float(entry.get("blocked_until") or 0)
        if until > now:
            return BlockStatus(permanent=False, retry_after=int(until - now) + 1)
        # 24 小时锁定已到期，清除记录，允许重新尝试。
        blocks.pop(client_ip, None)
        _save_blocks(blocks)
        return None


def record_failure(client_ip: str) -> BlockStatus | None:
    """记录一次登录失败；触发锁定时返回新的锁定状态。"""
    now = time.time()
    with _lock:
        timestamps = [ts for ts in _failures.get(client_ip, []) if now - ts <= LONG_WINDOW_SECONDS]
        timestamps.append(now)
        _failures[client_ip] = timestamps

        # 先判断永久锁定：10 分钟内累计 10 次。
        if len(timestamps) >= LONG_WINDOW_LIMIT:
            blocks = _load_blocks()
            blocks[client_ip] = {
                "permanent": True,
                "blocked_at": now,
                "last_attempt_at": now,
                "attempts": len(timestamps),
            }
            _save_blocks(blocks)
            _failures.pop(client_ip, None)
            return BlockStatus(permanent=True)

        # 再判断 24 小时锁定：5 分钟内累计 5 次。
        short_count = sum(1 for ts in timestamps if now - ts <= SHORT_WINDOW_SECONDS)
        if short_count >= SHORT_WINDOW_LIMIT:
            blocks = _load_blocks()
            blocks[client_ip] = {
                "permanent": False,
                "blocked_until": now + LOCK_SECONDS,
                "blocked_at": now,
                "last_attempt_at": now,
                "attempts": len(timestamps),
            }
            _save_blocks(blocks)
            # 保留本次窗口内的失败时间戳：锁定期间继续尝试可触发永久锁定。
            return BlockStatus(permanent=False, retry_after=LOCK_SECONDS)

        return None


def record_blocked_attempt(client_ip: str) -> BlockStatus | None:
    """记录一次「已被 24 小时锁定仍继续尝试」的请求。

    只检查 10 分钟内累计 10 次的永久锁定条件；满足时返回永久锁定状态。
    """
    now = time.time()
    with _lock:
        timestamps = [ts for ts in _failures.get(client_ip, []) if now - ts <= LONG_WINDOW_SECONDS]
        timestamps.append(now)
        if len(timestamps) < LONG_WINDOW_LIMIT:
            _failures[client_ip] = timestamps
            # 仍在 24 小时锁定中：刷新最后尝试时间与累计次数，便于后台查看。
            blocks = _load_blocks()
            entry = blocks.get(client_ip)
            if entry:
                entry["last_attempt_at"] = now
                entry["attempts"] = int(entry.get("attempts") or SHORT_WINDOW_LIMIT) + 1
                blocks[client_ip] = entry
                _save_blocks(blocks)
            return None
        blocks = _load_blocks()
        blocks[client_ip] = {
            "permanent": True,
            "blocked_at": now,
            "last_attempt_at": now,
            "attempts": len(timestamps),
        }
        _save_blocks(blocks)
        _failures.pop(client_ip, None)
        return BlockStatus(permanent=True)


def _account_key(username: str) -> str:
    return (username or "").strip().lower()


def account_retry_after(username: str) -> int | None:
    """该用户名若已在窗口内超限，返回剩余等待秒数；未超限返回 None。"""
    key = _account_key(username)
    if not key:
        return None
    now = time.time()
    with _lock:
        timestamps = [
            ts for ts in _account_failures.get(key, []) if now - ts <= ACCOUNT_WINDOW_SECONDS
        ]
        if not timestamps:
            _account_failures.pop(key, None)
            return None
        _account_failures[key] = timestamps
        if len(timestamps) < ACCOUNT_LIMIT:
            return None
        return int(ACCOUNT_WINDOW_SECONDS - (now - timestamps[0])) + 1


def record_account_failure(username: str) -> None:
    """记录一次该用户名的登录失败，并清理窗口外的旧记录。"""
    key = _account_key(username)
    if not key:
        return
    now = time.time()
    with _lock:
        timestamps = [
            ts for ts in _account_failures.get(key, []) if now - ts <= ACCOUNT_WINDOW_SECONDS
        ]
        timestamps.append(now)
        _account_failures[key] = timestamps
        if len(_account_failures) > ACCOUNT_MAX_TRACKED:
            for stale_key in [
                k for k, v in _account_failures.items() if not v or now - v[-1] > ACCOUNT_WINDOW_SECONDS
            ]:
                _account_failures.pop(stale_key, None)


def clear_account_failures(username: str) -> None:
    """登录成功后清空该用户名的失败计数。"""
    key = _account_key(username)
    if not key:
        return
    with _lock:
        _account_failures.pop(key, None)


def list_blocks() -> list[dict]:
    """返回当前有效的封禁记录（已到期的 24 小时锁定不返回）。"""
    now = time.time()
    with _lock:
        result: list[dict] = []
        for ip, entry in _load_blocks().items():
            permanent = bool(entry.get("permanent"))
            until = float(entry.get("blocked_until") or 0)
            if not permanent and until <= now:
                continue
            attempts = entry.get("attempts")
            if attempts is None:
                # 旧记录没有尝试次数：按触发规则回填（24 小时=5 次，永久=10 次）
                attempts = LONG_WINDOW_LIMIT if permanent else SHORT_WINDOW_LIMIT
            result.append(
                {
                    "ip": ip,
                    "permanent": permanent,
                    "attempts": int(attempts),
                    "blocked_at": entry.get("blocked_at"),
                    "blocked_until": None if permanent else until,
                    "last_attempt_at": entry.get("last_attempt_at")
                    or entry.get("blocked_at"),
                }
            )
        result.sort(key=lambda item: float(item["last_attempt_at"] or 0), reverse=True)
        return result


def remove_block(client_ip: str) -> bool:
    """解除指定 IP 的封禁；不存在时返回 False。"""
    with _lock:
        blocks = _load_blocks()
        if client_ip not in blocks:
            return False
        blocks.pop(client_ip, None)
        _save_blocks(blocks)
        _failures.pop(client_ip, None)
        return True
