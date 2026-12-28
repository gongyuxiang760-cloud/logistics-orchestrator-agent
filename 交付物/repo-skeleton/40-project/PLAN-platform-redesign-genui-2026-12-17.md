# Plan：直用平台重设计（GenUI + 编排 IA + 液态玻璃）

关联：CHANGELOG 补丁 12–14 · skill `genui-design` → `enterprise-agent-platform` interactive 01–05 · Apple Liquid Glass（仅功能层）

## 改哪些

| 文件 | 改什么 | 不改什么 |
| --- | --- | --- |
| CHANGELOG / 本 Plan / A13 FR | 直用平台口径 | 十问指标数字 |
| `platform/app.html` | 新建 A\|B\|C 主入口 | — |
| `platform/index.html` | 跳转 app.html | — |
| `platform/board.html` | 对齐看板追问循环 + 玻璃壳 | A02 真 cron |
| `platform/admin.html` | 对齐管理中心四页 | 真审批 API |
| `platform/mp-proto.html` | 功能层玻璃 + GenUI 令牌 | 真小程序发版 |
| `design-system/shell.js` | 演示面链到 app；任务历史语义 | 全站业务页重写 |

## 明确不改

- 一次重写 calc/leads/a04 等全部工具页为完整 ABC
- 抄 Claude interactive 演示皮
- 真企微 API / 真小程序发版

## 人审边界

- 用户只对 `app.html` 一个对话框；子 Agent 是工具
- 小程序玻璃只出现在顶栏/底 Tab，内容卡禁止玻璃

## 验收

见 CHANGELOG 与 Plan verify-redesign。
