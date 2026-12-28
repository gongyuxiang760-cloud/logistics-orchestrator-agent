# Plan：交接用静态原型 HTML（基于 POC v0.41）

关联：working-baseline v0.42 · US-P0-42（POC-176–180）· 设计 §33（DD-POC-177–180）· 任务 P197–P202 · 用户 12-28 要求「基于最新的 poc 整理出一版原型 HTML 来，我要给新的产品经理，他也是用 AI coding 来接着设计」。  
改前已对照：`01-requirement/ui-user-requirements.md` A–L 组；总账 `USER-REQUIREMENTS.md` A/D/E/F/G 组（G1 交接、G2 本项）。

## 新建哪些

| 路径 | 内容 |
| --- | --- |
| `交付物/prototype-v0.41/` | 交接原型包（独立目录，不改 POC / 旧原型） |
| `交付物/prototype-v0.41/index.html` 等 10 个业务页 | 从 POC v0.41 `web/` 复制的入口 / 工作台 / 看板 / 管理中心 / 能问什么 / 车货匹配 / 对账报账 / 车辆运行与维保 / 司机小程序 / 运输系统；每页在 `poc-shell.js` 前挂 `mock/fixtures.js`、`mock/mock-api.js` |
| `交付物/prototype-v0.41/*.css` `*.js` `assets/` | POC v0.41 原样式、业务脚本、本地地图瓦片 / 巡检图 / 底图（**不含** `obs.html` / `obs.js` / `obs.css`） |
| `交付物/prototype-v0.41/mock/fixtures.js` | POC 实测采集的接口数据、示例会话、下钻、确认草稿（已脱敏） |
| `交付物/prototype-v0.41/mock/mock-api.js` | 前端 mock API：拦截 `/api/*`，读 fixtures、本地状态机模拟写操作 |
| `交付物/prototype-v0.41/mock/check_package.py` | 静态自检：脚本挂载顺序、资源存在、无观测入口 / 外网资源、无敏感路径 |
| `交付物/prototype-v0.41/README.md` | 给新 PM 的阅读说明（怎么看、页面地图、岗位、边界） |
| `交付物/prototype-v0.41/AI-HANDOFF.md` | 给 AI coding 的接续说明（结构、契约、修改菜谱、SDD 纪律、禁改项） |

## 同步改哪些文档

- `交付物/repo-skeleton/40-project/PLATFORM-P0/01-requirement/working-baseline.md`：版本升 v0.42，新增 US-P0-42。
- `02-design/poc-architecture.md`：新增 §33 DD-POC-177–180。
- `03-tasks/tasks-poc.md`：新增 v0.42 段 P197–P202。
- `01-requirement/ui-user-requirements.md`：追加 v0.42 校对结论。
- `USER-REQUIREMENTS.md`：新增 G2 与校对记录。
- `交接清单_2026-12-24.md`：产出物清单补「交接用静态原型 HTML v0.41」。

## 明确不改

- `交付物/platform-poc/` 全部文件与数据库（采集用 /tmp 临时副本 + 独立临时库；`POC_LLM=0 POC_OFFLINE=1`，不碰本机在用的 8790 服务与库）。
- `交付物/platform-p0/` 旧原型全部文件。
- 各模块 SRS 一手源与整合 SRS V2.5（本次只是原型交接整理，不升 SRS）。
- 所有业务口径与黄金数（测算 27.59 / 53.85 / 25.75 / 33.54、56.95 / 74.90 / 49.25 等；政策 1/0/0/1、货源 3/3/2 等）。
- 演示服务器 / 公网 / 凭据。

## 不做（原型边界）

- 不接真实后端、不调大模型、不联网采集、不发送微信、不真写运输系统；所有写操作只改浏览器 `localStorage`。
- 不复制观测平台（`obs.*`），业务页不出现观测入口或接口。
- 未收录问法不编造业务回答，只给可点击的示例问法引导。
- 不给业务页加任何「演示 / 示例 / 静态原型」可见标记；说明写在 README 与文档。

## 执行补充（2026-12-28 10:24）

- 交付后同步了 POC v0.43 的对账微信群真实群聊界面到原型：覆盖 `prototype-v0.41/recon.html`、`scenes.js`、`scenes.css`（并在 `recon.html` 重新挂回 `mock/fixtures.js`、`mock/mock-api.js`）；接口与权限未变，fixtures 仍为 v0.41 离线快照；已用真实浏览器验证群聊四态与输入发送确认。

## 执行后自证

- [ ] `python3 交付物/prototype-v0.41/mock/check_package.py` 通过
- [ ] 真实浏览器（临时静态服务器）逐页打开：10 页无控制台报错、无空白遮挡
- [ ] 工作台：侧栏有各岗位示例会话；打开示例会话看到真实回答与下钻；输入示例问法与未收录问法都有响应；确认卡可确认并出现结果轮
- [ ] 看板 / 能问什么 / 管理中心 / 运输系统 / 司机小程序：数据正常显示、可点交互有响应
- [ ] 车货匹配 / 对账报账 / 车辆运行与维保：三页正常，发单确认卡、司机端小程序、对账三态 + 微信确认、司机确认 / 异议、巡检自动监测 + 预警 / 人工确认可走通
- [ ] 双击 `index.html`（file://）也可用（fixtures 用 `<script>` 引入，不依赖 fetch 本地 JSON）
- [ ] `platform-poc` 与 `platform-p0` 无改动（git status 核对）
- [ ] 用户台账 G2 与 ui 清单校对完成

## 参考出处

| 出处（原文） | 原文原则 | 本次怎么实践（文件/改动） | 验证证据 |
| --- | --- | --- | --- |
| 用户 2026-12-28 原话「基于最新的 poc 整理出一版原型 HTML 来，我要给新的产品经理，他也是用 AI coding 来接着设计」 | 交付物需基于最新 POC、脱离后端可看、便于 AI coding 接续 | `交付物/prototype-v0.41/` 全部页面 + mock 层 + README / AI-HANDOFF | 浏览器走查；`check_package.py` |
| `.cursor/rules/sdd-html-no-direct-edit.mdc` | 改 / 新建原型 HTML 须先需求 → 设计 → 任务 → Plan → 放行票 | 本轮先升 v0.42 四件套并签票，再生成页面 | 放行票 `.cursor/sdd-html-gate.json` 版本 v0.42 |
| `.cursor/rules/obs-platform-trigger.mdc` 入口隔离 | 业务页不出现观测平台入口与 `/api/obs` | 原型不复制 `obs.*`，自检脚本断言 0 命中 | `check_package.py` |
| `.cursor/rules/explain-for-non-programmer.mdc` / `file-path-links.mdc` | 面向非程序员的 PM 要白话说明、给全路径可点链接、术语先翻译 | `README.md` / `AI-HANDOFF.md` 用四段结构、绝对路径与白话说明 | 文档审阅 |
| `.cursor/rules/user-requirements-ledger.mdc` | 用户新要求当回合入账、交付前对账 | 总账新增 G2；ui 清单追加 v0.42 校对结论 | 台账 diff |
| `handbook-basis` 评测维度（L4 定时 / 回归）与项目回归纪律 | 交付要能重复核验，不靠一次性口头走查 | 新增 `mock/check_package.py`；本机真实浏览器逐页走查并留存截图 | 脚本输出 + 截图 |
