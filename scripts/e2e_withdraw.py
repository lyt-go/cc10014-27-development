"""端到端 HTTP 验收：监理撤回签认 + 北侧拆棚上午已执行/下午待发布。

用法：先启动后端（默认 http://127.0.0.1:8000），再运行
    python -I e2e_withdraw.py
可用环境变量 BASE_URL 覆盖服务地址，如 BASE_URL=http://127.0.0.1:8016/api。
"""
import json
import os
import urllib.parse
import urllib.request

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:8000/api")


def q(value: str) -> str:
    return urllib.parse.quote(str(value))


def call(method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


def create(module, values):
    _, body = call("POST", f"/{module}", {"values": values})
    assert body["ok"], body
    return body["entry"]


def action(module, entry_id, act):
    return call("POST", f"/{module}/{entry_id}/actions", {"action": act})


PROCESS = "北侧拆棚HTTP"

# 1. 前置：安全交底签认、工序发布
safety = create("safety_briefing", {"交底工序": PROCESS, "危险源": "坠物", "防护措施": "安全网"})
action("safety_briefing", safety["id"], "执行交底")
action("safety_briefing", safety["id"], "签认确认")
ws = create("work_sequence", {"工序名称": PROCESS, "前置工序": "无", "所需工匠": "拆除工", "施工区域": "北侧"})
action("work_sequence", ws["id"], "发布工序")

# 2. 上午窗口发布、下午窗口待发布
am = create("construction_schedule", {"计划工序": PROCESS, "施工时段": "上午", "开始日期": "2026-11-27", "结束日期": "2026-11-27"})
action("construction_schedule", am["id"], "发布排期")
pm = create("construction_schedule", {"计划工序": PROCESS, "施工时段": "下午", "开始日期": "2026-11-27", "结束日期": "2026-11-27"})
pm_before = call("GET", f"/construction_schedule/{pm['id']}")[1]["status"]

# 3. 上午班组开工受理 + 施工日志（已执行证据，明确上午时段）
r = call("POST", "/withdrawals/crew/start-request", {"班组编号": "B-01", "计划工序": PROCESS, "施工时段": "上午"})[1]
assert r["本次开工是否受理"] == "已受理", r
log = create("restoration_log", {"施工日期": "2026-11-27", "施工时段": "上午", "对应工序": PROCESS, "施工内容": "上午北侧棚架拆除"})
log_id = log["id"]

# 4. 变更签证提出并签认
change = create("change_order", {"变更事项": "棚顶保护调整", "变更原因": "新残损", "影响工序": PROCESS, "费用增减": 3000})
action("change_order", change["id"], "提出变更")
ok, body = action("change_order", change["id"], "签认变更")
assert body["ok"], body

# 5. 监理撤回（专用接口）
ok, body = call("POST", f"/withdrawals/change-orders/{change['id']}/withdraw",
                {"撤回人": "张监理", "撤回原因": "依据复核"})
assert ok == 200 and body["ok"], body
receipts = body["entry"]["撤回回执"]
print("撤回回执数:", len(receipts))

# 6. 重复撤回只生效一次
ok2, body2 = call("POST", f"/withdrawals/change-orders/{change['id']}/withdraw",
                  {"撤回人": "张监理", "撤回原因": "依据复核"})
assert not body2["ok"], body2
print("重复撤回被拒:", body2["message"])

# 7. 待处理清单
pending = call("GET", "/withdrawals/schedule/pending")[1]
print("待处理清单:", json.dumps(pending, ensure_ascii=False))
assert pending["total"] == 2

am_now = call("GET", f"/construction_schedule/{am['id']}")[1]
pm_now = call("GET", f"/construction_schedule/{pm['id']}")[1]
assert am_now["窗口处置"] == "已开工待处理" and am_now["窗口可恢复"] is False
assert pm_now["窗口处置"] == "可恢复" and pm_now["窗口可恢复"] is True

# 8. 上午实际施工仍可查证
log_check = call("GET", f"/restoration_log/{log['id']}")[1]
assert "上午" in log_check["施工内容"]
print("上午施工证据仍可查:", log_check["施工内容"])

# 9. 监理查询可恢复性
am_rec = call("GET", f"/withdrawals/schedule/recoverability?process={q(PROCESS)}&slot={q('上午')}")[1]
pm_rec = call("GET", f"/withdrawals/schedule/recoverability?process={q(PROCESS)}&slot={q('下午')}")[1]
assert am_rec["能否直接恢复"] is False
assert pm_rec["能否直接恢复"] is True
print("上午可恢复:", am_rec["能否直接恢复"], "| 下午可恢复:", pm_rec["能否直接恢复"])

# 10. 上午回执不能直接恢复
am_receipt = next(x["回执编号"] for x in receipts if not x["窗口可恢复"])
pm_receipt = next(x["回执编号"] for x in receipts if x["窗口可恢复"])
bad = call("POST", "/withdrawals/schedule/restore", {"回执编号": am_receipt, "操作人": "李主管"})[1]
assert not bad["ok"], bad
print("上午直接恢复被拒:", bad["message"])

# 11. 下午凭回执恢复，回到撤回前状态
good = call("POST", "/withdrawals/schedule/restore", {"回执编号": pm_receipt, "操作人": "李主管"})[1]
assert good["ok"], good
pm_restored = call("GET", f"/construction_schedule/{pm['id']}")[1]
assert pm_restored["status"] == pm_before, (pm_restored["status"], pm_before)
print("下午凭回执恢复，状态:", pm_restored["status"], "处置:", pm_restored["窗口处置"])

# 12. 班组撤回后冲突请求：下午恢复后应受理；模拟一个仍在途窗口（上午）转后续处理
conflict = call("POST", "/withdrawals/crew/start-request", {"班组编号": "B-02", "计划工序": PROCESS, "施工时段": "上午"})[1]
print("班组上午请求裁定:", conflict["本次开工是否受理"], "| 下一班:", conflict["下一班时段"])
assert conflict["本次开工是否受理"] == "转后续处理"

# 13. 上午已开工部分登记后续处理
fu = call("POST", "/withdrawals/schedule/follow-up",
          {"回执编号": am_receipt, "处理结论": "上午已完成部分保留并纳入验收", "处理人": "李主管"})[1]
assert fu["ok"], fu
assert call("GET", "/withdrawals/schedule/pending")[1]["total"] == 0
print("后续处理已登记，待处理清单清空")

# 14. 费用冲红保留
funds = call("GET", "/funding_use")[1]
red = [x for x in funds["items"] if x.get("来源签证") == change["id"]]
assert len(red) == 1 and "已冲红" in red[0]["冲红状态"]
print("费用记录冲红保留:", red[0]["审批状态"])

# 15. 证据链：签认快照 + 台账
final_change = call("GET", f"/change_order/{change['id']}")[1]
assert final_change["签认证据快照"] and final_change["撤回时间"]
ledger = am_now.get("排期变更台账", [])
print("上午窗口台账动作:", [x["动作"] for x in ledger])
assert {"签认变更", "撤回签认"}.issubset({x["动作"] for x in ledger})

print("\n全部端到端断言通过 ✔")
