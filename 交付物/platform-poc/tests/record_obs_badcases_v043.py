# -*- coding: utf-8 -*-
"""v0.43 对账微信群真实群聊场景 Badcase 归档与修复验证（观测平台闭环）。

记录 2026-12-28 10:11 用户走查发现的对账手机端坏例：
对账确认手机端做成「对账确认 / 按对账行切换司机」小程序卡片页，而不是真实微信群场景。

用法：python3 tests/record_obs_badcases_v043.py [--db data/xinggang_poc.db] [--no-regress]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["POC_LLM"] = "0"
os.environ["POC_OFFLINE"] = "1"

from server import db, seed  # noqa: E402

TASK_ID = "TASK-BADCASE-V043"
WEB = ROOT / "web"

ITEMS = [
    {
        "key": "recon_not_wechat_group",
        "module": "recon",
        "user_id": "dz",
        "question": "对账确认也是微信群，你这个是什么东西，要模拟微信群场景来设计整个流程",
        "conclusion": "旧版对账手机端是「对账确认 / 按对账行切换司机」下拉 + 单张账单按钮卡片，像小程序；不是物流车队真实的微信群对账场景",
        "cause": "没理解需求",
        "expect": "对账手机端为真实微信群壳（绿色/微信群头含群名与人数、查看司机细条、灰色聊天背景、底部输入栏与常用回复）；按司机手机视角展示对账员群公告、其他司机短回复、对账员对账卡片、司机右侧绿色气泡回复、对账员回执与电子凭证卡片 / 异议受理；输入栏发送按关键词走确认或异议接口；卡片可查看对账单详情与凭证；三态与接口权限不变",
    },
]


def verify_current() -> list[dict]:
    db.use_path(Path(tempfile.mkdtemp(prefix="obs_bc_v043_")) / "v.db")
    db.conn()
    seed.seed(force=True)
    from server import app as A

    recon = (WEB / "recon.html").read_text("utf-8")
    js = (WEB / "scenes.js").read_text("utf-8")
    css = (WEB / "scenes.css").read_text("utf-8")

    def post(path, body, uid):
        return A.route("POST", path, {}, body, uid)[1]

    def get(path, uid):
        return A.route("GET", path, {}, {}, uid)[1]

    def check(key: str) -> tuple[bool, str]:
        if key != "recon_not_wechat_group":
            return False, key
        shell_ok = all(k in recon for k in (
            'class="phone-screen wx-screen"', 'id="wxGroupTitle"', 'class="chat-list wx-chat"',
            'id="wxInputBar"', 'id="wxInput"', 'id="wxSend"', 'id="wxQuick"', 'id="wxRowPick"',
        )) and "对账确认</span>" not in recon and "按对账行切换司机" not in recon
        chat_ok = all(k in js for k in (
            "function buildReconChat", "function sendWxMessage", "function openBill", "RECON_CONFIRM_RE",
            "RECON_DISPUTE_RE", "chat-msg me", "chat-bubble me", "对账确认单", "电子确认凭证", "常用回复",
            "12月对账群(8)", "收到，这条我先记下来，核对磅单后重新发你对账单",
        )) and "wxOk" not in js and "wxReason" not in js
        css_ok = all(k in css for k in (
            ".wx-ghead", ".wx-pickbar", ".phone-screen .chat-list.wx-chat", ".chat-msg.me",
            ".chat-bubble.me", "#95ec69", ".chat-card", ".wx-inputbar", ".wx-send",
        ))
        flow_ok = False
        rows = get("/api/scenes/overview", "dz")["confirm"]["rows"]
        uns = [r for r in rows if r["status"] == "未发送"]
        if len(uns) >= 2:
            r1, r2 = uns[0], uns[1]
            for r in (r1, r2):
                d = post("/api/scenes/draft", {"kind": "scene.wechat", "row_key": r["row_key"]}, "dz")
                post("/api/scenes/confirm", {"draft_id": d["draft_id"]}, "dz")
            rr1 = post("/api/scenes/driver/reply", {"row_key": r1["row_key"], "plate": r1["plate"], "action": "confirm"}, "dz")
            rr2 = post("/api/scenes/driver/reply", {"row_key": r2["row_key"], "plate": r2["plate"], "action": "dispute",
                                                    "reason": "金额不对，少算了 1.2 吨"}, "dz")
            rows2 = {r["row_key"]: r for r in get("/api/scenes/overview", "dz")["confirm"]["rows"]}
            c1, c2 = rows2[r1["row_key"]], rows2[r2["row_key"]]
            flow_ok = (rr1["voucher"].startswith("EV-WC-") and c1["status"] == "已确认" and c1.get("voucher")
                       and rr2["status"] == "已发送" and c2["disputed"] and c2["reason"] == "金额不对，少算了 1.2 吨")
        ok = shell_ok and chat_ok and css_ok and flow_ok
        return ok, "微信群壳 / 群聊消息流 / 输入发送与卡片详情均落地；接口确认与异议通过" if ok else (
            f"未完成：壳={shell_ok} 群聊={chat_ok} 样式={css_ok} 流转={flow_ok}")
    out = []
    for it in ITEMS:
        good, why = check(it["key"])
        out.append({"key": it["key"], "fixed": good, "why": why})
    return out


def record(target_db: Path) -> list[dict]:
    db.use_path(target_db)
    db.conn()
    from server import obs
    if not db.one("SELECT 1 AS ok FROM sessions WHERE task_id=?", (TASK_ID,)):
        db.x("INSERT INTO sessions VALUES(?,?,?,?,?,?)",
             (TASK_ID, "pc", "v0.43 对账微信群走查 Badcase 归档", "recon", db.now(), db.now()))
    out = []
    for it in ITEMS:
        old = db.one("SELECT turn_id FROM turns WHERE task_id=? AND question=?", (TASK_ID, it["question"]))
        if old:
            tid = old["turn_id"]
        else:
            tid = db.one("SELECT COALESCE(MAX(turn_id), 0) + 1 AS n FROM turns")["n"]
            trace = [{"step": "理解你的话", "ok": True, "detail": it["question"][:40]},
                     {"step": "核对权限", "ok": True, "detail": "通过"},
                     {"step": "校验结果包", "ok": True, "detail": "通过"}]
            env = {"module": it["module"], "conclusion": it["conclusion"], "blocks": [], "status": {"degraded": False}}
            db.x("INSERT INTO turns(turn_id, task_id, seq, user_id, question, quote, envelope, trace, ask, expansions,"
                 " elapsed_ms, usage_tok, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (tid, TASK_ID, len(out) + 1, it["user_id"], it["question"], it["question"],
                  json.dumps(env, ensure_ascii=False), json.dumps(trace, ensure_ascii=False),
                  "", "[]", 120, 0, db.now()))
        obs.mark("pc", tid, it["cause"], it["expect"])
        out.append({"turn_id": tid, "key": it["key"]})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "data" / "xinggang_poc.db"))
    ap.add_argument("--no-regress", action="store_true")
    args = ap.parse_args()
    rec = record(Path(args.db))
    verified = verify_current()
    bad = [v for v in verified if not v["fixed"]]
    print(f"Badcase 归档 {len(rec)} 条（1 条：对账手机端非微信群场景）；当前代码逐条验证：{len(verified) - len(bad)}/{len(verified)} 已修复")
    for v in verified:
        print(("  ✅ " if v["fixed"] else "  ❌ ") + v["key"] + "：" + v["why"])
    if bad:
        raise SystemExit(1)
    if not args.no_regress:
        db.use_path(Path(args.db))
        db.conn()
        from server import obs
        r = obs.run_regress("admin", "手动")
        print("观测平台回归：", json.dumps(r, ensure_ascii=False))
        if not r.get("ok") or r["summary"]["ok"] != r["summary"]["total"]:
            raise SystemExit(2)
        ctx = obs._ctx()
        made = []
        for f in obs.findings("recon", ctx):
            if f["rule"] != "badcase":
                continue
            old = db.one("SELECT pid, status FROM obs_proposals WHERE fkey=?", (f["key"],))
            if old:
                if old["status"] == "待审":
                    obs.decide("admin", old["pid"], True,
                               "v0.43 已修复：对账手机端改为真实微信群群聊场景（群头/对账卡片/司机绿气泡回复/回执凭证/输入栏发送）；t_v043_recon_group 全过")
                made.append(old["pid"])
                continue
            p = obs.propose("pc", f["key"])
            obs.decide("admin", p["pid"], True,
                       "v0.43 已修复：对账手机端改为真实微信群群聊场景（群头/对账卡片/司机绿气泡回复/回执凭证/输入栏发送）；t_v043_recon_group 全过")
            made.append(p["pid"])
        print("改动建议改动包：", "、".join(made) if made else "无")


if __name__ == "__main__":
    main()
