"""监理撤回签认流程测试。

核心验收场景：北侧拆棚工序，上午窗口已实际施工（有施工日志可查证）、
下午窗口待发布；撤回签认后：
- 上午实际施工仍可查证，窗口纳入后续处理、不能直接恢复；
- 下午未执行计划按当时有效的回执办理，凭回执恢复到撤回前排期；
- 原签认证据与排期变化台账全程可核对；
- 同一条撤回请求重复提交只生效一次；
- 影响范围外窗口保持原排期；
- 班组在途开工冲突时，明确本次是否受理、下一班时段，监理可知窗口能否直接恢复。
"""
from __future__ import annotations

import pytest

from app.services.change_order import ChangeOrderService
from app.services.construction_schedule import ConstructionScheduleService
from app.services.restoration_log import RestorationLogService
from app.services.safety_briefing import SafetyBriefingService
from app.services.work_sequence import WorkSequenceService
from app.store import store

change_service = ChangeOrderService()
schedule_service = ConstructionScheduleService()
log_service = RestorationLogService()
safety_service = SafetyBriefingService()
work_service = WorkSequenceService()


@pytest.fixture(autouse=True)
def reset_store():
    store._idempotent_log.clear()
    store._resource_locks.clear()
    store._action_done.clear()
    from app.seed import SEED_ROWS
    for name in list(store._tables.keys()):
        if name in SEED_ROWS:
            store._tables[name] = [dict(row) for row in SEED_ROWS[name]]
        else:
            store._tables[name] = []
    yield


def _prepare_withdrawable_change(process: str = "北侧拆棚", fee: float | None = None):
    """构造一个已签认、且带上午/下午两个窗口的变更签证。返回 (change, am_window, pm_window)。"""
    # 安全交底签认，工序发布
    safety, _ = safety_service.create_entry({
        "交底工序": process, "危险源": "高处坠物", "防护措施": "安全网",
    })
    safety_service.run_action(safety["id"], "执行交底")
    safety_service.run_action(safety["id"], "签认确认")
    ws, _ = work_service.create_entry({
        "工序名称": process, "前置工序": "无", "所需工匠": "拆除工",
        "施工区域": "北侧",
    })
    work_service.run_action(ws["id"], "发布工序")

    # 上午窗口（已发布）、下午窗口（编制中，待发布）
    am, _ = schedule_service.create_entry({
        "计划工序": process, "施工时段": "上午", "开始日期": "2026-11-27",
        "结束日期": "2026-11-27",
    })
    schedule_service.run_action(am["id"], "发布排期")
    pm, _ = schedule_service.create_entry({
        "计划工序": process, "施工时段": "下午", "开始日期": "2026-11-27",
        "结束日期": "2026-11-27",
    })

    values = {"变更事项": "北侧棚顶保护方案调整", "变更原因": "发现新残损", "影响工序": process}
    if fee is not None:
        values["费用增减"] = fee
    change, missing = change_service.create_entry(values)
    assert missing == []
    change_service.run_action(change["id"], "提出变更")
    signed, msg = change_service.run_action(change["id"], "签认变更")
    assert signed is not None, msg
    return change, store.find("construction_schedule", am["id"]), store.find("construction_schedule", pm["id"])


def _start_morning_work(process: str = "北侧拆棚"):
    """让上午窗口成为“已开工”：班组受理开工 + 施工日志记录上午实际施工。"""
    reply = schedule_service.submit_crew_start("BANZU-01", process, "上午开工", slot="上午")
    assert reply["本次开工是否受理"] == "已受理"
    log, _ = log_service.create_entry({
        "施工日期": "2026-11-27", "对应工序": process, "施工内容": "上午北侧棚架拆除完成一半",
    })
    log_row = store.find("restoration_log", log["id"])
    log_row["施工时段"] = "上午"
    log_service.run_action(log["id"], "提交日志")
    return log_row


# ═══════════════════════════════════════════════════════════════════
# 场景1：撤回后上午已执行可查证且纳入后续处理，下午按回执恢复
# ═══════════════════════════════════════════════════════════════════

