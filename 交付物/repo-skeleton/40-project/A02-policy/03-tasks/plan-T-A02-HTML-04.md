# Plan：A02 入口交互补齐（KPI / 步骤思维链 / 源链接 / Word 导出）

关联：working-baseline v1.3 / DD-A02-04 / T-A02-HTML-04

## 改哪些文件

| 文件 | 改什么 | 为什么 |
| --- | --- | --- |
| `交付物/platform/policy.html` | Board/Signal 补 entries/source_url；KPI drill；`_methodHome` 五步 thought+links；表头源链接；`_exportReportWord` | 承接 v1.3 交互验收 |
| `交付物/platform/design-system/genui.js` | `foldHead` 支持 headLinks；`R.plan` 步骤可点开抽屉 | 通用能力，避免页面硬绑 DOM |
| `交付物/platform/design-system/tokens.css` | `.pstep` 可点样式、`.card-head-links` | 可发现性 |
| `功能基线清单_2026-12-11.md` | 追加 O-43 + 变更记录 | 防丢交互 |

## 明确不改

- 8 板块词表名称与业务口径文案（除加链接字段）
- A01 交接 `_goDiscover` 参数契约
- `/api/a02` 规则引擎与服务端采集
- shell 导航、其他智能体页

## 不做

- 不接真实 Word 服务端生成库（演示用 HTML-Word 下载）
- 不新增未探测过的域名外链（优先 sources.json 已登记入口）
- 不改折叠信息架构（主工作面 / 地图折叠 / 仅看有变更）

## 执行后自证

- [ ] diff 主要落在上表文件
- [ ] 浏览器实测：KPI×4、规程 pstep×5、源链接、导出下载
- [ ] 控制台无报错
