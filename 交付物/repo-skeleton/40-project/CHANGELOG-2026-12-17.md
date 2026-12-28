# 变更回灌 · 2026-12-17

## 决议

1. **平台 IA（1B）**：统一看板；A02 定时结构化报告与 A13 问数卡并排钉死；管理中心四页骨架；模糊意图编排语料（2B）。
2. **A05 → A04**：对账报账并入单据处理；A05 独立交付废止（`A05-recon/01-requirement/RETIRED-MERGED.md`）。
3. **A11 → A10**：运行与维保并入车辆档案；A11 独立交付废止（`A11-maint/01-requirement/RETIRED-MERGED.md`）。
4. 推翻「A05 规格暂不动」（2026-12-14）纪律——以本 changelog 为准。

## 对象版本（本轮）

| 对象 | 变更 |
| --- | --- |
| A04 | 吸收 A05 对账/结算子域 |
| A10 | 吸收 A11 维保/出车风险子域 |
| A02 | 定时报告 + 钉统一看板 |
| A13 | 统一看板 A13 分区；协同改写 A04/A10 |
| 平台 | `board.html`、intent corpus、admin 骨架 |

## 补丁 · 侧栏统一入口 IA（同日）

5. **统一入口**：侧栏取消「切换智能体」清单；`#agentBtn` 改为编排说明（路由层 + 结构化契约 + 子 Agent 为工具）。
6. **双钉**：原「管理中心 / 统一看板」主链改为并排 **政策监测 | 经营问数** → `board.html?focus=a02|a13`。
7. **设置**：左栏按钮打开**右侧抽屉**；管理中心另有设置抽屉深链。

## 补丁 · 呈现面与管理中心（同日）

8. **管理中心**：侧栏恢复入口，`data-roles=admin`（管理者可见）；概览待审批优先。
9. **演示面切换**：账户菜单 Web 工作台 / 企微群场景 / 小程序 三面（不占双钉位）。
10. **小程序原型**：`mp-proto.html` 底栏 对话|看板|历史；对照 skill 移动 IA，不抄演示皮。
11. **Web ABC**：`query.html` 桌面 C 栏；`board.html` 右侧追问面板。

## 补丁 · 直用平台重设计（同日）

12. **直用平台** = `app.html`（A|B|C 统一对话）+ `board.html` + `admin.html` + `mp-proto.html`；旧多 Agent 页降为编排深链工具面。
13. **小程序**：功能层 Liquid Glass（顶栏/底 Tab）；内容层不透明；GenUI 令牌 + M5 停靠栏。
14. **入口**：`index.html` 默认进 `app.html`。

## Plan

`PLAN-platform-redesign-genui-2026-12-17.md` · 此前 surfaces / agent-ia Plans
