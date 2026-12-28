# Plan MD · platform-p0 壳 IA v0.4（2026-12-18）

## 改哪些

| 路径 | 动作 |
|---|---|
| `PLATFORM-P0` 01/02/03 | 升 v0.4 壳导航与个人中心 |
| `platform-p0/p0-shell.css` | 侧栏收缩、个人中心弹层、C 栏设置 |
| `platform-p0/p0-shell.js` | 共享侧栏注入 + 收缩 + 个人中心 |
| `platform-p0/app.html` | 欢迎页；去返回入口/侧栏小程序；C 设置；个人中心 |
| `platform-p0/board.html` | 接入定死可收缩侧栏 |
| `platform-p0/admin.html` | 同上 |

## 不改哪些

- 不改旧 `platform/**`  
- 不改 mp-group/mp-work 主剧本（仅从个人中心链入）  
- 不宣称 G1  

## 人审边界

- 退出登录 = 回 `index.html`（演示）  
- Token 计量为【假】数字  
