"""施工排期领域服务：排期制定与变更签证、工序编排联动，变更签认后自动调整。

新增监理撤回签认联动：
- 撤回结果进入待处理清单，区分“可恢复（未执行窗口）”与“已开工待处理”。
- 排期主管凭回执恢复未执行窗口；已开工部分登记后续处理。
- 班组在途开工请求与撤回冲突时，给出本次是否受理、下一班时段，并答复监理窗口能否直接恢复。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.withdraw_support import (
    append_schedule_ledger,
    match_window,
    next_slot_for,
    now_ts,
    window_label,
    windows_of_process,
)
from app.store import store


class ConstructionScheduleService(BaseModuleService):
    MODULE = "construction_schedule"
    ENTITY = "排期计划"
    OPERATION_TERM = "发布排期"
    LIST_FIELDS = [
        "计划工序", "施工时段", "开始日期", "结束日期", "资源配置", "里程碑节点",
        "编制人", "计划版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["计划工序", "开始日期", "结束日期"]
    STATUS_ORDER = ["编制中", "已发布", "执行中", "已延期"]
    ACTION_RULES = {"发布排期": "已发布", "启动执行": "执行中", "申请延期": "已延期"}
    NEGATIVE_ACTIONS = []

    def cross_module_verify(
        self, entry_id: int, action: str, entry: dict[str, Any]
    ) -> tuple[bool, str]:
        process = entry.get("计划工序", "")
        if action == "发布排期":
            # 对应工序必须已发布
            ws_rows = store.query_by_field("work_sequence", "工序名称", process)
            if ws_rows and all(r.get("status") == "待排期" for r in ws_rows):
                return False, f"对应工序「{process}」尚未发布，无法发布排期"
            # 对应安全交底必须已签认
            safety = store.query_by_field("safety_briefing", "交底工序", process)
            if not safety:
                return False, f"工序「{process}」缺少安全交底记录"
            if not any(s.get("status") == "已签认" for s in safety):
                return False, "安全交底尚未签认，不能发布排期"
        if action == "启动执行":
            # 检查是否有关联变更签证未处理
            cs = store.query_by_field("change_order", "影响工序", process)
            pending_changes = [c for c in cs if c.get("status") == "已提出"]
            if pending_changes:
                return False, f"工序「{process}」有{len(pending_changes)}条待签认变更"
        if action == "申请延期":
            # 检查是否有变更签证支撑延期
            cs = store.query_by_field("change_order", "影响工序", process)
            if not any(c.get("status") == "已签认" for c in cs):
                return False, "延期需要已签认的变更签证支撑"
        return True, ""

    def cross_module_effect(
        self, entry_id: int, action: str, entry: dict[str, Any]
    ) -> list[dict]:
        effects = []
        if action == "发布排期":
            process = entry.get("计划工序", "")
            # 排期发布后更新关联工序
            for ws_row in store.rows("work_sequence"):
                if ws_row.get("工序名称", "") == process and ws_row.get("status") == "已发布":
                    ws_row["排期已就绪"] = True
                    effects.append(dict(ws_row))
        elif action == "已延期":
            process = entry.get("计划工序", "")
            for ws_row in store.rows("work_sequence"):
                if ws_row.get("工序名称", "") == process:
                    ws_row["abnormal"] = True
                    effects.append(dict(ws_row))
        return effects

    # ═══════════════════════════════════════════════════════════════
    # 撤回联动：待处理清单、回执恢复、后续处理、班组开工冲突
    # ═══════════════════════════════════════════════════════════════
    def withdrawal_pending(self) -> list[dict[str, Any]]:
        """撤回同步过来的待处理清单：按回执展开，供排期主管办理。"""
        items: list[dict[str, Any]] = []
        for receipt in store.rows("withdrawal_receipt"):
            window = store.find(self.MODULE, int(receipt.get("窗口id", 0)))
            if window is None or not window.get("待处理"):
                continue
            items.append({
                "回执编号": receipt.get("回执编号"),
                "来源签证": receipt.get("来源签证"),
                "影响工序": receipt.get("影响工序"),
                "窗口id": window.get("id"),
                "施工窗口": window_label(window),
                "窗口处置": window.get("窗口处置"),
                "窗口可恢复": bool(window.get("窗口可恢复")),
                "恢复状态": window.get("恢复状态"),
                "撤回时间": receipt.get("撤回时间"),
                "撤回人": receipt.get("撤回人"),
                "撤回原因": receipt.get("撤回原因"),
            })
        return items

    def restore_window(
        self, receipt_no: str, operator: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        """排期主管凭回执恢复未执行窗口；已开工或回执无效均拒绝直接恢复。"""
        receipt = self._find_receipt(receipt_no)
        if receipt is None:
            return None, f"回执「{receipt_no}」不存在"
        window = store.find(self.MODULE, int(receipt.get("窗口id", 0)))
        if window is None:
            return None, "回执对应的施工窗口已不存在"
        if not window.get("待处理"):
            return None, f"该窗口已办理，当前恢复状态：{window.get('恢复状态', '')}"
        if not window.get("窗口可恢复"):
            return None, "该窗口已开工，不能直接恢复，须先登记后续处理"

        before_status = window.get("status", "")
        target_status = window.get("撤回前状态") or "已发布"
        window["status"] = target_status
        window["里程碑节点"] = window.get("撤回前里程碑", window.get("里程碑节点", ""))
        window["窗口处置"] = "已恢复"
        window["恢复状态"] = "已恢复"
        window["窗口可恢复"] = False
        window["待处理"] = False
        window["pending"] = target_status not in ("执行中",)
        window["恢复人"] = operator or "排期主管"
        window["恢复时间"] = now_ts()

        append_schedule_ledger(window, {
            "时间": now_ts(),
            "来源": f"回执{receipt_no}",
            "动作": "凭回执恢复窗口",
            "操作人": window["恢复人"],
            "变更前": {"里程碑节点": window.get("里程碑节点", ""), "status": before_status},
            "变更后": {"里程碑节点": window.get("里程碑节点", ""), "status": target_status},
            "回执编号": receipt_no,
        })

        receipt["恢复状态"] = "已恢复"
        # 同步同回执下在途、被裁定为不受理的开工请求：恢复后可按原时段继续
        for req in store.rows("crew_start_request"):
            if req.get("裁定回执") == receipt_no and req.get("受理结果") == "不予受理":
                req["请求状态"] = "恢复后可继续"
                req["下一班时段"] = window_label(window)
        return dict(window), f"已凭回执{receipt_no}恢复窗口「{window_label(window)}」"

    def recoverability(self, process: str, slot: str | None = None) -> dict[str, Any]:
        """监理查询窗口还能否直接恢复，并返回下一班时段建议。"""
        window = match_window(process, slot)
        if window is None:
            return {
                "计划工序": process, "施工时段": slot, "存在": False,
                "能否直接恢复": False, "说明": "未匹配到施工窗口",
            }
        under_withdraw = bool(window.get("待处理"))
        can_restore = bool(window.get("窗口可恢复")) and under_withdraw
        if not under_withdraw:
            note = "窗口不在撤回待处理清单，按当前排期执行"
        elif can_restore:
            note = "未执行窗口，可凭回执直接恢复"
        else:
            note = "窗口已开工，不能直接恢复，须纳入后续处理"
        return {
            "计划工序": process,
            "施工时段": window.get("施工时段", slot or ""),
            "窗口id": window.get("id"),
            "存在": True,
            "撤回中": under_withdraw,
            "能否直接恢复": can_restore,
            "窗口处置": window.get("窗口处置", ""),
            "恢复状态": window.get("恢复状态", ""),
            "回执编号": window.get("撤回回执编号", ""),
            "下一班时段": next_slot_for(process, window),
            "说明": note,
        }

    def register_follow_up(
        self, receipt_no: str, conclusion: str, operator: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        """对已开工窗口登记后续处理结论，办结该回执。"""
        receipt = self._find_receipt(receipt_no)
        if receipt is None:
            return None, f"回执「{receipt_no}」不存在"
        window = store.find(self.MODULE, int(receipt.get("窗口id", 0)))
        if window is None:
            return None, "回执对应的施工窗口已不存在"
        if not window.get("待处理"):
            return None, f"该窗口已办理，当前恢复状态：{window.get('恢复状态', '')}"
        if window.get("窗口可恢复"):
            return None, "该窗口未开工，应使用凭回执恢复，而非后续处理"

        window["恢复状态"] = "后续处理已登记"
        window["窗口处置"] = "已开工待处理"
        window["待处理"] = False
        window["pending"] = False
        window["后续处理结论"] = conclusion
        window["处理人"] = operator or "排期主管"
        window["处理时间"] = now_ts()
        append_schedule_ledger(window, {
            "时间": now_ts(),
            "来源": f"回执{receipt_no}",
            "动作": "登记后续处理",
            "操作人": window["处理人"],
            "处理结论": conclusion,
            "回执编号": receipt_no,
        })
        receipt["恢复状态"] = "后续处理已登记"
        for req in store.rows("crew_start_request"):
            if req.get("裁定回执") == receipt_no and req.get("受理结果") == "转后续处理":
                req["请求状态"] = "后续处理已通知"
                req["下一班时段"] = next_slot_for(window.get("计划工序", ""), window)
        return dict(window), f"已登记窗口「{window_label(window)}」的后续处理结论"

    def submit_crew_start(
        self, crew_no: str, process: str, remark: str | None = None,
        slot: str | None = None,
    ) -> dict[str, Any]:
        """班组在途开工请求：与撤回冲突时答复本次是否受理、下一班去向。"""
        windows = windows_of_process(process)
        target = match_window(process, slot) if slot else (windows[0] if windows else None)
        request_rows = store.rows("crew_start_request")
        req = {
            "id": max((int(r.get("id", 0)) for r in request_rows), default=0) + 1,
            "班组编号": crew_no,
            "计划工序": process,
            "施工时段": target.get("施工时段", "") if target else (slot or ""),
            "请求时间": now_ts(),
            "请求状态": "在途",
            "备注": remark or "",
        }

        if target is None:
            req.update({
                "受理结果": "不予受理", "请求状态": "已裁定",
                "裁定说明": "该工序暂无施工窗口", "下一班时段": "等待重新排期",
            })
            request_rows.append(req)
            return self._crew_reply(req, None)

        # 与监理撤回冲突
        if target.get("待处理"):
            req["施工时段"] = target.get("施工时段", "")
            req["裁定回执"] = target.get("撤回回执编号", "")
            if target.get("窗口可恢复"):
                req.update({
                    "受理结果": "不予受理",
                    "请求状态": "已裁定",
                    "裁定说明": "窗口已被撤回挂起，本次开工未受理，凭回执恢复后按原时段继续",
                    "下一班时段": window_label(target),
                })
            else:
                req.update({
                    "受理结果": "转后续处理",
                    "请求状态": "已裁定",
                    "裁定说明": "窗口已开工，纳入后续处理，按指示转下一时段",
                    "下一班时段": next_slot_for(process, target),
                })
            request_rows.append(req)
            return self._crew_reply(req, target)

        # 正常窗口：受理开工
        req.update({
            "受理结果": "已受理",
            "请求状态": "已受理",
            "裁定说明": "窗口排期有效，本次开工已受理",
            "下一班时段": window_label(target),
        })
        request_rows.append(req)
        return self._crew_reply(req, target)

    def _crew_reply(self, req: dict[str, Any], window: dict[str, Any] | None) -> dict[str, Any]:
        return {
            "请求id": req.get("id"),
            "班组编号": req.get("班组编号"),
            "计划工序": req.get("计划工序"),
            "本次开工是否受理": req.get("受理结果"),
            "下一班时段": req.get("下一班时段"),
            "回执编号": req.get("裁定回执", ""),
            "窗口可恢复": bool(window.get("窗口可恢复")) if window else False,
            "说明": req.get("裁定说明"),
        }

    def _find_receipt(self, receipt_no: str) -> dict[str, Any] | None:
        for receipt in store.rows("withdrawal_receipt"):
            if receipt.get("回执编号") == receipt_no:
                return receipt
        return None

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        # 返回关键路径
        all_rows = store.rows(self.MODULE)
        base["timeline"] = [
            {"工序": r.get("计划工序"), "开始": r.get("开始日期"), "结束": r.get("结束日期"),
             "里程碑": r.get("里程碑节点"), "状态": r.get("status")}
            for r in all_rows
        ]
        base["withdrawal_pending"] = self.withdrawal_pending()
        return base
