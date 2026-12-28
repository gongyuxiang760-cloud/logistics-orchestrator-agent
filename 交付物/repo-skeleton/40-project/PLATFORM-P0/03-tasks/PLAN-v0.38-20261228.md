# PLAN v0.38 · 对外交付级改造（三业务模块去 AI 化 · 去提示化 · 真实可用）

日期：2026-12-28
依据：`01-requirement/working-baseline.md` v0.38（US-P0-38 · POC-155–158）→ `02-design/poc-architecture.md` §29（DD-POC-156–159）→ `03-tasks/tasks-poc.md` P177–P180
用户原话：「让你出 POC，什么叫示意啊？POC 是让你模拟真实场景，让你做出一个真实的东西来……去 AI 化，去提示化。这不是演练，这是让你对外交付用的……把这个写到你的规则里边。」

## 改哪些

1. 新增规则 `.cursor/rules/product-grade-delivery-no-placeholder.mdc`。
2. `web/scenes.html`：标题 / 顶栏 / 页头 / Tab / 面板 / 手机壳抬头改业务名称，删除全部 `.bound` 边界提示条，去掉「（演练）」「（示意）」「（模拟消息流）」「需要「…」权限」标题字样。
3. `web/scenes.js`：清除全部禁止词，改业务化空状态与报错；SVG 地图 aria-label、图片 alt、附近运力、对账来源、凭证、巡检元信息、聊天文案去「示意 / 演练 / 模拟 / 预置样本」。
4. `web/scenes.css`：头部注释去「会议场景示意」。
5. `web/index.html`：入口按钮改为「车货调度 · 对账确认 · 车辆巡检」。
6. `web/poc-shell.js`：侧栏导航「调度与巡检」。
7. `server/modules/scenes.py`：附近运力真实感名称（个体司机 / 车队公司）；对账行司机按车牌稳定生成真实「X师傅」；兜底期次真实业务口径；草稿 / 确认卡 / 预警 / 执行器文案去「边界」「示意」「PRE规则样本」；预警 note 留业务内容。
8. `server/fixtures/patrol_wechat.json`：删演练 note。
9. `web/assets/patrol/*.svg`：重生成深色实拍风格部位图，水印改「巡检拍照」式，无「示意 / 演练」。
10. `server/seed.py`：`seed_scenes` 历史记录 note 去「示意」。
11. `tests/run_tests.py`：新增 `t_v038_delivery_grade`；更新 `t_v037_three_scenes` 中对旧文案的断言（如「演练运力清单」→「运力清单」）。`server/obs.py` 登记。
12. 文档：README v0.38、`USER-REQUIREMENTS.md` A72 + 校对记录、监督包 v0.38、SDD 升版（需求 / 设计 / 任务 / 本 Plan）、放行票 v0.38。

## 不改哪些

- 不改三场景的数据表结构、权限矩阵、确认卡与审计机制、路由地址。
- 不改既有政策 / 货源计数、测算黄金数、回单 / 对账计数、维保既有数据。
- 不改观测平台与业务页隔离（业务页仍无 `obs.html` / `/api/obs`）。
- 不新增外部依赖 / 外网资源，不改 `platform-p0` 原型。
- 不推公网（仍等用户确认）。
