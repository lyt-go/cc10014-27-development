# 古建筑修缮管理平台

文保工程师、工匠和监理共同管理古建筑修缮工序，审核修缮方案，签收变更后按确认版施工。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 建筑勘查 | `building_survey` | 勘查记录 | 建筑名称、勘查部位、病害类型 |
| 修缮方案 | `restoration_plan` | 修缮方案 | 方案编号、对应勘查、修缮工艺 |
| 材料核验 | `material_verify` | 材料核验单 | 材料名称、规格型号、供应商 |
| 工匠分配 | `craftsman_assign` | 工匠分配单 | 工匠姓名、技艺类别、资质等级 |
| 工序编排 | `work_sequence` | 工序卡 | 工序名称、前置工序、所需工匠 |
| 质量检查 | `quality_inspect` | 检查记录 | 检查工序、检查项目、技术标准 |
| 历史图纸 | `historical_drawing` | 历史图纸 | 图纸编号、绘制年代、绘制内容 |
| 构件登记 | `component_registry` | 构件档案 | 构件名称、所属建筑、材质类型 |
| 环境监测 | `env_monitor` | 监测数据 | 监测位置、温度读数、湿度读数 |
| 修缮日志 | `restoration_log` | 施工日志 | 施工日期、对应工序、施工内容 |
| 验收记录 | `acceptance_record` | 验收报告 | 验收工序、验收标准、验收结论 |
| 修缮支出 | `funding_use` | 支出记录 | 支出项目、支出类别、预算金额 |
| 档案归档 | `archive_mgmt` | 修缮档案 | 档案名称、档案类别、形成日期 |
| 专家评审 | `expert_review` | 评审意见 | 评审方案、专家姓名、专业领域 |
| 安全交底 | `safety_briefing` | 交底记录 | 交底工序、危险源、防护措施 |
| 施工排期 | `construction_schedule` | 排期计划 | 计划工序、开始日期、结束日期 |
| 变更签证 | `change_order` | 变更签证单 | 变更事项、变更原因、影响工序 |
| 竣工总结 | `completion_summary` | 竣工报告 | 修缮项目、开工日期、竣工日期 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`；纯前端保留
  `frontend/src/domain/<模块>.ts`，用于承载真实业务差异并维持36题位容量。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 监理撤回签认流程

变更签证签认后会更新施工排期里程碑；监理可撤回已签认签证，撤回结果联动施工窗口。

- 入口：前端「监理撤回签认」工作台（`/withdrawal-flow`），后端专用前缀 `/api/withdrawals`。
- 撤回仅对「已签认」签证生效，同一条撤回请求永久只生效一次（`store._action_done` 长期幂等）。
- 撤回后施工窗口进入排期待处理清单：
  - 未执行窗口标记「可恢复」，排期主管凭回执 `restore` 恢复到撤回前排期；
  - 已开工窗口标记「已开工待处理」，不能直接恢复，须 `follow-up` 登记后续处理；
  - 影响范围外的窗口保持原排期不动。
- 原签认证据（`签认证据快照`）与每个窗口的 `排期变更台账` 全程保留可核对；
  签认产生的费用记录在撤回时冲红而不是删除。
- 班组在途开工请求与撤回冲突时，接口答复「本次开工是否受理」和「下一班时段」，
  监理可通过 `recoverability` 查询窗口还能否直接恢复。

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| POST | `/api/withdrawals/change-orders/{id}/withdraw` | 监理撤回签认 |
| GET | `/api/withdrawals/schedule/pending` | 排期待处理清单 |
| POST | `/api/withdrawals/schedule/restore` | 凭回执恢复未执行窗口 |
| POST | `/api/withdrawals/schedule/follow-up` | 已开工窗口登记后续处理 |
| GET | `/api/withdrawals/schedule/recoverability` | 查询窗口能否直接恢复 |
| POST | `/api/withdrawals/crew/start-request` | 班组在途开工请求裁定 |

端到端验收脚本：`scripts/e2e_withdraw.py`（北侧拆棚「上午已执行、下午待发布」场景）。

领域：应用开发
子方向：web前端/全栈开发
