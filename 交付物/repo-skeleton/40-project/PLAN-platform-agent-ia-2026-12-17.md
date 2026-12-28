# Plan：平台 Agent IA 重构（1B）+ 模糊意图语料（2B）

关联：`CHANGELOG-2026-12-17.md` · A05/A11 `RETIRED-MERGED` · A02/A04/A10/A13 升版  
Handbook FDE §6.2 / §8.2 · skill `enterprise-agent-platform`

## 改哪些

| 文件/目录 | 改什么 | 不改什么 |
| --- | --- | --- |
| SPEC-INDEX / 40-project README / CHANGELOG | 合并后目录 | 历史 changelog 正文 |
| A05 / A11 RETIRED-MERGED | 并入废止 | 旧 SRS 正文删库 |
| A04 / A10 / A02 / A13 requirement | 并入与统一看板口径 | 十问指标数字、磅差阈值原文 |
| `过程文件/platform-intent/*` | 模糊意图语料 + 路由脚本 | 各对象黄金集结构 |
| `platform/board.html` | 统一看板 A02∥A13 | — |
| `platform/admin.html` | 管理中心四 Tab 骨架 | 真审批后端 |
| `platform/query.html` / `policy.html` | 钉统一看板；入口文案 | A13 引擎公式 |
| `a04.html` / `vehicle.html` | 子域页签文案；弹层去 A05/A11 | 识别/可派核心逻辑大翻 |
| `recon.html` / `a11.html` | 归并引导 | 旧页完整功能扩张 |
| `design-system/obs-app.js` + 各页 agent 弹层 | 合并后清单 | X1 复活 |

## 明确不改

- 复活 X1；自由 NL2SQL；A13 定期周报月报 P0
- 真 cron / 真审批 API
- 一次改完所有页完整 A\|B\|C 三栏

## 人审边界

- 模块边界以 RETIRED-MERGED + 本 Plan 为准
- 看板异常必须规则字段，禁止模型随意染色
- 语料 `target_agent` 只用合并后编号

## 验收

见 CHANGELOG 验证条与 Plan 任务 verify。

---

## 补丁 · 侧栏统一入口 IA（2026-12-17 同日）

### 改哪些

| 文件 | 改什么 | 不改什么 |
| --- | --- | --- |
| CHANGELOG / A02·A13 FR | 统一入口与双钉口径 | 看板卡字段公式 |
| `design-system/shell.js` | 编排说明面板；双钉注入；设置抽屉含管理中心链 | 真编排后端 |
| `design-system/genui-spec.css` | `.ds-pin-row` | 令牌色板 |
| `board.html` | `?focus=`；去管理中心主推 | A02/A13 引擎 |

### 明确不改

- 复活侧栏 A01–A13 切换清单
- 管理中心占侧栏主位
- 设置改到右栏常驻 C 区

### 人审边界

- 用户只面对统一对话框；子 Agent 不作为聊天对象列出
- 双钉文案固定：政策监测 | 经营问数
