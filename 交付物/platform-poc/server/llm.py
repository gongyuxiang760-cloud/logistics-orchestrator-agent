"""大模型对话层（POC-35 · DD-POC-34）：只做「听懂这句话要办哪件事、带什么条件」和一句话回应。

金额、重量、档位、差异一律由规则与引擎计算；大模型的回应里出现结果包以外的数字即丢弃。
大模型不可用（无密钥、超时、返回不合格）时返回 None，由编排器退回规则识别。
密钥只从环境变量或过程文件 .env 读取，不写入日志与结果。
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path
from typing import Optional

from . import db

ENV_FILE = db.ROOT.parent.parent / "过程文件" / ".env"
LABEL = "大模型理解意图（DeepSeek）"
TOOLS = {
    "doc": "看回单 / 磅单录入情况：某批回单识别结果、哪些要复核、为什么要复核、写没写进运输系统（args: batch 可选）",
    "doc.import": "导入微信群导出的单据（收件夹里的图片）并识别录入",
    "doc.audit": "回单抽检与审核周报",
    "recon": "对账 / 报账：承运商对账表与台账比对、差异处理、电子凭证（司机确认 / 附件 / 群截图转凭证 / 缺失补登记 / 作废）、结算材料、运输系统应付账单状态",
    "dispatch": "派车开单：把开单群里的车排进运输系统",
    "vehicle": "车辆档案管理（缺件、证照与年审到期、资料入档、迎检、回写要审批）与车辆运行与维保（一期 · 维保：维保资料到位待甲方下月提供、工单结构事实校验、绕车检查辅助初标；智能体检核与运行数据列二期）",
    "calc": "一趟货的保本价 / 至少收多少运价（需要起点终点、货物、吨数、回程）",
    "query": "经营问数（指标注册制）：可研四组合利润、本期对账概览、回单批次、车队建档进度、自有车队运行（模拟）、维保数据到位、指标口径表；财务 / 单车毛利 / 出勤率等未授权指标拒答 + 待核清单",
    "match": "车货匹配：一批货（线路、总量、工期）自有车接不接得住、缺口多少、走法怎么选（空返 / 接回程货 / 等货）、缺口拆给哪几家承运商、每圈补几次电、向承运商委派",
    "lead": "近期新货源、商机、招标拍卖",
    "policy": "政策变化、补贴、规划文件",
    "help": "问能做什么、怎么用、某个流程怎么走",
    "chat": "其他闲聊或不在上面范围的事",
}
SYSTEM = (
    "你是华南星联交通星港物流「星港物流 Agent」的意图路由。用户是物流公司的回单员、对账人、调度员、经营人员。"
    "根据用户这句话（和最近几轮对话）判断要调用哪个工具，只输出 JSON："
    "{\"why\":你的判断理由,\"tool\":工具名,\"args\":{},\"reply\":一句中文回应}。"
    "工具：" + "；".join(f"{k}={v}" for k, v in TOOLS.items()) + "。"
    "规则：why 用一两句话说清你从这句话里抓到了什么、为什么选这个工具而不是相近的工具，不超过 80 字；"
    "reply 不超过 40 字；why 和 reply 都不得包含任何数字（数字只能由系统计算后展示）；不编造结论；"
    "用户追问上一轮结果（如「刚才那趟为什么要复核」）时，沿用上一轮的工具；"
    "args 只允许 batch（回单批次编号，如 RB-20261224-0001，从对话里原样取）。"
)


def _key() -> tuple[Optional[str], str, str]:
    key = os.environ.get("DEEPSEEK_API_KEY")
    model = os.environ.get("DEEPSEEK_MODEL")
    base = os.environ.get("DEEPSEEK_BASE_URL")
    if (not key or not model) and ENV_FILE.exists():
        for line in ENV_FILE.read_text("utf-8").splitlines():
            m = re.match(r"\s*([A-Z_]+)\s*=\s*(.*)\s*$", line)
            if not m:
                continue
            k, v = m.group(1), m.group(2).strip().strip('"').strip("'")
            if k == "DEEPSEEK_API_KEY" and not key:
                key = v
            elif k == "DEEPSEEK_MODEL" and not model:
                model = v
            elif k == "DEEPSEEK_BASE_URL" and not base:
                base = v
    return key, model or "deepseek-chat", (base or "https://api.deepseek.com").rstrip("/")


def enabled() -> bool:
    return os.environ.get("POC_LLM", "1") != "0" and bool(_key()[0])


def _guard(reply: str, allowed: str, limit: int = 60) -> str:
    """数字闸：回应里出现用户原话与上下文之外的数字 → 丢弃回应。"""
    nums = re.findall(r"\d+(?:\.\d+)?", reply or "")
    if any(n not in allowed for n in nums):
        return ""
    return (reply or "").strip()[:limit]


def route(text: str, history: list[dict]) -> Optional[dict]:
    if not enabled():
        return None
    key, model, base = _key()
    msgs = [{"role": "system", "content": SYSTEM}]
    for h in history[-3:]:
        msgs.append({"role": "user", "content": h["q"]})
        msgs.append({"role": "assistant", "content": json.dumps({"tool": h["tool"], "conclusion": h["c"][:120]}, ensure_ascii=False)})
    msgs.append({"role": "user", "content": text})
    body = json.dumps({"model": model, "messages": msgs, "temperature": 0, "max_tokens": 300,
                       "response_format": {"type": "json_object"}}).encode()
    req = urllib.request.Request(f"{base}/chat/completions", data=body,
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read())
        out = json.loads(data["choices"][0]["message"]["content"])
    except Exception:  # noqa: BLE001
        return None
    tool = out.get("tool")
    if tool not in TOOLS:
        return None
    args = out.get("args") if isinstance(out.get("args"), dict) else {}
    args = {k: v for k, v in args.items() if k == "batch" and isinstance(v, str) and re.fullmatch(r"RB-\d{8}-\d{4}|B-\d{8}", v)}
    ctx_text = text + " ".join(h["q"] + h["c"] for h in history[-3:])
    return {"tool": tool, "args": args, "reply": _guard(out.get("reply", ""), ctx_text),
            "why": _guard(str(out.get("why") or ""), ctx_text, 100), "model": model,
            "tokens": int((data.get("usage") or {}).get("total_tokens") or 0)}