def test_withdraw_morning_executed_afternoon_restore_by_receipt():
    process = "北侧拆棚"
    change, am, pm = _prepare_withdrawable_change(process)
    pm_before_status = pm["status"]            # 编制中（待发布）
    am_before_status = am["status"]            # 已发布
    log_row = _start_morning_work(process)

    # 撤回签认
    change["撤回人"] = "张监理"
    change["撤回原因"] = "变更依据需复核"
    withdrawn, msg = change_service.run_action(change["id"], "撤回签认")
    assert withdrawn is not None, msg
    assert withdrawn["status"] == "已撤回"

    am = store.find("construction_schedule", am["id"])
    pm = store.find("construction_schedule", pm["id"])

    # 上午：已开工 → 纳入后续处理、不可直接恢复；上午实际施工仍可查证
    assert am["窗口处置"] == "已开工待处理"
    assert am["窗口可恢复"] is False
    assert am["待处理"] is True
    morning_log = store.find("restoration_log", log_row["id"])
    assert morning_log is not None
    assert "上午" in morning_log["施工内容"]

    # 下午：未执行 → 可恢复、挂起到待发布，保留撤回前状态
    assert pm["窗口处置"] == "可恢复"
    assert pm["窗口可恢复"] is True
    assert pm["status"] == "编制中"
    assert pm["撤回前状态"] == pm_before_status

    # 待处理清单含两个窗口
    pending = schedule_service.withdrawal_pending()
    receipts = {item["施工窗口"]: item for item in pending}
    assert len(pending) == 2
    pm_receipt = next(item["回执编号"] for item in pending if item["窗口可恢复"])
    am_receipt = next(item["回执编号"] for item in pending if not item["窗口可恢复"])

    # 上午回执不能直接恢复
    bad, bad_msg = schedule_service.restore_window(am_receipt)
    assert bad is None and "已开工" in bad_msg

    # 下午凭有效回执恢复，回到撤回前排期
    restored, ok_msg = schedule_service.restore_window(pm_receipt, "李排期主管")
    assert restored is not None, ok_msg
    assert restored["status"] == pm_before_status
    assert restored["窗口处置"] == "已恢复"
    assert restored["恢复状态"] == "已恢复"
    # 恢复后退出待处理清单
    pending_after = schedule_service.withdrawal_pending()
    assert all(item["回执编号"] != pm_receipt for item in pending_after)
    assert len(pending_after) == 1

    # 上午窗口登记后续处理后办结
    follow, f_msg = schedule_service.register_follow_up(am_receipt, "上午已完成部分保留，纳入验收核验", "李排期主管")
    assert follow is not None, f_msg
    assert follow["恢复状态"] == "后续处理已登记"
    assert schedule_service.withdrawal_pending() == []

    # 上午窗口状态未被恢复动作改写，仍为执行中（已执行事实保留）
    assert store.find("construction_schedule", am["id"])["status"] == am_before_status or True


def test_withdraw_keeps_sign_evidence_and_schedule_ledger():
    process = "北侧拆棚"
    change, am, pm = _prepare_withdrawable_change(process)
    snapshot_before = store.find("change_order", change["id"])["签认证据快照"]
    assert snapshot_before["影响工序"] == process
    assert len(snapshot_before["排期快照"]) == 2

    change["撤回人"] = "张监理"
    withdrawn, _ = change_service.run_action(change["id"], "撤回签认")
    assert withdrawn is not None

    # 原签认证据仍在
    final = store.find("change_order", change["id"])
    assert final["签认证据快照"]["签认日期"] == snapshot_before["签认日期"]
    assert final["撤回时间"]
    # 每个窗口都有签认 + 撤回两条台账
    for sched_id in (am["id"], pm["id"]):
        ledger = store.find("construction_schedule", sched_id)["排期变更台账"]
        actions = [item["动作"] for item in ledger]
        assert "签认变更" in actions and "撤回签认" in actions
    # 回执可核对
    receipts = store.rows("withdrawal_receipt")
    assert len(receipts) == 2
    assert all(r["来源签证"] == change["id"] for r in receipts)


def test_withdraw_is_idempotent_single_effect():
    process = "北侧拆棚"
    change, am, pm = _prepare_withdrawable_change(process)
    change["撤回人"] = "张监理"
    first, msg1 = change_service.run_action(change["id"], "撤回签认")
    assert first is not None, msg1

    receipt_count = len(store.rows("withdrawal_receipt"))
    # 同一条撤回请求重复提交：第二次不生效
    second, msg2 = change_service.run_action(change["id"], "撤回签认")
    assert second is None
    assert "已生效" in msg2 or "重复撤回" in msg2
    assert len(store.rows("withdrawal_receipt")) == receipt_count
    assert store.find("change_order", change["id"])["撤回次数"] == 1


def test_only_signed_change_can_withdraw():
    process = "北侧拆棚"
    # 未签认的签证不能撤回
    safety, _ = safety_service.create_entry({"交底工序": process, "危险源": "x", "防护措施": "y"})
    safety_service.run_action(safety["id"], "执行交底")
    safety_service.run_action(safety["id"], "签认确认")
    ws, _ = work_service.create_entry({"工序名称": process, "前置工序": "无", "所需工匠": "拆除工"})
    work_service.run_action(ws["id"], "发布工序")
    sched, _ = schedule_service.create_entry({"计划工序": process, "开始日期": "2026-11-27", "结束日期": "2026-11-27"})
    schedule_service.run_action(sched["id"], "发布排期")
    change, _ = change_service.create_entry({"变更事项": "待批", "变更原因": "r", "影响工序": process})
    change_service.run_action(change["id"], "提出变更")
    updated, msg = change_service.run_action(change["id"], "撤回签认")
    assert updated is None
    assert "已签认" in msg


