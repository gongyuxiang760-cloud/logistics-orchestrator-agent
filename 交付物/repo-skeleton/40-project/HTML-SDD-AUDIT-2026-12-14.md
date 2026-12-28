# HTML ↔ SDD 自检矩阵 · 2026-12-14（续完）

**判定**：星联交通一期 · SDD **强适用** · 闸门停在 **② 需求（G1 前）**。

## 自检总表

| HTML / 入口 | 对象 | requirement | design | tasks | 验证 | 结论 |
|---|---|---|---|---|---|---|
| `policy.html` | A02 | ✅ v1.2 | ✅ | ✅ | ✅ 浏览器 | ✅ |
| `leads.html` / `a01-*` | A01 | ✅ v2.3 | ✅ | ✅ | ✅ 果蔬隔离 | ✅ |
| `calc.html` | A03 | ✅ srs v4.1 | ✅ | ✅ | ✅ 浏览器工作台/公式优先（2026-12-14 13:xx） | ✅ |
| `capacity.html` + a07 | A07 | ✅ v1.2 | ✅ | ✅ | ✅ | ✅ |
| `a04.html` + `wecom-proto` | A04 | ✅ v1.2 | ✅ | ✅ | ✅ | ✅ |
| `vehicle.html` | A10 | ✅ v1.2 | ✅ | ✅ | ✅ | ✅ |
| `query.html` | A13 | ✅ V1.3 | ✅ V1.3 | ✅ HTML-02 | ✅ 看板默认·四能力·无周报月报主 CTA（2026-12-17） | ✅ |
| `x1.html` / `walkthrough` / `roles.html` / shell 协同组 | X1 | ✅ **RETIRED** | ✅ 废止 | ✅ 下线任务 | ✅ 入口已去 | ✅ **模块废止** |
| A05 `recon.html` | A05 | **不动** | — | — | — | ✅ |

## Git

| 仓 | 分支 / 提交 | 内容 |
|---|---|---|
| 复盘仓 | `cursor/public-access-auth` @ `da44bf1` + 本续提交 | platform + 40-project + 过程文件 |
| 复盘仓 | 本地 `main`（与上对齐，无 remote） | 便于后续默认主干 |
| 星联交通外壳 | `main` @ `8be361c` | SPEC-INDEX + SDD HTML 规则 |

**远程**：两仓均无 `git remote`，本轮无法 push；需你配置 origin 后再推。

## 事后 Plan

`PLAN-HTML-backfill-2026-12-14.md`（纪律：此后 HTML 禁止直改）。
