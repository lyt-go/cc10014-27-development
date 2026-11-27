"""变更签证领域服务：签认签证后更新施工排期里程碑；监理可撤回签认并联动处置施工窗口。

撤回流程要点：
- 仅“已签认”签证可撤回；同一条撤回请求永久只生效一次（长期幂等）。
- 撤回结果同步到施工排期待处理清单，区分“可恢复（未执行窗口）”与“已开工待处理”。
- 未执行窗口可由排期主管凭回执恢复；已开工部分纳入后续处理。
- 原签认证据（签认快照）与排期变化台账全程保留、可核对。
- 撤回触发的费用记录做冲红而非删除，保留审计痕迹。
- 班组在途开工请求在撤回时被裁定，排期据此答复受理结果与下一班时段。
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
)
from app.store import store

WITHDRAW_ACTION = "撤回签认"
WITHDRAW_STATUS = "已撤回"
RECEIPT_PREFIX = "HZ"


class ChangeOrderService(BaseModuleService):
    MODULE = "change_order"
    ENTITY = "变更签证单"
    OPERATION_TERM = "提出变更"
    LIST_FIELDS = ["变更事项", "变更原因", "影响工序", "费用增减", "提出人", "审批人", "签认日期", "备注说明"]
    REQUIRED_FIELDS = ["变更事项", "变更原因", "影响工序"]
    STATUS_ORDER = ["待提出", "已提出", "已签认", "已驳回", "已撤回"]
    ACTION_RULES = {"提出变更": "已提出", "签认变更": "已签认", "驳回变更": "已驳回", WITHDRAW_ACTION: WITHDRAW_STATUS}
    NEGATIVE_ACTIONS = ["驳回变更"]

    # ── 长期幂等：同一条撤回请求重复提交只生效一次 ──
    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action == WITHDRAW_ACTION and store.is_action_done(self.MODULE, entry_id, action):
            entry = store.find(self.MODULE, entry_id)
            status = entry.get("status", "") if entry else ""
            return None, f"该签证的撤回签认已生效，不能重复撤回，当前状态：{status}"
        return super().run_action(entry_id, action)

    def cross_module_verify(
        self, entry_id: int, action: str, entry: dict[str, Any]
    ) -> tuple[bool, str]:
        if action == "签认变更":
            process = entry.get("影响工序", "")
            # 1. 校验被影响的工序/排期确实存在
            schedules = store.query_by_field("construction_schedule", "计划工序", process)
            if not schedules:
                return False, f"受影响工序「{process}」在施工排期中不存在"
            # 2. 不能对已完成验收的工序签认变更
            accs = store.query_by_field("acceptance_record", "验收工序", process)
            if any(a.get("status") == "已签署" for a in accs):
                return False, f"工序「{process}」已有签署验收，不能签认变更"
            # 3. 费用增减不能为负且超过已核准总支出
            fee_change_val = entry.get("费用增减", 0)
            if fee_change_val is None:
                fee_change_val = 0
            fee_change = float(fee_change_val)
            if fee_change < 0:
                approved_total = sum(
                    float(r.get("实际金额", 0)) for r in store.rows("funding_use")
                    if r.get("status") == "已核准"
                )
                if abs(fee_change) > approved_total:
                    return False, "费用扣减超过已核准总支出"
        if action == WITHDRAW_ACTION:
            # 只有已签认的签证才能被监理撤回
            if entry.get("status") != "已签认":
                return False, f"仅已签认的签证可撤回，当前状态：{entry.get('status', '')}"
            process = entry.get("影响工序", "")
            if not store.query_by_field("construction_schedule", "计划工序", process):
                return False, f"受影响工序「{process}」在施工排期中不存在，无法撤回联动"
        return True, ""

    def cross_module_effect(
        self, entry_id: int, action: str, entry: dict[str, Any]
    ) -> list[dict]:
        if action == "签认变更":
            return self._effect_sign(entry_id, entry)
        if action == WITHDRAW_ACTION:
            return self._effect_withdraw(entry_id, entry)
        return []

    # ── 签认：留存原排期快照并更新里程碑 ──
    def _effect_sign(self, entry_id: int, entry: dict[str, Any]) -> list[dict]:
        effects: list[dict] = []
        process = entry.get("影响工序", "")
        sign_ts = now_ts()
        milestone = f"变更签证#{entry_id}：{entry.get('变更事项', '')}"

        for sched in store.rows("construction_schedule"):
            if sched.get("计划工序", "") == process:
                before = {
                    "里程碑节点": sched.get("里程碑节点", ""),
                    "status": sched.get("status", ""),
                }
                sched["里程碑节点"] = milestone
                sched["abnormal"] = True
                append_schedule_ledger(sched, {
                    "时间": sign_ts,
                    "来源": f"变更签证#{entry_id}",
                    "动作": "签认变更",
                    "变更前": before,
                    "变更后": {"里程碑节点": milestone, "status": sched.get("status", "")},
                })
                effects.append(dict(sched))

        # 费用变化：创建修缮支出预警记录
        fee_change_val = entry.get("费用增减", 0)
        if fee_change_val is None:
            fee_change_val = 0
        fee_change = float(fee_change_val)
        if fee_change != 0:
            funding_rows = store.rows("funding_use")
            new_funding = {
                "id": max((int(r.get("id", 0)) for r in funding_rows), default=0) + 1,
                "支出项目": f"变更签证#{entry_id}费用调整",
                "支出类别": "变更追加",
                "预算金额": fee_change,
                "实际金额": fee_change,
                "支出日期": entry.get("签认日期", ""),
                "经办人": entry.get("审批人", ""),
                "审批状态": "变更费用",
                "备注说明": f"由变更签证#{entry_id}自动触发",
                "status": "待提交",
                "pending": True,
                "abnormal": False,
                "来源签证": entry_id,
                "冲红状态": "",
            }
            funding_rows.append(new_funding)
            effects.append(new_funding)

        # 关联工序异常标记
        for ws_row in store.rows("work_sequence"):
            if ws_row.get("工序名称", "") == process:
                ws_row["abnormal"] = True
                effects.append(dict(ws_row))

        # 留存原签认证据：签认时的签证与排期快照，撤回后仍可核对
        entry["签认证据快照"] = {
            "签认时间": sign_ts,
            "审批人": entry.get("审批人", ""),
            "签认日期": entry.get("签认日期", ""),
            "变更事项": entry.get("变更事项", ""),
            "影响工序": process,
            "费用增减": fee_change,
            "排期快照": [
                {
                    "窗口": window_label(s),
                    "里程碑节点": s.get("里程碑节点", ""),
                    "status": s.get("status", ""),
                }
                for s in store.rows("construction_schedule")
                if s.get("计划工序", "") == process
            ],
        }
        return effects

    # ── 撤回：处置施工窗口、裁定在途开工、冲红费用、生成回执 ──
    def _effect_withdraw(self, entry_id: int, entry: dict[str, Any]) -> list[dict]:
        effects: list[dict] = []
        process = entry.get("影响工序", "")
        withdraw_ts = now_ts()
        withdrawer = entry.get("撤回人", "") or entry.get("审批人", "") or "监理"
        reason = entry.get("撤回原因", "") or "监理撤回签认"

        receipts: list[dict[str, Any]] = []
        pending_items: list[dict[str, Any]] = []

        for sched in store.rows("construction_schedule"):
            if sched.get("计划工序", "") != process:
                continue  # 影响范围外的施工窗口保持原排期

            started = self._window_has_started(sched)
            before_status = sched.get("status", "")
            before_milestone = sched.get("里程碑节点", "")
            receipt_no = f"{RECEIPT_PREFIX}-{entry_id}-{sched.get('id')}"

            if started:
                # 已开工部分：纳入后续处理，不能直接恢复
                disposition = "已开工待处理"
                sched["窗口处置"] = disposition
                sched["窗口可恢复"] = False
                sched["恢复状态"] = "待后续处理"
                sched["待处理"] = True
                sched["pending"] = True
                sched["abnormal"] = True
            else:
                # 未执行窗口：挂起，进入待处理清单，等待排期主管凭回执恢复
                disposition = "可恢复"
                sched["窗口处置"] = disposition
                sched["窗口可恢复"] = True
                sched["恢复状态"] = "待恢复"
                sched["待处理"] = True
                sched["pending"] = True
                sched["撤回前状态"] = before_status
                sched["撤回前里程碑"] = before_milestone
                sched["status"] = "编制中"  # 撤回后未执行窗口回到待发布，等待凭回执恢复

            sched["撤回回执编号"] = receipt_no
            sched["来源撤回签证"] = entry_id
            sched["里程碑节点"] = f"撤回#{entry_id}：{reason}（{disposition}）"
            sched["abnormal"] = True

            append_schedule_ledger(sched, {
                "时间": withdraw_ts,
                "来源": f"变更签证#{entry_id}",
                "动作": WITHDRAW_ACTION,
                "撤回人": withdrawer,
                "撤回原因": reason,
                "变更前": {"里程碑节点": before_milestone, "status": before_status},
                "变更后": {
                    "里程碑节点": sched.get("里程碑节点", ""),
                    "status": sched.get("status", ""),
                    "窗口处置": disposition,
                },
                "回执编号": receipt_no,
            })

            receipt_row = {
                "id": max((int(r.get("id", 0)) for r in store.rows("withdrawal_receipt")), default=0) + 1,
                "回执编号": receipt_no,
                "来源签证": entry_id,
                "影响工序": process,
                "施工窗口": window_label(sched),
                "窗口id": sched.get("id"),
                "撤回时间": withdraw_ts,
                "撤回人": withdrawer,
                "撤回原因": reason,
                "窗口处置": disposition,
                "窗口可恢复": not started,
                "恢复状态": sched["恢复状态"],
                "已开工": started,
            }
            store.rows("withdrawal_receipt").append(receipt_row)
            receipts.append(receipt_row)
            pending_items.append({
                "回执编号": receipt_no,
                "窗口id": sched.get("id"),
                "施工窗口": window_label(sched),
                "窗口处置": disposition,
                "窗口可恢复": not started,
                "恢复状态": sched["恢复状态"],
            })
            effects.append(dict(sched))

        # 裁定班组在途开工请求
        adjudications = self._adjudicate_crew_requests(entry_id, process, withdraw_ts)

        # 费用冲红（保留记录、不删除）
        self._red_reverse_funding(entry_id, withdraw_ts)

        # 关联工序：存在已开工窗口则保持异常，进入后续处理
        for ws_row in store.rows("work_sequence"):
            if ws_row.get("工序名称", "") == process:
                ws_row["abnormal"] = True
                effects.append(dict(ws_row))

        # 撤回证据：原签认快照保留，另附撤回台账与回执清单
        entry["撤回时间"] = withdraw_ts
        entry["撤回人"] = withdrawer
        entry["撤回原因"] = reason
        entry["撤回回执"] = [dict(r) for r in receipts]
        entry["撤回待处理清单"] = pending_items
        entry["在途开工裁定"] = adjudications
        entry["撤回次数"] = int(entry.get("撤回次数", 0)) + 1

        # 长期幂等落账
        store.mark_action_done(self.MODULE, entry_id, WITHDRAW_ACTION)
        return effects

    def _window_has_started(self, sched: dict[str, Any]) -> bool:
        """窗口是否已开工：以排期执行中或已有匹配本时段的施工日志为准。

        班组开工请求只是“在途申请”，即便此前已受理也不等于实际开工，
        不能据此把未执行窗口判成已开工。日志仅在显式记录施工时段时才按时段区分，
        未记录时段的日志不会让其他时段窗口被误判为已开工。
        """
        if sched.get("status") == "执行中":
            return True
        process = sched.get("计划工序", "")
        slot = sched.get("施工时段")
        for log in store.rows("restoration_log"):
            if log.get("对应工序", "") != process:
                continue
            log_slot = str(log.get("施工时段", "")).strip()
            if slot and log_slot:
                if log_slot == str(slot):
                    return True
                continue
            if not slot and log_slot:
                continue
            # 窗口未区分时段，或日志未记录时段：同工序日志视为该窗口已开工
            if not log_slot:
                return True
        return False

    def _adjudicate_crew_requests(
        self, entry_id: int, process: str, ts: str
    ) -> list[dict[str, Any]]:
        """撤回生效时，对该工序仍在途的开工请求给出受理裁定。"""
        results: list[dict[str, Any]] = []
        requests = [
            r for r in store.rows("crew_start_request")
            if r.get("计划工序", "") == process and r.get("请求状态") == "在途"
        ]
        for req in requests:
            window = match_window(process, req.get("施工时段"))
            if window is None:
                req["受理结果"] = "不予受理"
                req["请求状态"] = "已裁定"
                req["裁定说明"] = "撤回生效且未匹配到施工窗口"
                req["下一班时段"] = "等待重新排期"
            elif window.get("窗口可恢复"):
                # 未执行窗口：本次开工不受理，凭回执恢复后按原时段继续
                req["受理结果"] = "不予受理"
                req["请求状态"] = "已裁定"
                req["裁定回执"] = window.get("撤回回执编号", "")
                req["下一班时段"] = window_label(window)
                req["裁定说明"] = "窗口已被撤回挂起，凭回执恢复后按原时段开工"
            else:
                # 已开工窗口：纳入后续处理，给出下一班去向
                req["受理结果"] = "转后续处理"
                req["请求状态"] = "已裁定"
                req["裁定回执"] = window.get("撤回回执编号", "")
                req["下一班时段"] = next_slot_for(process, window)
                req["裁定说明"] = "窗口已开工，纳入后续处理，按指示转下一时段"
            req["裁定时间"] = ts
            req["来源撤回签证"] = entry_id
            results.append(dict(req))
        return results

    def _red_reverse_funding(self, entry_id: int, ts: str) -> None:
        """对签认时自动产生的费用记录做冲红，保留审计痕迹。"""
        for row in store.rows("funding_use"):
            if row.get("来源签证") == entry_id and not row.get("冲红状态"):
                row["冲红状态"] = f"已冲红（撤回#{entry_id} {ts}）"
                row["审批状态"] = "撤回冲红"
                row["abnormal"] = True
                row["pending"] = False
                row["备注说明"] = f"{row.get('备注说明', '')}；撤回签认后冲红，不实际列支".strip("；")
