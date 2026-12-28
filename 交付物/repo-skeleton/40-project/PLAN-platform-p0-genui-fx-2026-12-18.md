# Plan MD · platform-p0 GenUI 视觉重设计 v0.5

## 方向（已定 · 星联交通）

依据 `genui-design` + `PLAN-platform-redesign-genui-2026-12-17`：

- 功能层液态玻璃 / 内容卡不透明  
- 令牌 `--teal #00c2a8` · `--navy`  
- 招牌动效物理量对齐 Magic UI（Border Beam / Spotlight / Animated Tabs），**不引入** Tailwind 全家桶  

参考库（只借运动结构）：[magicuidesign/magicui](https://github.com/magicuidesign/magicui) · Motion · Aceternity Spotlight 语义  

## 改哪些

| 路径 | 动作 |
|---|---|
| `p0-shell.css` / 新建 `p0-fx.css` + `p0-fx.js` | 加强玻璃、四件套、M1–M3 |
| `app.html` / `board.html` / `admin.html` / `index.html` | 挂 fx；步进胶囊；Insight 聚光；欢迎卡流光 |
| `PLATFORM-P0` 01/02/03 | v0.5 |

## 不改哪些

- 业务剧本与假数据键名  
- 旧 `platform/**`  
- 不抄 Claude 演示紫皮  

## 人审边界

- 内容层 Insight 保持不透明白底  
- `prefers-reduced-motion` 降级  