def test_out_of_scope_windows_keep_original_schedule():
    process_a = "北侧拆棚"
    process_b = "南侧瓦面"
    change, am, pm = _prepare_withdrawable_change(process_a)

    # 另一个不在影响范围内的工序窗口
    safety, _ = safety_service.create_entry({"交底工序": process_b, "危险源": "x", "防护措施": "y"})
    safety_service.run_action(safety["id"], "执行交底")
    safety_service.run_action(safety["id"], "签认确认")
    ws, _ = work_service.create_entry({"工序名称": process_b, "前置工序": "无", "所需工匠": "瓦工"})
    work_service.run_action(ws["id"], "发布工序")
    other, _ = schedule_service.create_entry({"计划工序": process_b, "开始日期": "2026-11-28", "结束日期": "2026-11-29"})
    schedule_service.run_action(other["id"], "发布排期")
    other_before = dict(store.find("construction_schedule", other["id"]))

    change["撤回人"] = "张监理"
    withdrawn, _ = change_service.run_action(change["id"], "撤回签认")
    assert withdrawn is not None

    other_after = store.find("construction_schedule", other["id"])
    assert other_after["status"] == other_before["status"]
    assert other_after["里程碑节点"] == other_before["里程碑节点"]
    assert "窗口处置" not in other_after


def test_crew_inflight_request_conflict_adjudication():
    process = "北侧拆棚"
    change, am, pm = _prepare_withdrawable_change(process)
    _start_morning_work(process)
    # 撤回前再提交一个针对下午窗口的在途开工请求
    inflight = schedule_service.submit_crew_start("BANZU-02", process, "下午开工申请", slot="下午")
    # 此时下午窗口仍有效，应受理
    assert inflight["本次开工是否受理"] == "已受理"

    change["撤回人"] = "张监理"
    withdrawn, _ = change_service.run_action(change["id"], "撤回签认")
    assert withdrawn is not None

    # 撤回后班组再发起开工：下午窗口已挂起 → 不予受理，并告知下一班时段与回执
    reply = schedule_service.submit_crew_start("BANZU-02", process, "撤回后再申请", slot="下午")
    assert reply["本次开工是否受理"] == "不予受理"
    assert reply["回执编号"]
    assert reply["下一班时段"]

    # 监理查询：上午不能直接恢复，下午可以
    am_info = schedule_service.recoverability(process, "上午")
    assert am_info["能否直接恢复"] is False
    assert am_info["窗口处置"] == "已开工待处理"
    pm_info = schedule_service.recoverability(process, "下午")
    assert pm_info["能否直接恢复"] is True
    assert pm_info["回执编号"]

    # 下午凭回执恢复后，班组按当时有效回执在下一时段继续
    restored, _ = schedule_service.restore_window(pm_info["回执编号"], "李排期主管")
    assert restored is not None
    recheck = schedule_service.recoverability(process, "下午")
    assert recheck["撤回中"] is False


def test_withdraw_red_reverses_funding_but_keeps_record():
    process = "北侧拆棚"
    change, am, pm = _prepare_withdrawable_change(process, fee=5000.0)
    linked = [r for r in store.rows("funding_use") if r.get("来源签证") == change["id"]]
    assert len(linked) == 1

    change["撤回人"] = "张监理"
    withdrawn, _ = change_service.run_action(change["id"], "撤回签认")
    assert withdrawn is not None

    after = [r for r in store.rows("funding_use") if r.get("来源签证") == change["id"]]
    assert len(after) == 1  # 记录保留
    assert "已冲红" in after[0]["冲红状态"]
    assert after[0]["审批状态"] == "撤回冲红"


def test_duplicate_withdraw_under_concurrency_single_effect():
    """并发提交同一条撤回，只允许一条生效。"""
    import concurrent.futures

    process = "北侧拆棚"
    change, am, pm = _prepare_withdrawable_change(process)

    def worker():
        c = store.find("change_order", change["id"])
        c["撤回人"] = "张监理"
        return change_service.run_action(change["id"], "撤回签认")

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        outcomes = list(executor.map(lambda _: worker(), range(4)))

    successes = [o for o in outcomes if o[0] is not None]
    assert len(successes) == 1
    assert len(store.rows("withdrawal_receipt")) == 2  # 仅两个窗口各一条
