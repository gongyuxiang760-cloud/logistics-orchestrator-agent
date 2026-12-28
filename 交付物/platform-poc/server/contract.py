"""统一结果包与服务端校验（SRS V2.5 PLAT-004）。"""
from __future__ import annotations

import json
from decimal import Decimal
from typing import Any, Callable, Optional

from . import db
from .engine.rules import TIERS

BLOCKS = {"conclusion", "kpis", "table", "kv", "bars", "pair_review", "chips", "note", "fold", "form", "links"}
LEVELS = {"本岗确认", "他人确认", "申请 + 审批", "仅留痕"}
REQUIRED = ("module", "conclusion", "data", "basis", "status", "blocks", "actions")


def envelope(module: str, conclusion: str, blocks: list[dict], *, data: Optional[dict] = None,
             basis: Optional[dict] = None, status: Optional[dict] = None, actions: Optional[list] = None,
             money: Optional[list] = None, conditions: Optional[dict] = None) -> dict:
    return {
        "module": module, "conclusion": conclusion,
        "blocks": [{"type": "conclusion", "text": conclusion}] + blocks,
        "data": data or {}, "basis": basis or {}, "status": status or {},
        "actions": actions or [], "money": money or [], "conditions": conditions,
    }


def _dec(v: Any) -> Optional[Decimal]:
    try:
        return Decimal(str(v))
    except Exception:
        return None


def validate(env: dict) -> list[str]:
    errs = []
    for k in REQUIRED:
        if k not in env:
            errs.append(f"缺字段 {k}")
    if errs:
        return errs
    blocks = env["blocks"]
    if not blocks or blocks[0].get("type") != "conclusion" or not blocks[0].get("text"):
        errs.append("首块不是业务结论")

    def walk(bs):
        for b in bs:
            if b.get("type") not in BLOCKS:
                errs.append(f"展示块 {b.get('type')} 不在白名单")
            if b.get("type") == "fold":
                walk(b.get("blocks", []))
    walk(blocks)

    for m in env.get("money", []):
        snap = db.one("SELECT result FROM calc_snapshots WHERE snap_id=?", (m.get("snapshot"),))
        if not snap:
            errs.append(f"金额 {m.get('field')} 未引用快照")
            continue
        val = json.loads(snap["result"]).get(m["field"])
        if _dec(val) is None or _dec(val) != _dec(m.get("value")):
            errs.append(f"金额 {m.get('field')} 与快照 {m.get('snapshot')} 不一致")
    tiers = env["status"].get("tiers")
    if tiers is not None:
        bad = [k for k in tiers if k not in TIERS]
        if bad:
            errs.append("档位取值不合法：" + "、".join(bad))
    for a in env["actions"]:
        if not a.get("draft_id"):
            errs.append("待办动作缺草稿编号")
        if a.get("level") not in LEVELS:
            errs.append("待办动作确认级别不合法")
    return errs


def degrade(env: Optional[dict], errs: list[str]) -> dict:
    """降级：数据能用则出表格 + 提示；否则只出文字。降级时不出确认卡、不展示未经快照核对的金额。"""
    table = (env or {}).get("data", {}).get("table") if isinstance(env, dict) else None
    money_bad = any("金额" in e for e in errs)
    if table and not money_bad:
        blocks = [{"type": "note", "tone": "warn", "text": "结论未能生成，以下为明细。"},
                  {"type": "table", "title": "明细", **table}]
    else:
        blocks = [{"type": "note", "tone": "warn",
                   "text": "这次没能生成可靠的结果，已记录。可以点重试，或转人工处理。"},
                  {"type": "chips", "items": [{"label": "重试", "retry": True}]}]
    return {
        "module": (env or {}).get("module", "unknown"), "conclusion": "结论未能生成",
        "blocks": [{"type": "conclusion", "text": "结论未能生成", "tone": "warn"}] + blocks,
        "data": {}, "basis": (env or {}).get("basis", {}), "status": {"degraded": True},
        "actions": [], "money": [], "conditions": None,
    }


def run_checked(task_id: str, user: str, produce: Callable[[], dict], trace: list) -> dict:
    """生成 → 校验 → 不过则同任务重跑一次 → 仍不过降级。"""
    env, errs = None, []
    for attempt in (1, 2):
        try:
            env = produce()
            errs = validate(env)
        except Exception as e:  # 子模块异常也按校验失败处理
            env, errs = None, [f"子模块异常：{e}"]
        if errs:
            detail = f"第 {attempt} 次不通过：" + "；".join(errs[:3])
        else:
            kinds = sorted({b.get("type") for b in env["blocks"][1:]})
            detail = (f"第 {attempt} 次通过：{len(env['blocks']) - 1} 个展示块（{'、'.join(kinds)}）"
                      + (f"，{len(env['actions'])} 个待确认写操作" if env["actions"] else "，没有写操作"))
        trace.append({"step": "校验结果包", "detail": detail, "ok": not errs})
        if not errs:
            return env
        db.audit(user, "contract.retry" if attempt == 1 else "contract.degrade", task_id, task_id, {"errors": errs})
    trace.append({"step": "降级展示", "detail": "重试后仍不通过，改为明细或文字", "ok": False})
    return degrade(env, errs)
