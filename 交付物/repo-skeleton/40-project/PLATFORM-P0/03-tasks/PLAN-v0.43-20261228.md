# PLAN v0.43 · 对账报账微信群真实群聊场景

日期：2026-12-28
依据：`01-requirement/working-baseline.md` v0.43（US-P0-43 · POC-181–184）→ `02-design/poc-architecture.md` §34（DD-POC-181–184）→ `03-tasks/tasks-poc.md` P203–P205
用户原话：「对账确认也是微信群，你这个是什么东西，要模拟微信群场景来设计整个流程」（附对账手机端截图，顶部为「对账确认 / 按对账行切换司机」小程序式头部）。

## 改哪些

1. `web/recon.html`：手机界面改为微信群壳——绿色群头（返回 / 群名 `#wxGroupTitle` / 成员副标题 / `···`）、细条「查看司机：」+ `#wxRowPick`、聊天区 `#wxPhone.chat-list.wx-chat`、底部输入栏 `#wxInputBar`（常用回复 `#wxQuick`、`#wxInput`、`#wxSend`）；入口按钮改「对账微信群」；主区说明改「逐行发到司机微信群确认」。
2. `web/scenes.js`：新增 `buildReconChat`（对账员群公告、其他司机短回复、对账卡片、司机右侧绿气泡、对账员回执、凭证卡片 / 异议受理、系统提示）；重构 `renderConfirm` 群聊渲染、滚动到底；新增 `sendWxMessage`（确认 / 异议关键词识别 → `/api/scenes/driver/reply`）、常用回复点击、输入框禁用态、`openBill` 对账单详情弹窗、卡片事件；`bindStatic` Esc 先关弹窗（若打开），再按一次关手机。
3. `web/scenes.css`：微信群样式（`.wx-ghead`、`.wx-pickbar`、`.wx-chat`、`.wx-inputbar`、`.chat-msg.me` 右侧绿气泡、`.chat-sys`、`.chat-card` 卡片消息、`.chat-role` 群头衔、`.chat-avatar` 彩色头像、`#wxInput` 等）。
4. `tests/run_tests.py`：新增 `t_v043_recon_group` 并登记 `server/obs.py::TEST_MAP`。
5. `tests/record_obs_badcases_v043.py`：归档 1 条 Badcase（对账手机端非微信群场景）并验证修复。
6. 文档：需求 / 设计 / 任务 / 本 Plan；README v0.43；`USER-REQUIREMENTS.md` A76 与校对记录；交卷包 v0.43；放行票 v0.43；本地提交打标，不推公网。

## 不改哪些

- 不改 `/api/scenes/*` 路由、权限矩阵、审计、确认卡机制；不改对账三态（未发送 / 已发送 / 已确认）与操作列映射。
- 不改巡检微信群、车货匹配司机端与右侧表单、真实地图、真实巡检 fixture。
- 不改既有政策 / 货源 / 测算 / 回单 / 维保口径与黄金数；不改观测平台隔离；不推公网。
