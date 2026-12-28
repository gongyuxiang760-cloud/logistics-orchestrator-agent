"""子模块共用：配置、可确认线、问答卡、草稿去重。子模块之间不互相调用。"""
from __future__ import annotations

from typing import Any, Optional

from .. import db, writes


def cfg() -> dict:
    return db.kv_get("config", {})


def today() -> str:
    return db.kv_get("poc_today", "2026-12-24")


def rule_version() -> dict:
    return db.one("SELECT * FROM rule_versions ORDER BY created_at DESC, version DESC LIMIT 1")


def confirm_line() -> float:
    return rule_version()["confirm_line"]


def fmt_t(kg: Optional[int]) -> str:
    return "—" if kg is None else f"{kg / 1000:.2f}"


def draft_action(ctx: dict, kind: str, level: str, snapshot: dict, *, label: str, title: str,
                 question: str, rows: Optional[list] = None, ok_label: str = "确认写入") -> dict:
    """生成草稿并返回结果包 actions 里的一条（含问答卡内容）。同任务同类旧草稿标「已替换」。"""
    db.x("UPDATE drafts SET status='已替换', updated_at=? WHERE task_id=? AND kind=? AND status='待确认'",
         (db.now(), ctx["task_id"], kind))
    d = writes.create_draft(ctx["task_id"], ctx.get("turn_id"), kind, level, snapshot, ctx["user"])
    submit = level == "申请 + 审批"
    return {
        "draft_id": d["draft_id"], "level": level, "label": label, "title": title, "question": question,
        "rows": rows or [],
        "options": [{"id": "submit" if submit else "ok", "label": "提交审批" if submit else ok_label},
                    {"id": "no", "label": "先不提交" if submit else "先不写"}],
        "allow_text": True,
    }


def ask_from_action(a: dict) -> dict:
    return dict(a, kind="confirm")


def has_perm(uid: str, perm: str) -> bool:
    try:
        writes.require(uid, perm)
        return True
    except writes.Denied:
        return False


def uname(uid: Optional[str]) -> str:
    if not uid:
        return "—"
    u = db.one("SELECT name, role FROM users WHERE id=?", (uid,))
    return f"{u['name']}（{u['role']}）" if u else uid


def step(ctx: Optional[dict], name: str, detail: str, ok: bool = True) -> None:
    """记下这一轮实际做的一步（读了什么、算出什么）；展开过程里按顺序显示。"""
    if ctx is not None and isinstance(ctx.get("steps"), list):
        ctx["steps"].append({"step": name, "detail": detail, "ok": ok})


def kpi(label: str, value: Any, unit: str = "", tone: str = "", act: Optional[dict] = None, quote: bool = True) -> dict:
    return {"label": label, "value": value, "unit": unit, "tone": tone, "act": act, "quote": quote}
