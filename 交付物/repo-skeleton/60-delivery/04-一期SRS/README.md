# 一期 SRS 整合版（生成物）

| 文件 | 说明 |
| --- | --- |
| `星港物流一期智能体-软件需求规格说明书-SRS-V2.5-对内.md` | 整合版 Markdown，**脚本生成，勿直改** |
| `星港物流一期智能体-软件需求规格说明书-SRS-V2.5-对内.docx` | 整合版 Word，由上面的 Markdown 导出 |
| `配图/` | 12 张配图，文件名与图号一致（fig-3-1 = 图 3-1） |
| `审查/` | 对照审查清单、专项审核报告 |

- 一手源：`../../40-project/`（各对象 01-requirement / 02-design / 03-tasks / 04-test，以及 `_shared/`）
- 重新生成：在 `repo-skeleton/` 下运行 `python3 50-assets/scripts/srs/build_srs.py`
- 校验未被直改：`python3 50-assets/scripts/srs/build_srs.py --check`
- 重画配图：`python3 50-assets/scripts/srs/figures/render_figures.py 60-delivery/04-一期SRS/配图`
- 历史版本：`../../70-archive/2026-12-19-srs-history/`
