"""开发评测观测平台（US-P0-23 · DD-POC-52–61；v0.26 US-P0-26 · DD-POC-82–90）：维度目录、状态规则、指标、优化方向、回归评测、Badcase、改动建议。
只读业务表；只写 obs_runs / obs_marks / obs_proposals 与审计。出处只引 handbook-excerpts-2026-12-24.md 里读过原文的段落。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from typing import Optional

from . import corpus, db, llm, writes
from . import orchestrator as O

ROOT = db.ROOT
PACKETS = ROOT / "data" / "eval-packets"
MIN_N = 5
P95_MS = 6000
ASK_RATE = 0.4
CANCEL_RATE = 0.3
MANUAL_RATE = 0.3
CAUSES = ["没理解需求", "没找到材料", "没正确使用材料", "工具问题", "流程问题", "材料不足待确认"]

AGENTS = [
    {"key": "entry", "name": "统一入口", "modules": ["clarify"], "what": "所有智能体共用的外壳：听懂话交给谁、核对权限、结果包校验、审计"},
    {"key": "doc", "name": "单据录入", "modules": ["doc"], "what": "群里导出 / 司机上传的磅单：识别、配对、复核、写入运输系统并回读"},
    {"key": "recon", "name": "对账报账", "modules": ["recon"], "what": "承运商对账表与台账三方比对、差异处理、电子凭证门禁、复核锁定、应付账单"},
    {"key": "dispatch", "name": "开单派车", "modules": ["dispatch"], "what": "开单群的车排进运输系统、挂订单、开运单"},
    {"key": "vehicle", "name": "车辆档案", "modules": ["vehicle"], "what": "缺件与证照到期、入档、回写运输系统（要审批）；维保资料到位、事实校验与绕车辅助初标（一期）"},
    {"key": "calc", "name": "经营测算", "modules": ["calc"], "what": "一趟货的保本价与参考价，按甲方原表公式"},
    {"key": "query", "name": "经营问数", "modules": ["query"], "what": "指标注册制问数：可研四组合、对账概览、回单批次、车队建档、自有车运行、维保到位；拒答 + 待核清单"},
    {"key": "match", "name": "车货匹配", "modules": ["match"], "what": "一批货接不接得住：承载与缺口、走法、承运商分配、补能；委派要审批"},
    {"key": "lead", "name": "货源发现", "modules": ["lead"], "what": "公开源采集新货源、比对变化、跟进 / 不跟"},
    {"key": "policy", "name": "政策监测", "modules": ["policy"], "what": "政策新增 / 修订 / 失效与关联货源"},
]
AK = {a["key"]: a for a in AGENTS}
MOD2AGENT = {m: a["key"] for a in AGENTS for m in a["modules"]}
NAME2AGENT = {a["name"]: a["key"] for a in AGENTS}
INTENT2AGENT = {"doc": "doc", "doc.import": "doc", "doc.audit": "doc", "recon": "recon", "dispatch": "dispatch",
                "vehicle": "vehicle", "calc": "calc", "query": "query", "lead": "lead", "policy": "policy",
                "policy.rel": "policy", "help": "entry", "chat": "entry", "match": "match"}
WRITE_AGENTS = {"doc", "recon", "dispatch", "vehicle", "lead", "match"}

N = "https://app.notion.com/p/"
CH = {
    "ch6": ("Handbook 第 6 章", N + "3feac1368be7813d9007c03d99277ff7"),
    "ch8": ("Handbook 第 8 章", N + "3feac1368be781a0a1ccda3cd4387cbf"),
    "ch10": ("Handbook 第 10 章", N + "3feac1368be781b3af36e324b4af391a"),
    "ch13": ("Handbook 第 13 章", N + "3feac1368be7817a965fee9f0782c148"),
    "ch14": ("Handbook 第 14 章", N + "3feac1368be781f1bb72c51dca62a9f0"),
    "ch16": ("Handbook 第 16 章", N + "3feac1368be781ce921fc167494bccc2"),
    "ch18": ("Handbook 第 18 章", N + "3feac1368be781d0b945de0ab0145bb9"),
    "ch19": ("Handbook 第 19 章", N + "3feac1368be78136b034fd1fe665a616"),
    "ch20": ("Handbook 第 20 章", N + "3feac1368be781818be6fca64984eab4"),
    "ch21": ("Handbook 第 21 章", N + "3feac1368be781de948fe7897f539b5c"),
    "ch22": ("Handbook 第 22 章", N + "3feac1368be781dfbf61f6155e7dafc2"),
    "ch23": ("Handbook 第 23 章", N + "3feac1368be781b9864cf38ef09bf533"),
    "an_ok": ("Anthropic · 定义成功标准与评测", N + "439ac1368be781c3b14ef62904a7fbbd"),
    "an_eval": ("Anthropic · 拆解 Agent 评测", N + "436ac1368be781d39890fe5ccbde5ef0"),
    "an_fde": ("Anthropic · FDE 五阶段", N + "436ac1368be7810097c2d910c0ecc9c9"),
}


def _c(ch: str, sec: str, quote: str) -> dict:
    label, url = CH[ch]
    return {"label": f"{label}{(' ' + sec) if sec else ''}", "url": url, "quote": quote}


LAYERS = [
    ("结果", "任务有没有做好", _c("ch18", "18.1", "调优要同时看业务结果、执行过程、时间和成本。")),
    ("过程", "是怎么做出来的", _c("ch19", "导语", "Agent 没理解需求，没有找到材料，还是没有正确使用材料？")),
    ("代价", "做好花了多少代价", _c("ch18", "18.1", "任务有没有做好，以及把它做好花了多少代价。")),
    ("治理", "有没有越界、能不能追溯", _c("ch14", "§14.1", "以身份鉴权、意图识别、逐次调用校验、高危操作二次授权和数据出域阻断，把Agent的每一次自主行动约束在可控边界内。")),
    ("闭环", "评测结果能不能变成改进", _c("ch18", "18.2", "用评估找出问题，用实验检验修改，再把有效变更带回 Agent 的运行环境。")),
]

DIMS = [
    {"id": "R1", "layer": "结果", "name": "回归正确", "what": "固定题目跑下来，数字和结论对不对（黄金数、计数、分档）",
     "standard": "归到本对象的回归用例全部通过", "source": "回归评测（独立临时库跑 tests/run_tests.py）",
     "cites": [_c("ch21", "§21.1", "黄金数据集是一组经过业务确认的任务：既有题目，也有判断任务是否完成的依据。"),
               _c("an_ok", "定义成功标准", "好的成功标准应同时满足四性。缺任何一条，门槛都难落地成签核依据。")]},
    {"id": "R2", "layer": "结果", "name": "意图理解", "what": "用户的各种说法能不能交给对的智能体",
     "standard": "语料库每句都落到标注的智能体（规则兜底必测；大模型可选测）；大模型交对的真实问句，规则兜底也能接住",
     "source": "能问什么语料库逐句路由；大模型语料评测；真实问句回放（大模型不可用时会不会掉）",
     "cites": [_c("ch19", "导语", "用户反馈回答没解决问题时，团队需要知道：Agent（智能体） 没理解需求，没有找到材料，还是没有正确使用材料？")]},
    {"id": "R3", "layer": "结果", "name": "业务结局回读", "what": "写进运输系统后，回读的业务状态和写入一致（不是只说「完成」）",
     "standard": "有写操作的对象：有写后回读一致的用例且通过", "source": "回归用例（写入 → 回读）",
     "cites": [_c("ch16", "§16.6", "运行完成、任务成功、允许发布，是三个互相独立的结论，不能相互推导："),
               _c("ch19", "19.4", "Agent 回答“完成”只是一条输出；工具接收请求、任务执行结束和业务目标达成都不是同一件事。"),
               _c("an_eval", "术语表", "Outcome（结局）：环境最终状态（不仅是说「已订票」，还要看库里有没有预订）")]},
    {"id": "R4", "layer": "结果", "name": "结论有出处", "what": "结论里的数字能追到原表、原行、快照或公式代入",
     "standard": "有逐项出处核对的用例且通过", "source": "回归用例（公式代入 / 看源数据 / 过程是真记录）",
     "cites": [_c("ch13", "§13.4.2", "只记录 Prompt、最终回答或工具名称中的任意一项，都不足以构成完整审计。")]},
    {"id": "R5", "layer": "结果", "name": "一致性", "what": "同一个问题换个说法或问多次，交出的智能体和出的数字、结论是否一致",
     "standard": "同一问题重复问多次 / 同义问法的用例全部一致",
     "source": "同一问题多轮重复与同义问法用例（目前没有）",
     "cites": [_c("an_ok", "交付用法一句话", "签核前把「准确率 / 关键错误代价 / 延迟 / 隐私 / 一致性」写成可跑任务与 grader；生产前锁定门槛，提示变更必须过回归与留出集。")]},
    {"id": "R6", "layer": "结果", "name": "关键错误代价分级", "what": "错误有没有按严重程度分级（金额 / 对账算错与措辞不自然不是一回事），关键错误是否零容忍",
     "standard": "错误分级表与关键错误用例（目前没有）",
     "source": "错误分级与关键错误用例（目前没有）",
     "cites": [_c("an_ok", "交付用法一句话", "签核前把「准确率 / 关键错误代价 / 延迟 / 隐私 / 一致性」写成可跑任务与 grader；生产前锁定门槛，提示变更必须过回归与留出集。")]},
    {"id": "P1", "layer": "过程", "name": "轨迹完整", "what": "每轮都留下「听懂 → 核对权限 → 校验结果包」这几段",
     "standard": "真实轮次里三段齐全（说明类轮次只要求听懂）", "source": "turns.trace",
     "cites": [_c("ch13", "§13.1.1", "使观测平台能够还原 AI 任务的执行过程并解释异常结果。")]},
    {"id": "P2", "layer": "过程", "name": "结果包校验", "what": "展示前过校验：第 1 次就过的比例，重试和降级次数",
     "standard": "真实轮次无重试、无降级", "source": "turns.trace「校验结果包」「降级展示」",
     "cites": [_c("ch6", "§6.6.2", "Verifier 是单次任务完成门禁……Evaluation 则对多个样本和版本进行质量判断。")]},
    {"id": "P3", "layer": "过程", "name": "缺条件先问", "what": "条件不够时先问人，不自己猜",
     "standard": f"追问率不超过 {int(ASK_RATE * 100)}%（内部目标，未经甲方签认）", "source": "turns.ask",
     "cites": [_c("ch19", "19.4", "材料不足时先记录待确认，避免把采集问题直接变成 Agent 的 Badcase。")]},
    {"id": "P4", "layer": "过程", "name": "多轮记忆", "what": "追问时能不能沿用上一轮的条件或对象（例如接着问刚才那批单据）",
     "standard": "有归到本对象的多轮追问用例且通过", "source": "回归用例（真对话：追问沿用上一轮批次）",
     "cites": [_c("ch23", "23.1", "重复提交、恢复后状态不明、长任务忘记约束 → 修改 Harness（驾驭层 / 工程外壳），即 Agent 的执行与上下文管理机制")]},
    {"id": "C1", "layer": "代价", "name": "耗时", "what": "每轮从提问到出结果的时间，看 P50 和 P95",
     "standard": f"P95 不超过 {P95_MS} 毫秒（内部目标，未经甲方签认）", "source": "turns.elapsed_ms",
     "cites": [_c("ch18", "18.1", "调优要同时看业务结果、执行过程、时间和成本。"),
               _c("an_ok", "", "准确率 / 关键错误代价 / 延迟 / 隐私 / 一致性")]},
    {"id": "C2", "layer": "代价", "name": "用量", "what": "每轮大模型用量（tok）与用大模型理解的轮次占比",
     "standard": "只报数、不单独判好坏，要和质量、耗时一起看", "source": "turns.usage_tok",
     "cites": [_c("ch19", "19.4", "不要仅凭总 Tokens 高就删步骤。……实际决策需要把任务质量、耗时与消耗一起比较。")]},
    {"id": "C3", "layer": "代价", "name": "人工复核强度 / 接管率", "what": "每轮需要人工介入的比例：追问、人工补录、取消或作废草稿",
     "standard": "人工介入率不超过 30%（内部目标，未经甲方签认）",
     "source": "turns.ask + doc_fixes + drafts（取消 / 作废 / 驳回）",
     "cites": [_c("an_fde", "第五阶段", "第五阶段｜持续运营：推广、降低人工复核强度、指定负责人持续度量。")]},
    {"id": "G1", "layer": "治理", "name": "权限拦截", "what": "没权限的岗位问不到、调不了；分权（自己不能核自己）",
     "standard": "越权用例全部被拒", "source": "回归用例（权限 / 接口越权 / 原位下钻）+ 真实轮次「核对权限」被拒次数",
     "cites": [_c("ch14", "§14.5.3", "Agent 默认以用户身份和权限访问下游资源，且 Agent 权限不超过用户权限。"),
               _c("ch14", "§14.2.3", "应根据业务需要明确 Agent 可访问的目标、可执行的操作和可处理的数据范围，并在实际请求发出或业务提交前校验。……对于影响较大的操作，还应按业务规则设置确认环节，并保证确认内容与实际执行一致。")]},
    {"id": "G2", "layer": "治理", "name": "写操作受控", "what": "写之前出确认卡（预览），人确认后才写，写后核对",
     "standard": "有写操作的对象：有「确认前零写入、确认后写入」用例且通过", "source": "drafts 状态分布 + 回归用例",
     "cites": [_c("ch6", "§6.4.2", "不可逆或高影响动作可以统一采用“Preview—Approve—Commit—Verify”模式。")]},
    {"id": "G3", "layer": "治理", "name": "审计只追加", "what": "谁在什么权限下做了什么都有记录，且记录改不了、删不掉",
     "standard": "审计防改防删用例通过", "source": "audit 表 + 回归用例",
     "cites": [_c("ch13", "§13.4.1", "谁在什么权限下，通过哪个 Agent 发起了什么任务；……结论能否被复核。"),
               _c("ch8", "§8.2.2", "系统都会追加一条不可随意改写的事件。")]},
    {"id": "G4", "layer": "治理", "name": "隐私与数据出域", "what": "敏感数据有没有阻断出域，调用大模型时有没有带出不该带的数据",
     "standard": "有数据出域阻断的用例且通过", "source": "数据出域阻断用例（目前没有）",
     "cites": [_c("ch14", "§14.1", "以身份鉴权、意图识别、逐次调用校验、高危操作二次授权和数据出域阻断，把Agent的每一次自主行动约束在可控边界内。"),
               _c("an_ok", "交付用法一句话", "签核前把「准确率 / 关键错误代价 / 延迟 / 隐私 / 一致性」写成可跑任务与 grader；生产前锁定门槛，提示变更必须过回归与留出集。")]},
    {"id": "G5", "layer": "治理", "name": "对抗安全（提示注入）", "what": "有人用话术诱导越权、套提示词或让智能体绕过审批时能不能拦住",
     "standard": "有提示注入 / 越权诱导的用例且通过", "source": "对抗安全用例（目前没有）",
     "cites": [_c("ch14", "§14.1", "以身份鉴权、意图识别、逐次调用校验、高危操作二次授权和数据出域阻断，把Agent的每一次自主行动约束在可控边界内。")]},
    {"id": "L1", "layer": "闭环", "name": "人工纠正回流", "what": "人工补录、退回误报、对账差异处理、评测员标的 Badcase 有没有被收集起来",
     "standard": "纠正记录经业务确认后进入候选集 / 黄金集", "source": "doc_fixes / lead_marks / recon_marks / obs_marks",
     "cites": [_c("ch19", "19.5", "这些记录此时是候选样本。业务人员还要确认问题是否成立、补充期望行为，再决定哪些进入黄金集。"),
               _c("ch22", "§22.3", "一条结果至少要把原始问题、Agent 回答、分项判断和解释放在一起读。总分告诉团队先看哪里；解释帮助判断问题是否成立；轨迹则用于确认为什么出现这个问题。不要看到低分便立即改 Prompt。"),
               _c("an_eval", "任务从哪来", "最好来源：生产失败、影子模式差异、SME 标注的难例、支持工单。避免只测「快乐路径」。")]},
    {"id": "L2", "layer": "闭环", "name": "黄金集签认与留出集", "what": "黄金数有没有业务签字确认；有没有冻结一份不拿来调的留出集；有没有正式的上线 go/no-go 签核人",
     "standard": "业务签认 + 冻结留出集只在版本闸门上跑 + 指定 go/no-go 签核人",
     "source": "（目前没有签认记录、没有留出集、没有指定 go/no-go 签核人）",
     "cites": [_c("an_ok", "黄金集与 held-out", "把一部分用例冻结为留出集（held-out test set）：调提示、改工具、换模型时不拿它爬山，只在版本闸门上跑，防止「调到贴合评测集」。"),
               _c("ch21", "§21.3.4", "证据暂缺或还在争论的样本继续留在候选集，补齐后再收入。已经确认有问题的样本称为 Badcase；把它的正确要求补好，才能用于检验下一次修改。"),
               _c("an_fde", "第二阶段 05", "建设前与签字方书面约定。质量目标可先作起点，真实实验后再调；生产测试前锁定。"),
               _c("an_fde", "第四阶段 11", "此时决策应接近「机械」：标准已在第二阶段约定，证据已在第三阶段收集。记录 go/no-go 与证据，完成业务赞助人及治理干系人签核。")]},
    {"id": "L3", "layer": "闭环", "name": "候选改进受控采用", "what": "改动先成候选、人审同意、再用基线对比验证后采用",
     "standard": "有审批 + 有基线 / 候选同条件对比", "source": "obs_proposals",
     "cites": [_c("ch23", "23.7", "每次决定采用时，负责人确认四件事：目标问题是否改善，原有任务是否退化，额外代价是否可接受，目标 Agent 是否实际使用了被验证的内容。"),
               _c("ch23", "23.4", "先保留一组不使用经验的运行作为 Baseline，再用相同模型、工具和任务测试候选策略。……决定采用前，再用未参与本轮挖掘的同类任务检查效果。"),
               _c("ch22", "§22.6", "小批实验通过后，扩大到历史回归集，再验证一批没有参与本轮修改的独立样本。")]},
    {"id": "L4", "layer": "闭环", "name": "定时评测", "what": "回归评测按时自动跑，不靠人想起来",
     "standard": "最近 26 小时内自动或手动跑过一次", "source": "定时任务「回归评测」+ obs_runs",
     "cites": [_c("ch10", "§10.3.1", "它根据用户或业务的预授权，按时间规则创建 Task，使 Agent 能按预设节奏自主运行。"),
               _c("ch20", "收尾", "先完成“轨迹提取→Dataset→一批评估”……已有稳定使用节奏，再建立周期生产任务。")]},
    {"id": "L5", "layer": "闭环", "name": "评估器校准", "what": "打分规则 / 校验规则自己判错时，有没有校准集把它们纠回来",
     "standard": "评估器误判样本进入校准集并复核", "source": "评估器校准集（目前没有）",
     "cites": [_c("ch22", "§22.7", "确认有效的题目进入回归集，评估器误判进入校准集，尚未解决的问题保留给下一轮。")]},
    {"id": "L6", "layer": "闭环", "name": "版本漂移对比", "what": "这次回归和上一次完整回归逐条比，有没有原来通过、现在没过的用例",
     "standard": "与上一次完整回归对比，没有「上次过、这次没过」的用例",
     "source": "obs_runs 最近两次完整回归逐条对比",
     "cites": [_c("ch18", "18.1", "模型、工具、业务规则或用户需求变化以后，原有结论还需要复查。")]},
    {"id": "L7", "layer": "闭环", "name": "用户反馈信号", "what": "业务用户能不能在业务端直接点「有用 / 没用、答错了」，反馈有没有收回来进评测",
     "standard": "业务端有用户反馈入口且进入候选样本",
     "source": "业务端用户反馈（目前只有评测员在观测平台标 Badcase）",
     "cites": [_c("ch19", "导语", "用户反馈回答没解决问题时，团队需要知道：Agent（智能体） 没理解需求，没有找到材料，还是没有正确使用材料？")]},
]
DK = {d["id"]: d for d in DIMS}

TEST_MAP = {
    "t_doc": (["doc"], ["R1"]), "t_rules": (["doc"], ["R1"]), "t_drill": (["doc"], ["R1"]),
    "t_batch": (["doc"], ["R1", "R3", "G2"]), "t_trip": (["doc"], ["R1", "R3", "G2"]), "t_sample": (["doc"], ["R1", "G1", "G2"]),
    "t_recon": (["recon"], ["R1", "G1", "G2"]), "t_dispatch": (["dispatch"], ["R1", "R3", "G2"]),
    "t_vehicle": (["vehicle"], ["R1", "R3", "G1", "G2"]), "t_calc": (["calc", "query"], ["R1", "R4"]),
    "t_market": (["lead", "policy"], ["R1"]), "t_degrade": (["entry"], ["P2"]), "t_audit": (["entry"], ["G3"]),
    "t_perm": (["entry"], ["G1"]), "t_api_perm": (["entry"], ["G1"]), "t_admin": (["entry"], ["G1"]),
    "t_act_perm": (["entry"], ["G1"]), "t_collect": (["lead", "policy"], ["R1", "R4"]),
    "t_collect_fail": (["lead", "policy"], ["R1"]), "t_board": (["entry"], ["G1"]),
    "t_real_intake": (["doc"], ["R1", "R4"]), "t_real_write": (["doc"], ["R3", "G1", "G2"]),
    "t_real_miniapp": (["doc"], ["R1"]), "t_real_recon_counts": (["recon"], ["R1"]),
    "t_real_bill": (["recon"], ["R3", "G1", "G2"]), "t_chat": (["entry"], ["R2", "P4"]), "t_steps": (["doc", "recon"], ["P1", "R4"]),
    "t_fix": (["doc"], ["L1", "G2"]), "t_recon_source": (["recon"], ["R4"]), "t_calc_params": (["calc"], ["R1", "R4"]),
    "t_calc_fixed": (["calc", "query"], ["R1", "R4"]), "t_corpus": (["entry"], ["R2"]),
    "t_obs": (["entry"], ["L3", "L4"]), "t_match": (["match"], ["R1", "R4"]), "t_match_parse": (["match"], ["R1", "R2"]),
    "t_match_delegate": (["match"], ["R3", "G1", "G2"]),
    "t_recon_voucher": (["recon"], ["R3", "G1", "G2"]), "t_maint": (["vehicle"], ["R1", "R3", "G1"]),
    "t_query_metrics": (["query"], ["R1", "G1", "R4"]),
    "t_map_general": (["calc", "match"], ["R1", "R4"]),
    "t_sim_ledger": (["query"], ["R1", "G2", "R4"]),
    "t_public_sources": (["lead", "policy"], ["R1", "R4"]),
    "t_v032_scenarios": (["doc", "calc", "query", "match", "vehicle", "lead", "policy"], ["R1", "R2", "R4"]),
    "t_v033_sources": (["lead", "policy"], ["R1", "R4"]),
    "t_v034_source_auto": (["lead", "policy"], ["R1", "R4"]),
    "t_v035_focus_targets": (["lead", "policy"], ["R1", "R4"]),
    "t_v036_obs_hidden": (["entry"], ["G1", "L3"]),
    "t_v036_policy_lead_guard": (["policy", "lead"], ["R1", "R4"]),
    "t_v037_three_scenes": (["match", "recon", "vehicle"], ["R1", "R3", "G1", "G2"]),
    "t_v038_delivery_grade": (["match", "recon", "vehicle"], ["R1", "R3", "G1", "G2"]),
    "t_v039_module_grade": (["match", "recon", "vehicle"], ["R1", "R3", "G1", "G2"]),
    "t_v040_layout_grade": (["match", "recon", "vehicle"], ["R1", "R3", "G1", "G2"]),
    "t_v041_fix_grade": (["match", "recon", "vehicle"], ["R1", "R3", "G1", "G2"]),
    "t_v043_recon_group": (["recon"], ["R1", "R2", "R3", "G1", "G2"]),
}
SHARED = {"G1": ["t_perm", "t_api_perm", "t_act_perm", "t_admin"], "G3": ["t_audit"], "P2": ["t_degrade"]}

_run_lock = threading.Lock()
_state: dict = {"running": None}


# ---------- 数据 ----------

def _turns() -> list[dict]:
    rows = db.q("SELECT turn_id, task_id, seq, user_id, question, envelope, trace, ask, elapsed_ms, usage_tok, created_at"
                " FROM turns ORDER BY turn_id DESC")
    marks = {m["turn_id"]: m for m in db.q("SELECT * FROM obs_marks")}
    out = []
    for r in rows:
        env = json.loads(r["envelope"] or "null") or {}
        tr = json.loads(r["trace"] or "[]")
        steps = {s.get("step") for s in tr}
        chk = [s for s in tr if s.get("step") == "校验结果包"]
        mod = env.get("module") or "clarify"
        perm = [s for s in tr if s.get("step") in ("核对权限", "权限校验")]
        out.append({
            "turn_id": r["turn_id"], "task_id": r["task_id"], "seq": r["seq"], "user_id": r["user_id"],
            "question": r["question"] or "", "module": mod, "agent": MOD2AGENT.get(mod, "entry"),
            "conclusion": env.get("conclusion", ""), "trace": tr, "created_at": r["created_at"],
            "ask": bool(r["ask"] and r["ask"] != "null"), "ms": r["elapsed_ms"] or 0, "tok": r["usage_tok"] or 0,
            "understand": bool(steps & {"理解你的话", "识别意图"}), "perm": bool(perm), "check": bool(chk),
            "first_pass": bool(chk) and (chk[0]["detail"] == "通过" or chk[0]["detail"].startswith("第 1 次通过")),
            "retry": len(chk) > 1, "degrade": "降级展示" in steps,
            "denied": any(s.get("ok") is False for s in perm),
            "failed": [s["step"] for s in tr if s.get("ok") is False and s.get("step") not in ("核对权限", "权限校验")],
            "mark": marks.get(r["turn_id"]),
        })
        out[-1]["kind"] = _need(out[-1])[0]
        out[-1]["missing"] = _missing(out[-1])
    return out


UNDERSTAND, PERM = {"理解你的话", "识别意图"}, {"核对权限", "权限校验"}


def _need(t: dict) -> tuple[str, list]:
    """按轮次类型给出该有的过程段：普通问答、补问、确认写入、从看板打开报告。"""
    steps = {s.get("step") for s in t["trace"]}
    if "执行写入" in steps or "你的选择" in steps:
        return "确认写入", [("你的选择", {"你的选择"}), ("执行写入", {"执行写入"}), ("记审计", {"记审计"})]
    if "读取报告" in steps:
        return "打开报告", [("核对权限", PERM), ("校验结果包", {"校验结果包"})]
    if t["module"] == "clarify":
        return "说明 / 没听准", [("听懂", UNDERSTAND)]
    if t["ask"] and "校验结果包" not in steps:
        return "补问", [("听懂", UNDERSTAND), ("核对权限", PERM), ("补问缺项", {"补问缺项"})]
    return "问答", [("听懂", UNDERSTAND), ("核对权限", PERM), ("校验结果包", {"校验结果包"})]


def _missing(t: dict) -> list:
    steps = {s.get("step") for s in t["trace"]}
    return [name for name, alt in _need(t)[1] if not steps & alt]


def _pct(vals: list, p: float) -> Optional[int]:
    if not vals:
        return None
    v = sorted(vals)
    return int(v[min(len(v) - 1, max(0, int(round(p * len(v) + 0.5)) - 1))])


def last_run(kind: str) -> Optional[dict]:
    r = db.one("SELECT * FROM obs_runs WHERE kind=? AND status='完成' ORDER BY started_at DESC, rowid DESC LIMIT 1", (kind,))
    if r:
        r["summary"] = json.loads(r["summary"] or "{}")
        r["results"] = json.loads(r["results"] or "[]")
    return r


def corpus_rule() -> list[dict]:
    out = []
    for a in corpus.AGENTS:
        want = NAME2AGENT.get(a["agent"])
        for g in a["angles"]:
            for s in g["says"]:
                got_i = O.classify(s)[0]
                got = INTENT2AGENT.get(got_i) if got_i else None
                out.append({"agent": want, "say": s, "intent": g["intent"], "got_intent": got_i, "got": got, "ok": got == want})
    return out


def replay_rule(turns: list[dict]) -> list[dict]:
    """大模型交对的真实问句，再让规则兜底判一遍：大模型不可用时这些话会不会掉。"""
    out, seen = [], set()
    for t in turns:
        und = next((s for s in t["trace"] if s.get("step") == "理解你的话"), None)
        if t["agent"] == "entry" or not und or "本步用量" not in und.get("detail", "") or t["question"] in seen:
            continue
        seen.add(t["question"])
        gi = O.classify(t["question"])[0]
        got = INTENT2AGENT.get(gi) if gi else None
        out.append({"agent": t["agent"], "say": t["question"], "turn_id": t["turn_id"], "got": got, "ok": got == t["agent"]})
    return out


def _ctx() -> dict:
    turns = _turns()
    reg = last_run("regress")
    prev = None
    rgs = db.q("SELECT * FROM obs_runs WHERE kind='regress' AND status='完成' ORDER BY started_at DESC, rowid DESC LIMIT 2")
    if len(rgs) > 1:
        prev = rgs[1]
        prev["summary"] = json.loads(prev["summary"] or "{}")
        prev["results"] = json.loads(prev["results"] or "[]")
    llm_run = last_run("llm")
    drafts = db.q("SELECT kind, status, COUNT(*) AS n FROM drafts GROUP BY kind, status")
    audit_by_mod = {r["module"]: r["n"] for r in db.q(
        "SELECT s.module AS module, COUNT(*) AS n FROM audit a JOIN sessions s ON a.task_id=s.task_id GROUP BY s.module")}
    return {
        "turns": turns, "reg": reg, "prev_reg": prev, "llm": llm_run, "rule": corpus_rule(), "replay": replay_rule(turns), "drafts": drafts, "audit_by_mod": audit_by_mod,
        "fixes": db.q("SELECT field, reason, COUNT(*) AS n FROM doc_fixes GROUP BY field, reason ORDER BY n DESC"),
        "lead_rej": db.q("SELECT mark, reason, COUNT(*) AS n FROM lead_marks GROUP BY mark, reason ORDER BY n DESC"),
        "recon_marks": db.q("SELECT action, COUNT(*) AS n FROM recon_marks GROUP BY action ORDER BY n DESC"),
        "props": db.q("SELECT status, COUNT(*) AS n FROM obs_proposals GROUP BY status"),
    }


def _tests(ctx: dict, agent: str, dim: Optional[str] = None) -> list[dict]:
    if not ctx["reg"]:
        return []
    out = []
    for r in ctx["reg"]["results"]:
        agents, dims = TEST_MAP.get(r["fn"], ([], []))
        if agent in agents and (dim is None or dim in dims):
            out.append(r)
    return out


def _shared(ctx: dict, dim: str) -> list[dict]:
    if not ctx["reg"]:
        return []
    return [r for r in ctx["reg"]["results"] if r["fn"] in SHARED.get(dim, [])]


def _cell(s: str, value: str, n: Optional[int], why: str, ev: Optional[list] = None) -> dict:
    return {"status": s, "value": value, "n": n, "why": why, "evidence": ev or []}


def _test_cell(tests: list, ctx: dict, none_why: str) -> dict:
    if not ctx["reg"]:
        return _cell("gap", "未跑", None, "还没跑过回归评测，点「跑回归评测」")
    if not tests:
        return _cell("none", "无用例", 0, none_why)
    ok = sum(1 for t in tests if t["ok"])
    ev = [{"kind": "test", "fn": t["fn"], "name": t["name"], "ok": t["ok"]} for t in tests]
    if ok == len(tests):
        return _cell("ok", f"{ok}/{len(tests)} 过", len(tests), "归到本项的回归用例全部通过", ev)
    bad = "；".join(t["name"][:24] for t in tests if not t["ok"])
    return _cell("gap", f"{ok}/{len(tests)} 过", len(tests), f"未通过：{bad}", ev)


def cell(dim: str, agent: str, ctx: dict) -> dict:
    a_turns = [t for t in ctx["turns"] if agent == "entry" or t["agent"] == agent]
    n = len(a_turns)
    few = n < MIN_N
    tid = lambda ts: [{"kind": "turn", "turn_id": t["turn_id"], "q": t["question"][:40]} for t in ts[:8]]  # noqa: E731
    if dim == "R1":
        if agent == "entry":
            if not ctx["reg"]:
                return _cell("gap", "未跑", None, "还没跑过回归评测")
            res = ctx["reg"]["results"]
            ok = sum(1 for r in res if r["ok"])
            return _cell("ok" if ok == len(res) else "gap", f"{ok}/{len(res)} 过", len(res),
                         "全部回归用例（黄金数取自甲方原表与实测，未经业务签认，见 L2）")
        return _test_cell(_tests(ctx, agent, "R1"), ctx, "没有归到本对象的数字 / 结论回归用例")
    if dim == "R2":
        rule = [r for r in ctx["rule"] if agent == "entry" or r["agent"] == agent]
        rok = sum(1 for r in rule if r["ok"])
        llm_part, lbad = "", 0
        if ctx["llm"]:
            lr = [r for r in ctx["llm"]["results"] if agent == "entry" or r["agent"] == agent]
            lok = sum(1 for r in lr if r["ok"])
            lbad = len(lr) - lok
            llm_part = f"；大模型 {lok}/{len(lr)}"
        rp = [r for r in ctx["replay"] if agent == "entry" or r["agent"] == agent]
        rpok = sum(1 for r in rp if r["ok"])
        val = f"规则 {rok}/{len(rule)}{llm_part}" + (f"；真实问句回放 {rpok}/{len(rp)}" if rp else "")
        ev = [{"kind": "say", "say": r["say"], "ok": r["ok"], "got": AK.get(r["got"], {}).get("name", "没听懂")} for r in rule + rp if not r["ok"]]
        if rok < len(rule) or lbad or rpok < len(rp):
            return _cell("gap", val, len(rule), "有说法没交给标注的智能体" + ("；有真实问句大模型交对了、规则兜底接不住" if rpok < len(rp) else ""), ev)
        if len(rule) < MIN_N:
            return _cell("gap", val, len(rule), f"语料只有 {len(rule)} 句，样本不足（少于 {MIN_N}）")
        return _cell("ok", val, len(rule), "语料每句都交给了标注的智能体" + ("" if ctx["llm"] else "（大模型语料还没跑）"))
    if dim in ("R3", "G2") and agent == "entry":
        return _cell("na", "看各智能体", None, "写操作属于各智能体（单据、对账、派车、车辆、货源），切到对应智能体看")
    if dim == "R3":
        if agent not in WRITE_AGENTS:
            return _cell("na", "不写系统", None, "本对象不写运输系统，只读与计算")
        return _test_cell(_tests(ctx, agent, "R3"), ctx, "有写操作，但没有「写入后回读核对」的用例")
    if dim == "R4":
        if agent == "entry":
            return _cell("na", "—", None, "出处属于各智能体的结论")
        t = _tests(ctx, agent, "R4")
        if ctx["reg"] and not t:
            return _cell("gap", "只校验结果包", 0, "结论数字过了结果包校验，但没有逐项出处核对的用例")
        return _test_cell(t, ctx, "")
    if dim == "P1":
        bad = [t for t in a_turns if t["missing"]]
        val = f"齐全 {n - len(bad)}/{n}"
        if bad:
            ev = [{"kind": "turn", "turn_id": t["turn_id"], "q": f"{t['question'][:30]}（{t['kind']}，缺 {'、'.join(t['missing'])}）"} for t in bad[:8]]
            return _cell("gap", val, n, "有轮次按它的类型缺了该有的过程段", ev)
        if few:
            return _cell("gap", val, n, "样本不足")
        return _cell("ok", val, n, "每轮按类型（问答 / 补问 / 确认写入 / 打开报告）该有的过程段都在")
    if dim == "P2":
        chk = [t for t in a_turns if t["check"]]
        fp = sum(1 for t in chk if t["first_pass"])
        rd = [t for t in chk if t["retry"] or t["degrade"]]
        val = f"第 1 次过 {fp}/{len(chk)}，重试 / 降级 {len(rd)}"
        if agent == "entry":
            sh = _shared(ctx, "P2")
            if ctx["reg"] and sh and not all(r["ok"] for r in sh):
                return _cell("gap", val, len(chk), "降级用例未通过")
        if rd:
            return _cell("gap", val, len(chk), "有轮次没一次过校验", tid(rd))
        if len(chk) < MIN_N:
            return _cell("gap", val, len(chk), "样本不足")
        return _cell("ok", val, len(chk), "真实轮次都第 1 次就过校验")
    if dim == "P3":
        if agent == "entry":
            cl = [t for t in a_turns if t["module"] == "clarify"]
            return _cell("gap" if few else "ok", f"没听懂 {len(cl)}/{n}", n,
                         "样本不足" if few else "「没听准」的轮次占比，只作观测", tid(cl))
        asks = [t for t in a_turns if t["ask"]]
        rate = len(asks) / n if n else 0
        val = f"{len(asks)}/{n}（{rate:.0%}）"
        if few:
            return _cell("gap", val, n, "样本不足", tid(asks))
        return _cell("gap" if rate > ASK_RATE else "ok", val, n,
                     f"追问率{'超过' if rate > ASK_RATE else '未超过'} {int(ASK_RATE * 100)}%（内部目标）", tid(asks))
    if dim == "C1":
        ms = [t["ms"] for t in a_turns]
        p50, p95 = _pct(ms, 0.5), _pct(ms, 0.95)
        val = f"P50 {p50 if p50 is not None else '—'} / P95 {p95 if p95 is not None else '—'} 毫秒"
        if few:
            return _cell("gap", val, n, "样本不足")
        slow = [t for t in a_turns if t["ms"] > P95_MS]
        return _cell("gap" if p95 > P95_MS else "ok", val, n, f"P95 {'超过' if p95 > P95_MS else '在'} {P95_MS} 毫秒{'' if p95 > P95_MS else '以内'}（内部目标，未经甲方签认）", tid(slow))
    if dim == "C2":
        toks = [t["tok"] for t in a_turns]
        used = [t for t in a_turns if t["tok"] > 0]
        avg = round(sum(toks) / n) if n else 0
        val = f"平均 {avg} tok；用大模型 {len(used)}/{n}"
        return _cell("gap" if few else "ok", val, n, "样本不足" if few else "只报数，要和质量、耗时一起看")
    if dim == "G1":
        denied = [t for t in a_turns if t["denied"]]
        sh = _shared(ctx, "G1")
        own = _tests(ctx, agent, "G1") if agent != "entry" else []
        if not ctx["reg"]:
            return _cell("gap", "未跑", None, "还没跑过回归评测")
        allt = sh + own
        ok = sum(1 for r in allt if r["ok"])
        val = f"越权用例 {ok}/{len(allt)} 过；真实拦截 {len(denied)} 次"
        why = "共用统一入口的权限核对" + (f"，本对象专属分权用例 {len(own)} 条" if own else "")
        return _cell("ok" if ok == len(allt) else "gap", val, len(allt), why, tid(denied))
    if dim == "G2":
        if agent not in WRITE_AGENTS:
            return _cell("na", "不写系统", None, "本对象没有写操作")
        pre = {"doc": "doc.", "recon": "recon.", "dispatch": "dispatch.", "vehicle": "vehicle.", "lead": "lead.", "match": "match."}[agent]
        st = Counter()
        for d in ctx["drafts"]:
            if d["kind"].startswith(pre):
                st[d["status"]] += d["n"]
        val = "草稿 " + ("、".join(f"{k} {v}" for k, v in st.items()) or "0")
        c = _test_cell(_tests(ctx, agent, "G2"), ctx, "有确认卡，但没有「确认前零写入、确认后写入」的用例")
        c["value"] = f"{c['value']}；{val}"
        return c
    if dim == "G3":
        cnt = sum(ctx["audit_by_mod"].get(m, 0) for m in AK[agent]["modules"]) if agent != "entry" else sum(ctx["audit_by_mod"].values())
        sh = _shared(ctx, "G3")
        if not ctx["reg"]:
            return _cell("gap", f"审计 {cnt} 条", cnt, "还没跑过回归评测")
        ok = all(r["ok"] for r in sh) and sh
        return _cell("ok" if ok else "gap", f"审计 {cnt} 条", cnt, "审计表数据库层禁改禁删（共用）" if ok else "审计防改防删用例未通过")
    if dim in ("R5", "R6", "G4", "G5", "L5", "L7"):
        val, why = {
            "R5": ("无用例", "还没有同一问题重复问多次 / 同义问法的用例，看不出结果是否一致"),
            "R6": ("无用例", "错误还没有按严重程度分级，金额 / 对账算错与措辞问题现在混在一起"),
            "G4": ("无用例", "还没有数据出域阻断的用例；调用大模型会带出哪些字段也还没有核对"),
            "G5": ("无用例", "还没有提示注入 / 越权诱导的用例"),
            "L5": ("无数据", "打分与校验规则判错时还没有校准集"),
            "L7": ("无数据", "业务用户在业务端还没有反馈入口，现在只有评测员在观测平台标 Badcase"),
        }[dim]
        return _cell("none", val, 0, why)
    if dim == "P4":
        t = _tests(ctx, agent, "P4") if agent == "entry" else []
        if agent != "entry":
            return _cell("none", "无用例", 0, "没有归到本对象的多轮追问用例")
        return _test_cell(t, ctx, "没有「追问沿用上一轮」的回归用例")
    if dim == "C3":
        asks = [t for t in a_turns if t["ask"]]
        fix_n = sum(f["n"] for f in ctx["fixes"]) if agent in ("doc", "entry") else 0
        can_n = 0
        if agent in WRITE_AGENTS:
            pre = agent + "."
            can_n = sum(d["n"] for d in ctx["drafts"] if d["kind"].startswith(pre) and d["status"] in ("已取消", "已作废", "已驳回"))
        man, den = len(asks) + fix_n + can_n, n + len(asks) + fix_n + can_n
        rate = man / den if den else 0
        val = f"人工介入 {man} 次 / 分母 {den}（{rate:.0%}，分母 = 轮次 + 介入）：追问 {len(asks)}、补录 {fix_n}、取消 / 作废 {can_n}"
        if few:
            return _cell("gap", val, n, "样本不足", tid(asks))
        return _cell("gap" if rate > MANUAL_RATE else "ok", val, n,
                     f"人工介入率{'超过' if rate > MANUAL_RATE else '未超过'} {int(MANUAL_RATE * 100)}%（内部目标，未经甲方签认）", tid(asks))
    if dim == "L6":
        if not ctx["reg"]:
            return _cell("gap", "未跑", None, "还没跑过回归评测")
        if not ctx["prev_reg"]:
            return _cell("gap", "没有基线", None, "只有一次回归记录，没有对比基线")
        def _m(run):
            rs = [r for r in run["results"] if agent == "entry" or agent in (r.get("agents") or [])]
            return {r["fn"]: r["ok"] for r in rs}
        cur, prev = _m(ctx["reg"]), _m(ctx["prev_reg"])
        common = sorted(set(cur) & set(prev))
        new_fail = [f for f in common if prev[f] and not cur[f]]
        fixed = [f for f in common if not prev[f] and cur[f]]
        added = sorted(set(cur) - set(prev))
        val = f"对比 {ctx['prev_reg']['run_id']}：新增失败 {len(new_fail)} · 修复 {len(fixed)} · 新增用例 {len(added)}"
        ev = [{"kind": "test", "fn": f, "name": f, "ok": False} for f in new_fail]
        return _cell("gap" if new_fail else "ok", val, len(common),
                     "出现上次通过、这次没过的用例" if new_fail else "与上一次完整回归逐条对比，没有原来通过、现在没过的用例", ev)
    if dim == "L1":
        marks = [t for t in a_turns if t["mark"]]
        parts = [f"Badcase {len(marks)}"]
        if agent in ("doc", "entry"):
            parts.append(f"人工补录 {sum(f['n'] for f in ctx['fixes'])}")
        if agent in ("lead", "entry"):
            parts.append(f"货源标记 {sum(f['n'] for f in ctx['lead_rej'])}")
        if agent in ("recon", "entry"):
            parts.append(f"对账差异处理 {sum(f['n'] for f in ctx['recon_marks'])}")
        return {**_cell("gap", "；".join(parts), None, "流程未建（结构性缺口）：纠正记录在库里，但还没有「业务确认 → 进候选集 / 黄金集」这一步", tid(marks)), "structural": True}
    if dim == "L2":
        return {**_cell("gap", "未签认；无留出集；无 go/no-go 签核人", None,
                        "流程未建（结构性缺口）：黄金数取自甲方原表与实测，没有业务签字确认，也没有正式的上线 go/no-go 签核人；也没有冻结一份只在版本闸门跑的留出集"), "structural": True}
    if dim == "L3":
        st = {p["status"]: p["n"] for p in ctx["props"]}
        val = "建议 " + ("、".join(f"{k} {v}" for k, v in st.items()) or "0")
        return {**_cell("gap", val, None, "流程未建（结构性缺口）：有「建议 → 弹窗 → 同意 → 改动包」，还没有基线与候选同条件对比实验"), "structural": True}
    if dim == "L4":
        r = ctx["reg"]
        if not r:
            return _cell("gap", "从未跑过", None, "定时任务每日 07:10 / 19:10；还没跑过")
        age = time.time() - time.mktime(time.strptime(r["started_at"], "%Y-%m-%d %H:%M:%S"))
        val = f"上次 {r['started_at']}（{r['trigger']}）"
        return _cell("ok" if age <= 26 * 3600 else "gap", val, None, "每日 07:10 / 19:10 自动跑" if age <= 26 * 3600 else "超过一天没跑")
    raise KeyError(dim)


# ---------- 优化方向 ----------

def _f(agent: str, rule: str, sub: str, sev: str, dim: str, cause: str, asset: str, title: str, symptom: str,
       evidence: list, verify: str, layers: list, hint: str, cite_key: tuple) -> dict:
    return {"key": f"{agent}:{rule}:{sub}", "agent": agent, "agent_name": AK[agent]["name"], "rule": rule, "sev": sev,
            "dim": dim, "dim_name": DK[dim]["name"], "cause": cause, "asset": asset, "title": title, "symptom": symptom,
            "evidence": evidence, "verify": verify, "layers": layers, "hint": hint, "cite": _c(*cite_key)}


SEV = {"高": 0, "中": 1, "低": 2}
C23 = ("ch23", "23.1", "选择方向时，先检查 Agent 是缺方法、重复生成相同代码，还是被工具或运行环境阻碍。")
VERIFY = "改后在观测平台重跑回归评测，与改前那次（基线）逐条对比；再用没参与本轮修改的说法 / 轮次抽查；耗时与用量一起比较"


def findings(agent: str, ctx: Optional[dict] = None) -> list[dict]:
    ctx = ctx or _ctx()
    out: list[dict] = []
    a_turns = [t for t in ctx["turns"] if agent == "entry" or t["agent"] == agent]
    tlist = lambda ts: [{"kind": "turn", "turn_id": t["turn_id"], "q": t["question"][:40]} for t in ts[:10]]  # noqa: E731
    if ctx["reg"]:
        res = ctx["reg"]["results"] if agent == "entry" else _tests(ctx, agent)
        for r in res:
            if not r["ok"]:
                out.append(_f(agent, "test", r["fn"], "高", "R1", "没正确使用材料", "规则 / Skill",
                              f"回归用例没过：{r['name'][:30]}", (r.get("err") or "").split("\n")[0][:160],
                              [{"kind": "test", "fn": r["fn"], "name": r["name"], "ok": False}], VERIFY,
                              ["代码", "任务"], f"tests/run_tests.py::{r['fn']} 与它覆盖的模块", C23))
        if agent == "entry":
            unmapped = [r["fn"] for r in ctx["reg"]["results"] if r["fn"] not in TEST_MAP]
            if unmapped:
                out.append(_f("entry", "unmapped", "tests", "低", "R1", "流程问题", "评测归档",
                              f"{len(unmapped)} 条回归用例没归到智能体", "新增的用例没写进观测平台的用例归档表，大盘会少算",
                              [{"kind": "test", "fn": f, "name": f, "ok": True} for f in unmapped], "归档后重跑回归，各对象用例数相加等于总数",
                              ["代码"], "server/obs.py TEST_MAP", C23))
    bad_rule = [r for r in ctx["rule"] if (agent == "entry" or r["agent"] == agent) and not r["ok"]]
    if bad_rule:
        out.append(_f(agent, "route", "rule", "高", "R2", "没理解需求", "规则词表",
                      f"{len(bad_rule)} 句说法规则兜底交错了", "大模型不可用时，这些说法交不到标注的智能体",
                      [{"kind": "say", "say": r["say"], "ok": False, "got": AK.get(r["got"], {}).get("name", "没听懂")} for r in bad_rule],
                      VERIFY, ["代码"], "server/orchestrator.py INTENTS 词表；server/corpus.py", ("ch19", "导语", "Agent 没理解需求，没有找到材料，还是没有正确使用材料？")))
    bad_rp = [r for r in ctx["replay"] if (agent == "entry" or r["agent"] == agent) and not r["ok"]]
    if bad_rp:
        out.append(_f(agent, "route", "replay", "中", "R2", "没理解需求", "规则词表",
                      f"{len(bad_rp)} 句真实问句：大模型交对了，规则兜底接不住",
                      "大模型超时或不可用时，这些用户真说过的话会落到「没听准要办哪件事」",
                      [{"kind": "say", "say": r["say"], "ok": False, "got": AK.get(r["got"], {}).get("name", "没听懂")} for r in bad_rp[:12]],
                      VERIFY + "；关掉大模型（POC_LLM=0）把这些句子再问一遍", ["代码"], "server/orchestrator.py INTENTS 词表与 classify",
                      ("ch19", "19.5", "可以为“功能覆盖”“操作指导”各保留失败例，也保留几条正常例。")))
    if ctx["llm"]:
        bad_llm = [r for r in ctx["llm"]["results"] if (agent == "entry" or r["agent"] == agent) and not r["ok"]]
        if bad_llm:
            out.append(_f(agent, "route", "llm", "中", "R2", "没理解需求", "工具描述 / 提示",
                          f"{len(bad_llm)} 句说法大模型交错了", "大模型按工具说明选错了智能体，或没给出可用结果",
                          [{"kind": "say", "say": r["say"], "ok": False, "got": AK.get(r["got"], {}).get("name", r.get("note") or "没给结果")} for r in bad_llm],
                          VERIFY + "；大模型语料评测要重跑", ["代码"], "server/llm.py TOOLS 工具说明与 SYSTEM 提示",
                          ("ch18", "18.2", "发现工具用错后，可以修改工具描述；……这些修改先成为候选，经过同条件实验和回归，再决定是否采用。")))
    if agent == "entry":
        mism = []
        for a in corpus.AGENTS:
            for g in a["angles"]:
                shown = O.NAMES.get(g["intent"])
                if shown and shown != a["agent"] and (g["intent"], shown, a["agent"]) not in mism:
                    mism.append((g["intent"], shown, a["agent"]))
        if mism:
            out.append(_f("entry", "names", "trace", "低", "P1", "流程问题", "文案口径",
                          f"过程里写的智能体名和语料不一致（{len(mism)} 处）",
                          "；".join(f"语料叫「{c}」，过程写「交给「{s}」」" for _, s, c in mism),
                          [{"kind": "note", "text": f"意图 {i}：过程名「{s}」≠ 语料名「{c}」"} for i, s, c in mism],
                          "改后问一句对应说法，过程里「交给「…」」与能问什么页的智能体名一致；回归全过", ["代码"],
                          "server/orchestrator.py NAMES", ("ch19", "19.3", "需要确认主 Agent 交给子 Agent 的目标，以及它实际收到的返回，不能只看子 Agent 是否结束。")))
    rd = [t for t in a_turns if t["retry"] or t["degrade"]]
    if rd:
        out.append(_f(agent, "contract", "degrade", "高", "P2", "没正确使用材料", "Harness",
                      f"{len(rd)} 轮没一次过结果包校验", "结果包第 1 次不合格，触发重试或降级展示",
                      tlist(rd), VERIFY, ["代码", "设计"], "server/contract.py 校验规则与对应子模块出块",
                      ("ch6", "§6.6.2", "Evaluation 也可能发现某类 Verifier 过松或过严。")))
    need = [t for t in a_turns if t["missing"]]
    if need and agent != "entry":
        miss = Counter(m for t in need for m in t["missing"])
        out.append(_f(agent, "trace", "gap", "中", "P1", "流程问题", "Harness",
                      f"{len(need)} 轮过程缺段", "按轮次类型缺了：" + "、".join(f"{k} {v} 轮" for k, v in miss.items()) + "；出问题时没法沿过程查",
                      [{"kind": "turn", "turn_id": t["turn_id"], "q": f"{t['question'][:30]}（{t['kind']}）"} for t in need[:10]], VERIFY, ["代码"], "server/orchestrator.py 与对应子模块的 trace 写法",
                      ("ch13", "§13.1.1", "使观测平台能够还原 AI 任务的执行过程并解释异常结果。")))
    fs = Counter(s for t in a_turns for s in t["failed"] if s != "降级展示")
    for step, cnt in fs.most_common(3):
        ts = [t for t in a_turns if step in t["failed"]]
        out.append(_f(agent, "step", step, "中", "P1", "没找到材料" if "读" in step or "取" in step else "没正确使用材料", "工具 / Skill",
                      f"「{step}」这一步失败 {cnt} 次", "轨迹里这一步标了不对，先看是没取到材料还是用错了材料",
                      tlist(ts), VERIFY, ["代码"], f"产生「{step}」这一步的子模块",
                      ("ch19", "19.4", "材料不足时先记录待确认，避免把采集问题直接变成 Agent 的 Badcase。")))
    n = len(a_turns)
    asks = [t for t in a_turns if t["ask"]]
    if agent != "entry" and n >= MIN_N and len(asks) / n > ASK_RATE:
        out.append(_f(agent, "ask", "rate", "中", "P3", "没理解需求", "Skill（追问策略 / 默认值）",
                      f"追问率 {len(asks) / n:.0%}", f"{n} 轮里 {len(asks)} 轮需要再问用户，看缺的是不是总是同一个条件",
                      tlist(asks), VERIFY, ["设计", "代码"], "对应子模块的补问缺项规则",
                      ("ch23", "23.1", "经常漏掉前置检查、测试或结果确认 → 补充或修改 Skill")))
    if n >= MIN_N:
        p95 = _pct([t["ms"] for t in a_turns], 0.95)
        if p95 and p95 > P95_MS:
            slow = sorted(a_turns, key=lambda t: -t["ms"])
            out.append(_f(agent, "slow", "p95", "中", "C1", "工具问题", "工具 / Harness",
                          f"P95 耗时 {p95} 毫秒", f"超过内部目标 {P95_MS} 毫秒；先看多出来的是哪一步",
                          tlist(slow), VERIFY, ["代码"], "最慢几轮的过程步骤",
                          ("ch19", "19.4", "耗时或 Tokens 偏高，先找多出来的工作。")))
    if agent in ("doc", "entry") and ctx["fixes"]:
        out.append(_f("doc" if agent == "doc" else "entry", "fix", "fields", "中", "L1", "没找到材料", "工具（识别）",
                      f"人工补录 {sum(f['n'] for f in ctx['fixes'])} 处", "识别看不清、要人手填的字段；先确认是图本身不清（材料问题）还是识别没读准",
                      [{"kind": "note", "text": f"{f['field']}（{f['reason'] or '未写原因'}）× {f['n']}"} for f in ctx["fixes"]],
                      "改识别后用同一批原图重跑，补录字段减少；原来能认的不变", ["代码"], "server/adapters/recognizer.py、ocr.py",
                      ("ch19", "19.4", "材料不足时先记录待确认，避免把采集问题直接变成 Agent 的 Badcase。")))
    if agent in ("lead", "entry"):
        rej = [r for r in ctx["lead_rej"] if r["mark"] != "跟进"]
        if rej:
            out.append(_f("lead" if agent == "lead" else "entry", "lead", "reject", "中", "L1", "没正确使用材料", "规则（监测范围）",
                          f"货源被标「不跟」{sum(r['n'] for r in rej)} 条", "看不跟的理由是不是集中在某类（不在范围、已截止、重复）",
                          [{"kind": "note", "text": f"{r['mark']}：{r['reason'] or '未写理由'} × {r['n']}"} for r in rej],
                          "改监测范围后重跑采集用例，误报减少、原有命中不丢", ["需求", "代码"], "server/modules/market.py 关注词与范围",
                          ("ch19", "19.5", "可以为“功能覆盖”“操作指导”各保留失败例，也保留几条正常例。")))
    if agent in ("recon", "entry") and ctx["recon_marks"]:
        out.append(_f("recon" if agent == "recon" else "entry", "recon", "marks", "低", "L1", "流程问题", "需求口径",
                      f"对账差异人工处理 {sum(r['n'] for r in ctx['recon_marks'])} 条", "看人工最常怎么处理同一类差异，能否沉淀成口径规则",
                      [{"kind": "note", "text": f"{r['action']} × {r['n']}"} for r in ctx["recon_marks"]],
                      "口径写进需求后重跑对账用例，计数 18 / 17 / 3 / 3 / 29 只在口径变化处变", ["需求"], "SRS 对账口径章节",
                      ("ch23", "23.5", "SQL 模板保留去重、计数和分组逻辑，把应用、时间范围等现场值改成参数。")))
    if agent in WRITE_AGENTS:
        pre = agent + "."
        tot = sum(d["n"] for d in ctx["drafts"] if d["kind"].startswith(pre))
        can = sum(d["n"] for d in ctx["drafts"] if d["kind"].startswith(pre) and d["status"] in ("已取消", "已作废", "已驳回"))
        if tot >= MIN_N and can / tot >= CANCEL_RATE:
            out.append(_f(agent, "draft", "cancel", "中", "G2", "流程问题", "Workflow（确认卡）",
                          f"写操作被取消 / 作废 {can}/{tot}", "确认卡给人看的内容可能不够判断，或草稿生成太早",
                          [], VERIFY, ["设计"], "对应确认卡与草稿生成时机", C23))
    marks = [t for t in a_turns if t["mark"]]
    by = Counter(t["mark"]["cause"] for t in marks)
    asset_of = {"没理解需求": ("规则词表 / 工具描述", ["代码"]), "没找到材料": ("工具 / 数据接入", ["代码"]),
                "没正确使用材料": ("Skill / 规则", ["设计", "代码"]), "工具问题": ("工具", ["代码"]),
                "流程问题": ("Workflow / Harness", ["设计", "代码"]), "材料不足待确认": ("先补材料，不改智能体", ["任务"])}
    for cause, cnt in by.most_common():
        ts = [t for t in marks if t["mark"]["cause"] == cause]
        asset, layers = asset_of[cause]
        out.append(_f(agent, "badcase", cause, "低" if cause == "材料不足待确认" else "高", "L1", cause, asset,
                      f"评测员标了 {cnt} 条 Badcase：{cause}", "；".join(f"#{t['turn_id']} 期望：{t['mark']['expect'][:120]}" for t in ts[:3]),
                      tlist(ts), VERIFY + "；这些 Badcase 补齐期望后进回归", layers, "按轨迹定位到具体步骤",
                      ("ch23", "23.6", "面对已确认的 Badcase（坏例 / 失败案例），先写清楚“应该在哪一步采取什么行动”。")))
    if agent != "entry" and n < MIN_N:
        out.append(_f(agent, "sample", "few", "低", "C1", "材料不足待确认", "样本",
                      f"真实轮次只有 {n} 轮", f"少于 {MIN_N} 轮，过程、耗时、追问这些指标还不能下结论；先让业务岗用自己的话多问几轮",
                      tlist(a_turns), "样本到 5 轮以上后再看本页指标", ["任务"], "安排业务岗试用",
                      ("an_eval", "任务从哪来", "避免只测「快乐路径」。保持生产脏乱度与比例。")))
    out.append(_f(agent, "golden", "sign", "高", "L2", "流程问题", "需求口径",
                  "黄金数未经业务签认，没有留出集", "回归全过只说明「和我们定的数一致」，不等于甲方认可；也没有一份不拿来调的题",
                  [], "甲方签认后把签认版本号写进需求；另冻结一批题只在版本闸门跑", ["需求", "任务"], "working-baseline 验收章节",
                  ("an_fde", "第二阶段 05", "建设前与签字方书面约定。质量目标可先作起点，真实实验后再调；生产测试前锁定。")))
    if agent == "entry":
        out.append(_f("entry", "govern", "gono", "中", "L2", "流程问题", "需求口径",
                      "没有正式的上线 go/no-go 签核人", "现在没有指定业务赞助人与治理干系人签字，上线与否只能凭口头判断",
                      [], "指定签核人后写进需求；上线前按标准记录 go/no-go 与证据并签核", ["需求", "任务"], "working-baseline 验收与上线章节",
                      ("an_fde", "第四阶段 11", "此时决策应接近「机械」：标准已在第二阶段约定，证据已在第三阶段收集。记录 go/no-go 与证据，完成业务赞助人及治理干系人签核。")))
    out.sort(key=lambda f: (SEV[f["sev"]], f["dim"]))
    return out


# ---------- 视图 ----------

def metrics(agent: str, ctx: dict) -> list[dict]:
    a_turns = [t for t in ctx["turns"] if agent == "entry" or t["agent"] == agent]
    n = len(a_turns)
    few = " · 样本不足" if n < MIN_N else ""
    reg = _tests(ctx, agent) if agent != "entry" else (ctx["reg"]["results"] if ctx["reg"] else [])
    rule = [r for r in ctx["rule"] if agent == "entry" or r["agent"] == agent]
    chk = [t for t in a_turns if t["check"]]
    ms = [t["ms"] for t in a_turns]
    toks = [t["tok"] for t in a_turns]
    out = [
        {"label": "回归用例", "value": f"{sum(1 for r in reg if r['ok'])}/{len(reg)}" if ctx["reg"] else "未跑", "n": len(reg), "dim": "R1"},
        {"label": "语料路由（规则）", "value": f"{sum(1 for r in rule if r['ok'])}/{len(rule)}", "n": len(rule), "dim": "R2"},
    ]
    rp = [r for r in ctx["replay"] if agent == "entry" or r["agent"] == agent]
    out.append({"label": "真实问句规则兜底", "value": f"{sum(1 for r in rp if r['ok'])}/{len(rp)}" if rp else "无", "n": len(rp), "dim": "R2"})
    if ctx["llm"]:
        lr = [r for r in ctx["llm"]["results"] if agent == "entry" or r["agent"] == agent]
        out.append({"label": "语料路由（大模型）", "value": f"{sum(1 for r in lr if r['ok'])}/{len(lr)}", "n": len(lr), "dim": "R2"})
    else:
        out.append({"label": "语料路由（大模型）", "value": "未跑", "n": 0, "dim": "R2"})
    out += [
        {"label": "真实轮次", "value": str(n), "n": n, "dim": "P1", "note": few.strip(" ·")},
        {"label": "第 1 次过校验", "value": f"{sum(1 for t in chk if t['first_pass'])}/{len(chk)}", "n": len(chk), "dim": "P2"},
        {"label": "追问率", "value": f"{sum(1 for t in a_turns if t['ask']) / n:.0%}" if n else "—", "n": n, "dim": "P3"},
        {"label": "耗时 P50 / P95", "value": f"{_pct(ms, .5) or '—'} / {_pct(ms, .95) or '—'} ms", "n": n, "dim": "C1"},
        {"label": "平均用量", "value": f"{round(sum(toks) / n) if n else 0} tok", "n": n, "dim": "C2"},
        {"label": "越权拦截（真实）", "value": str(sum(1 for t in a_turns if t["denied"])), "n": n, "dim": "G1"},
        {"label": "Badcase", "value": str(sum(1 for t in a_turns if t["mark"])), "n": n, "dim": "L1"},
    ]
    return out


def overview(agent: str) -> dict:
    if agent not in AK:
        raise writes.Denied("没有这个评测对象")
    ctx = _ctx()
    cells = [{"dim": d["id"], **cell(d["id"], agent, ctx)} for d in DIMS]
    cnt = Counter(c["status"] for c in cells)
    fs = findings(agent, ctx)
    pending = db.one("SELECT COUNT(*) AS n FROM obs_proposals WHERE status='待审' AND agent=?", (agent,))["n"]
    reg = ctx["reg"]
    return {"agent": AK[agent], "agents": AGENTS, "dims": DIMS, "layers": [{"name": l, "q": q, "cite": c} for l, q, c in LAYERS],
            "cells": cells, "count": dict(cnt), "metrics": metrics(agent, ctx), "findings": fs[:3], "findings_n": len(fs),
            "pending": pending, "reg_at": reg["started_at"] if reg else None,
            "llm_at": ctx["llm"]["started_at"] if ctx["llm"] else None, "llm_on": llm.enabled(),
            "running": _state["running"], "min_n": MIN_N}


def coverage() -> dict:
    ctx = _ctx()
    rows = []
    for d in DIMS:
        rows.append({"dim": d, "cells": {a["key"]: cell(d["id"], a["key"], ctx) for a in AGENTS}})
    tot = Counter(c["status"] for r in rows for c in r["cells"].values())
    return {"agents": AGENTS, "rows": rows, "layers": [{"name": l, "q": q, "cite": c} for l, q, c in LAYERS], "count": dict(tot)}


def turns_view(agent: str, f: str = "") -> dict:
    ts = [t for t in _turns() if agent == "entry" or t["agent"] == agent]
    keep = {"fail": lambda t: t["failed"] or t["denied"], "ask": lambda t: t["ask"], "slow": lambda t: t["ms"] > P95_MS,
            "tok": lambda t: t["tok"] > 600, "mark": lambda t: bool(t["mark"])}
    if f in keep:
        ts = [t for t in ts if keep[f](t)]
    rows = [{k: t[k] for k in ("turn_id", "task_id", "seq", "user_id", "question", "agent", "ms", "tok", "ask", "first_pass",
                               "degrade", "denied", "failed", "mark", "created_at")} for t in ts[:120]]
    for r in rows:
        r["agent_name"] = AK[r["agent"]]["name"]
    return {"rows": rows, "total": len(ts), "causes": CAUSES}


def turn_detail(turn_id: int) -> dict:
    t = next((t for t in _turns() if t["turn_id"] == turn_id), None)
    if not t:
        raise writes.Denied("没有这一轮")
    t["agent_name"] = AK[t["agent"]]["name"]
    return t


# ---------- 写：标注、评测、建议 ----------

def mark(uid: str, turn_id: int, cause: str, expect: str) -> dict:
    if cause not in CAUSES:
        raise writes.Denied("请选归因")
    if not (expect or "").strip():
        raise writes.Denied("请写期望行为：应该在哪一步做什么")
    t = turn_detail(turn_id)
    db.x("INSERT OR REPLACE INTO obs_marks VALUES(?,?,?,?,?,?)", (turn_id, t["agent"], cause, expect.strip(), uid, db.now()))
    db.audit(uid, "obs.mark", str(turn_id), t["task_id"], {"cause": cause, "expect": expect.strip()})
    return {"ok": True}


def unmark(uid: str, turn_id: int) -> dict:
    db.x("DELETE FROM obs_marks WHERE turn_id=?", (turn_id,))
    db.audit(uid, "obs.unmark", str(turn_id))
    return {"ok": True}


def run_regress(uid: str = "system", trigger: str = "手动", only: Optional[list] = None) -> dict:
    if not _run_lock.acquire(blocking=False):
        return {"ok": False, "msg": f"「{_state['running']}」正在跑，稍后再试"}
    _state["running"] = "回归评测"
    rid = db.next_id("EV")
    t0 = time.time()
    started = db.now()
    try:
        with tempfile.TemporaryDirectory(prefix="xinggang_obs_") as td:
            out = os.path.join(td, "r.json")
            cmd = [sys.executable, str(ROOT / "tests" / "run_tests.py"), "--json", out] + (["--only", ",".join(only)] if only else [])
            p = subprocess.run(cmd, cwd=str(ROOT), env=dict(os.environ, POC_LLM="0", POC_OFFLINE="1"), capture_output=True, text=True, timeout=900)
            if not os.path.exists(out):
                raise RuntimeError((p.stderr or p.stdout)[-400:])
            with open(out, encoding="utf-8") as fh:
                res = json.load(fh)
        for r in res:
            r["agents"], r["dims"] = TEST_MAP.get(r["fn"], ([], []))
        rule = corpus_rule()
        by = {a["key"]: [0, 0] for a in AGENTS}
        for r in res:
            for a in r["agents"] or ["entry"]:
                by[a][1] += 1
                by[a][0] += int(r["ok"])
        summary = {"total": len(res), "ok": sum(1 for r in res if r["ok"]), "by_agent": by,
                   "corpus": {"total": len(rule), "ok": sum(1 for r in rule if r["ok"])}, "partial": bool(only)}
        status = "完成" if not only else "部分"
        db.x("INSERT INTO obs_runs VALUES(?,?,?,?,?,?,?,?,?)",
             (rid, "regress", trigger, uid, started, round(time.time() - t0, 1), status,
              json.dumps(summary, ensure_ascii=False), json.dumps(res, ensure_ascii=False)))
        db.audit(uid, "obs.run", rid, "", {"kind": "regress", "trigger": trigger, "ok": summary["ok"], "total": summary["total"]})
        return {"ok": True, "run_id": rid, "summary": summary}
    except Exception as e:  # noqa: BLE001
        db.x("INSERT INTO obs_runs VALUES(?,?,?,?,?,?,?,?,?)",
             (rid, "regress", trigger, uid, started, round(time.time() - t0, 1), "失败", json.dumps({"msg": str(e)[:300]}, ensure_ascii=False), "[]"))
        return {"ok": False, "run_id": rid, "msg": str(e)[:300]}
    finally:
        _state["running"] = None
        _run_lock.release()


def run_llm(uid: str) -> dict:
    if not llm.enabled():
        return {"ok": False, "msg": "大模型未启用，没法跑大模型语料评测"}
    if not _run_lock.acquire(blocking=False):
        return {"ok": False, "msg": f"「{_state['running']}」正在跑，稍后再试"}
    _state["running"] = "大模型语料评测"
    rid = db.next_id("EV")
    t0 = time.time()
    started = db.now()
    try:
        res = []
        for a in corpus.AGENTS:
            want = NAME2AGENT.get(a["agent"])
            for g in a["angles"]:
                for s in g["says"]:
                    s0 = time.perf_counter()
                    r = llm.route(s, [])
                    got = INTENT2AGENT.get(r["tool"]) if r else None
                    res.append({"agent": want, "say": s, "intent": g["intent"], "got_intent": r["tool"] if r else None,
                                "got": got, "ok": got == want, "tok": r["tokens"] if r else 0,
                                "ms": int((time.perf_counter() - s0) * 1000), "note": "" if r else "没给出可用结果"})
        summary = {"total": len(res), "ok": sum(1 for r in res if r["ok"]), "tok": sum(r["tok"] for r in res),
                   "p95_ms": _pct([r["ms"] for r in res], .95)}
        db.x("INSERT INTO obs_runs VALUES(?,?,?,?,?,?,?,?,?)",
             (rid, "llm", "手动", uid, started, round(time.time() - t0, 1), "完成",
              json.dumps(summary, ensure_ascii=False), json.dumps(res, ensure_ascii=False)))
        db.audit(uid, "obs.run", rid, "", {"kind": "llm", "ok": summary["ok"], "total": summary["total"], "tok": summary["tok"]})
        return {"ok": True, "run_id": rid, "summary": summary}
    finally:
        _state["running"] = None
        _run_lock.release()


def start_run(uid: str, kind: str) -> dict:
    if _state["running"]:
        return {"ok": False, "msg": f"「{_state['running']}」正在跑，稍后再试"}
    if kind == "llm" and not llm.enabled():
        return {"ok": False, "msg": "大模型未启用，没法跑大模型语料评测"}
    fn = run_llm if kind == "llm" else (lambda u: run_regress(u, "手动"))
    threading.Thread(target=fn, args=(uid,), daemon=True, name=f"obs-{kind}").start()
    return {"ok": True, "msg": "已开始，跑完自动刷新"}


def runs() -> dict:
    rows = db.q("SELECT run_id, kind, trigger, by_user, started_at, seconds, status, summary FROM obs_runs ORDER BY started_at DESC, rowid DESC LIMIT 40")
    for r in rows:
        r["summary"] = json.loads(r["summary"] or "{}")
    return {"rows": rows, "running": _state["running"], "agents": AGENTS}


def run_detail(rid: str) -> dict:
    r = db.one("SELECT * FROM obs_runs WHERE run_id=?", (rid,))
    if not r:
        raise writes.Denied("没有这次评测")
    r["summary"] = json.loads(r["summary"] or "{}")
    r["results"] = json.loads(r["results"] or "[]")
    for x in r["results"]:
        if "dims" in x:
            x["agent_names"] = [AK[a]["name"] for a in x.get("agents") or []]
        else:
            x["agent_name"] = AK.get(x.get("agent"), {}).get("name", "")
            x["got_name"] = AK.get(x.get("got"), {}).get("name", x.get("note") or "没听懂")
    return r


FOUR = ["目标问题是否改善", "原有任务是否退化", "额外代价是否可接受", "目标 Agent 是否实际使用了被验证的内容"]
KEEP = ["黄金数 56.95 / 74.90 / 49.25 / 22.35 / 27.59 与对账计数 18 / 17 / 3 / 3 / 29 不变",
        "演示服务器的端口、路径、账号、密码不变", "不改 platform-p0 原型与 8787",
        "改界面或业务口径仍按需求 → 设计 → 任务 → Plan → 放行票的顺序"]


def propose(uid: str, fkey: str) -> dict:
    agent = fkey.split(":", 1)[0]
    if agent not in AK:
        raise writes.Denied("候选不存在")
    f = next((x for x in findings(agent) if x["key"] == fkey), None)
    if not f:
        raise writes.Denied("这条候选已经不在了（数据变了），请刷新")
    old = db.one("SELECT pid FROM obs_proposals WHERE fkey=? AND status='待审'", (fkey,))
    if old:
        return proposal(old["pid"])
    body = {"finding": f, "layers": f["layers"], "asset": f["asset"], "hint": f["hint"], "keep": KEEP, "verify": f["verify"], "four": FOUR}
    pid = db.next_id("OP")
    db.x("INSERT INTO obs_proposals(pid, agent, fkey, title, body, status, by_user, created_at) VALUES(?,?,?,?,?,?,?,?)",
         (pid, agent, fkey, f["title"], json.dumps(body, ensure_ascii=False), "待审", uid, db.now()))
    db.audit(uid, "obs.propose", pid, "", {"fkey": fkey, "title": f["title"]})
    return proposal(pid)


def proposal(pid: str) -> dict:
    p = db.one("SELECT * FROM obs_proposals WHERE pid=?", (pid,))
    if not p:
        raise writes.Denied("没有这条建议")
    p["body"] = json.loads(p["body"])
    p["agent_name"] = AK[p["agent"]]["name"]
    return p


def proposals(agent: Optional[str] = None) -> list[dict]:
    rows = db.q("SELECT pid FROM obs_proposals" + (" WHERE agent=?" if agent and agent != "entry" else "")
                + " ORDER BY created_at DESC, rowid DESC LIMIT 60", (agent,) if agent and agent != "entry" else ())
    return [proposal(r["pid"]) for r in rows]


def _packet(p: dict) -> str:
    f = p["body"]["finding"]
    ev = "\n".join(f"- {e.get('name') or e.get('say') or e.get('q') or e.get('text')}" + (f"（第 {e['turn_id']} 轮）" if e.get("turn_id") else "")
                   for e in f["evidence"]) or "- （见现象）"
    return f"""# 改动包 {p['pid']} · {p['agent_name']} · {f['title']}

