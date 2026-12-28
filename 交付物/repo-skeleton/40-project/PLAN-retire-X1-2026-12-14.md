# Plan：废止 X1 协同模块

关联：`X1-orchestration/01-requirement/RETIRED.md`

## 改哪些文件

| 文件 | 改什么 | 为什么 |
|---|---|---|
| `X1-orchestration/01-requirement/RETIRED.md` | 新增废止声明 | 权威出范围 |
| `collaboration.md` / `design.md` / `tasks.md` | 顶部标废止；tasks 改下线勾选 | 防继续实现 |
| `CHANGELOG` / `README` / `HTML-SDD-AUDIT` / `_shared` 相关行 | 标 X1 废止 | 索引一致 |
| `SPEC-INDEX.md`（星联交通仓） | 去掉或标注 X1 已废止 | 外壳索引 |
| `platform/design-system/shell.js` | 删除「协同」导航组 | 入口消失 |
| `x1.html` / `walkthrough.html` | 改为已下线页（不删文件以免死链惊吓） | 直链可解释 |
| 各页硬编码「协同」链、`recon.html` X1 链 | 去掉 | 无入口 |
| `home.html` 文案 | 去掉协同流转暗示 | 口径一致 |

## 明确不改

- A01–A13 各自业务需求正文（除去掉「必须经 X1 契约」这类硬依赖措辞若存在）
- A05 不动
- 不删 `40-project/X1-orchestration/` 目录（留废止声明）

## 不做

- 不重做另一套「协同中台」
- 不把 walkthrough 改成别的业务模块冒充

## 执行后自证

- [ ] 侧栏无「协同」
- [ ] 打开 x1.html / walkthrough.html 仅见已下线说明
- [ ] recon 等页无「X1 协同」链
- [ ] git 含 RETIRED + Plan + 入口层 diff
