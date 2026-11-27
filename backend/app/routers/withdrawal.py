"""监理撤回签认流程专用路由。

覆盖：监理撤回、排期待处理清单、凭回执恢复窗口、已开工后续处理、
窗口可恢复性查询、班组在途开工请求。统一前缀 /api/withdrawals，
先于通用资源路由注册，避免与 /api/{module} 动态路径冲突。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from app.schemas import (
    ActionResult,
    CrewStartPayload,
    FollowUpPayload,
    RestorePayload,
    WithdrawPayload,
)
from app.services.change_order import WITHDRAW_ACTION, ChangeOrderService
from app.services.construction_schedule import ConstructionScheduleService

router = APIRouter(prefix="/api/withdrawals", tags=["监理撤回签认"])

change_service = ChangeOrderService()
schedule_service = ConstructionScheduleService()


@router.post("/change-orders/{entry_id}/withdraw", response_model=ActionResult)
def withdraw_change(entry_id: int, payload: WithdrawPayload) -> ActionResult:
    """监理撤回已签认的变更签证；同一条撤回请求重复提交只生效一次。"""
    entry = change_service.get_entry(entry_id)
    if entry is None:
        return ActionResult(ok=False, message=f"变更签证单 {entry_id} 不存在或已归档")
    # 撤回人与原因落到签证行，供证据链核对
    if payload.撤回人:
        entry["撤回人"] = payload.撤回人
    if payload.撤回原因:
        entry["撤回原因"] = payload.撤回原因
    if payload.备注:
        entry["撤回备注"] = payload.备注

    updated, message = change_service.run_action(entry_id, WITHDRAW_ACTION)
    return ActionResult(ok=updated is not None, message=message, entry=updated)


@router.get("/schedule/pending")
def schedule_pending() -> dict[str, Any]:
    """撤回同步到施工排期的待处理清单（排期主管工作台）。"""
    items = schedule_service.withdrawal_pending()
    return {"items": items, "total": len(items)}


@router.post("/schedule/restore", response_model=ActionResult)
def restore_window(payload: RestorePayload) -> ActionResult:
    """排期主管凭回执恢复未执行施工窗口。"""
    window, message = schedule_service.restore_window(
        payload.回执编号.strip(), payload.操作人
    )
    return ActionResult(ok=window is not None, message=message, entry=window)


@router.post("/schedule/follow-up", response_model=ActionResult)
def register_follow_up(payload: FollowUpPayload) -> ActionResult:
    """对已开工窗口登记后续处理结论。"""
    window, message = schedule_service.register_follow_up(
        payload.回执编号.strip() if payload.回执编号 else "",
        payload.处理结论,
        payload.处理人,
    )
    return ActionResult(ok=window is not None, message=message, entry=window)


@router.get("/schedule/recoverability")
def recoverability(
    计划工序: str = Query(..., alias="process"),
    施工时段: str | None = Query(default=None, alias="slot"),
) -> dict[str, Any]:
    """监理查询窗口还能否直接恢复。"""
    return schedule_service.recoverability(计划工序, 施工时段)


@router.post("/crew/start-request")
def crew_start_request(payload: CrewStartPayload) -> dict[str, Any]:
    """班组在途开工请求；撤回冲突时答复本次是否受理与下一班时段。"""
    return schedule_service.submit_crew_start(
        payload.班组编号, payload.计划工序, payload.备注, payload.施工时段
    )
