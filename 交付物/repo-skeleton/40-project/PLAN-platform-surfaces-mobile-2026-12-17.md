# Plan：管理中心 + 三演示面 + 小程序 + Web ABC

关联：`CHANGELOG-2026-12-17.md` 呈现面补丁 · skill `enterprise-agent-platform` / `logistics-scene-agent`

## 改哪些

| 文件 | 改什么 | 不改什么 |
| --- | --- | --- |
| CHANGELOG / 本 Plan / A13 FR | 入口与呈现面口径 | 十问指标数字 |
| `shell.js` | 侧栏管理中心(admin)；账户菜单三演示面 | 真 SSO |
| `admin.html` | 概览待审批优先；四 Tab 语义 | 真审批 API |
| `mp-proto.html` | 新建手机框小程序原型 | 真小程序发版 |
| `wecom-proto.html` | 仅被账户菜单挂链 | 业务剧本大翻 |
| `query.html` | C 栏 + 条件标签 | A13 引擎公式 |
| `board.html` | 右侧追问面板 | A02 定时真 cron |

## 明确不改

- 抄 Claude 演示配色/组件皮
- 一次把全部智能体页改成完整 ABC
- 用「华东毛利」替换星联交通口径

## 人审边界

- 管理中心只对管理者侧栏显隐；业务岗走企微/小程序场景面
- 演示面切换在账户菜单，不顶替政策监测|经营问数双钉

## 验收

见 CHANGELOG 呈现面补丁验证条。
