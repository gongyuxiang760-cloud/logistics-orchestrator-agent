# Plan MD · platform-p0 玻璃壳 + 小程序两面（2026-12-18）

## 改哪些

| 路径 | 动作 |
|---|---|
| `platform-p0/p0-shell.css` | 新建 GenUI glass 令牌与外壳 |
| `platform-p0/app.html` | 回 `body.glass`；链到小程序面 |
| `platform-p0/board.html` / `admin.html` / `index.html` | 同玻璃底板；入口补小程序链 |
| `platform-p0/mp-group.html` | 新建：群内智能体收单/审/@【假】 |
| `platform-p0/mp-work.html` | 新建：小程序工作台适配【假】 |
| `platform-p0/README.md` | 补两面说明 |
| `PLATFORM-P0` 01/02/03 | 已升 v0.3 |

## 不改哪些

- **不改** `交付物/platform/**`（含旧 mp-proto/wecom-proto，只读对照）  
- 不接真企微/微信 API  
- 不宣称 G1  

## 人审边界

- 玻璃：功能层磨砂 / 内容卡不透明  
- 群面主闭环 vs 工作台例外面职责分开  
