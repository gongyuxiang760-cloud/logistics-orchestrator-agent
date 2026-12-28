# 星港物流一期 POC · 脱敏参考仓库

本仓库是从原 POC Git 仓库导出的**脱敏快照**，只作为新接手产品经理与 AI 编码的辅助参考材料。**不保证可直接运行、部署或通过全部测试**；原仓库中的个人数据、凭据、服务器信息和运行数据已移除。

## 包含内容

- `交付物/platform-poc/`：可运行 POC 的源码、页面、测试与随包夹具（已去掉运行数据库、截图、导出包、门禁票据与隐藏配置）。
  - 说明文档：`交付物/platform-poc/README.md`
  - 后端：`交付物/platform-poc/server/`
  - 页面：`交付物/platform-poc/web/`
  - 验收测试：`交付物/platform-poc/tests/`
- `交付物/repo-skeleton/40-project/`：各智能体与平台的需求、设计、任务、测试文档（Markdown / 少量脚本与 JSON），以及测算引擎资产（`A03-calc/assets/` 的脚本与参数）。
- `交付物/repo-skeleton/60-delivery/04-一期SRS/`：最新版 SRS V2.6（Markdown）与审核报告（Markdown）。

## 已脱敏 / 已移除

- **Git 历史**：未带入原 `.git` 历史与提交者信息；本仓库重新初始化为单一提交，作者统一为 `项目组 <project@example.local>`。
- **个人身份信息**：个人姓名、用户名、公司名、本机绝对路径（`/Users/...`）、本地资料目录路径。
- **账号与凭据**：演示服务器 IP / 端口地址、Basic Auth 账号名、密码说明、SSH 密钥名、环境变量文件（`.env`）与 API 密钥。
- **部署与运维**：发布脚本、服务器目录与归档路径相关示例已从正文中删除或替换为占位符。
- **运行数据与过程资料**：SQLite 数据库与备份、上传/导出文件、收件夹、截图、评测改动包；`过程文件/`（原始采集数据、调研草稿、旧脚本、备份）、旧版原型、归档目录、`.cursor/` 规则与放行/监督票据。
- **二进制办公文档与图片**：`.docx`、`.xlsx`（除测试夹具）、PDF、SRS 配图与测试截图未纳入，避免夹带文档属性或截图中的会话信息。

## 使用注意

- 本包不包含 `过程文件/.env`，大模型相关调用无密钥时会自动退回离线规则（详见 `platform-poc/README.md`）；本包也不含发布脚本，不能按原文直接发布。
- `platform-poc/tests/run_tests.py` 中原指向本机甲方资料目录的路径已被替换为占位路径，不存在该目录时会回落到随包的 `tests/fixtures/jiafang/` 小样夹具。
- 需要从零看业务与页面时，优先读 `platform-poc/README.md` 与 `repo-skeleton/40-project/PLATFORM-P0/01-requirement/working-baseline.md`、`02-design/poc-architecture.md`、`03-tasks/tasks-poc.md`。
- 如启动时缺少 `data/` 目录或数据库，POC 会按自身逻辑初始化；若运行失败，属于脱敏裁剪后的正常现象，请将其作为阅读材料而非交付成品使用。

## 脱敏核查

已对全仓库做文本与二进制字符串扫描，未发现个人姓名、用户名、本机用户目录、演示服务器地址 / 账号 / 密码、SSH 密钥名、真实 API 密钥或私钥残留；正文中少量 `/Users/` 字样仅出现在“自检规则说明”文字里，不是实际路径。
