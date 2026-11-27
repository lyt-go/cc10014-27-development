"""监理撤回签认流程的共享支撑：时间戳、排期变化台账、窗口匹配与下一班时段计算。

台账与快照都挂在业务行上随内存仓库持久化，保证“原签认证据和排期变化都能核对”。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store


def now_ts() -> str:
    """统一时间戳格式，便于台账与回执核对。"""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def append_schedule_ledger(sched: dict[str, Any], item: dict[str, Any]) -> None:
    """在排期窗口上追加一条排期变化台账（只追加、不改写历史）。"""
    sched.setdefault("排期变更台账", []).append(item)


def windows_of_process(process: str) -> list[dict[str, Any]]:
    """返回某工序下的全部施工窗口。"""
    return [
        s for s in store.rows("construction_schedule")
        if s.get("计划工序", "") == process
    ]


def match_window(process: str, slot: str | None = None) -> dict[str, Any] | None:
    """按工序（必要时再按施工时段）匹配窗口；无时段时取第一个窗口。"""
    windows = windows_of_process(process)
    if slot:
        for sched in windows:
            if str(sched.get("施工时段", "")) == str(slot):
                return sched
    return windows[0] if windows else None


def window_label(sched: dict[str, Any]) -> str:
    """窗口的人类可读标识，用于回执与班组答复。"""
    slot = sched.get("施工时段") or "全天"
    return f"{sched.get('计划工序', '')} {sched.get('开始日期', '')} {slot}"


def next_slot_for(process: str, current: dict[str, Any] | None) -> str:
    """计算班组下一班可继续的时段：优先同工序可恢复窗口，否则提示等待后续处理。"""
    for sched in windows_of_process(process):
        if current is not None and int(sched.get("id", 0)) == int(current.get("id", 0)):
            continue
        if sched.get("窗口处置") in (None, "", "已恢复") or sched.get("窗口可恢复"):
            return window_label(sched)
    if current is not None and current.get("窗口可恢复"):
        return f"{window_label(current)}（凭回执{current.get('撤回回执编号', '')}恢复后继续）"
    return "等待已开工部分的后续处理结论"