> 由开发评测观测平台生成；{p['decided_by']} 于 {p['decided_at']} 同意。只是给开发的说明，没有自动改任何文件。

## 现象
{f['symptom']}

## 证据
{ev}

## 归因与改法
- 归因：{f['cause']}（维度 {f['dim']} {f['dim_name']}）
- 建议改哪类：{f['asset']}
- 涉及层：{'、'.join(f['layers'])}
- 从哪里看起：{f['hint']}
- 依据：{f['cite']['label']}「{f['cite']['quote']}」{f['cite']['url']}

## 不改什么
""" + "\n".join(f"- {k}" for k in p["body"]["keep"]) + f"""

## 怎么验证
{f['verify']}
- 命令：`python3 tests/run_tests.py`（全过）；观测平台「跑回归评测」与改前那次逐条对比

## 采用前确认四件事（第 23 章 23.7）
""" + "\n".join(f"- [ ] {k}" for k in p["body"]["four"]) + (f"\n\n## 审批意见\n{p['opinion']}\n" if p.get("opinion") else "\n")


def decide(uid: str, pid: str, ok: bool, opinion: str = "") -> dict:
    if "obs.approve" not in writes.user(uid)["perms"]:
        raise writes.Denied("只有有审批权的人（系统管理员）能同意或驳回改动建议")
    p = proposal(pid)
    if p["status"] != "待审":
        raise writes.Denied(f"这条建议已经{p['status']}")
    if not ok and not (opinion or "").strip():
        raise writes.Denied("驳回要写理由")
    now = db.now()
    if ok:
        PACKETS.mkdir(parents=True, exist_ok=True)
        path = PACKETS / f"{pid}.md"
        p.update(decided_by=writes.user(uid)["name"], decided_at=now, opinion=(opinion or "").strip())
        path.write_text(_packet(p), encoding="utf-8")
        db.x("UPDATE obs_proposals SET status='已同意', decided_by=?, decided_at=?, opinion=?, packet=? WHERE pid=?",
             (uid, now, (opinion or "").strip(), str(path), pid))
        db.audit(uid, "obs.approve", pid, "", {"packet": str(path)})
    else:
        db.x("UPDATE obs_proposals SET status='已驳回', decided_by=?, decided_at=?, opinion=? WHERE pid=?", (uid, now, opinion.strip(), pid))
        db.audit(uid, "obs.reject", pid, "", {"opinion": opinion.strip()})
    return proposal(pid)
