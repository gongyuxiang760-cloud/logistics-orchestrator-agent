"""把 v0.31 全岗位场景走查复现出的 14 条坏答补录进观测平台（Badcase 归档 + 回归验证 + 改动建议闭环）。

说明：
- v0.32 当时走查用独立脚本完成，没有在观测平台留 Badcase 轮次；本脚本用 v0.31 旧版代码真实复现的坏答
  （tests/fixtures/obs_badcase_v031.json）补录为观测平台的轮次与 Badcase 标注，不改写旧结论。
- 随后用当前代码在独立临时库逐条验证 14 条期望行为已修复，再调用观测平台跑完整回归，
  并由管理员同意 Badcase 候选改动建议生成改动包。

用法：python3 tests/record_obs_badcases_v033.py [--db data/xinggang_poc.db] [--no-regress]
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

FIX = ROOT / "tests" / "fixtures" / "obs_badcase_v031.json"
TASK_ID = "TASK-BADCASE-V031"


def _fix_checks():
    from server import orchestrator as O  # noqa: F401
    from server.adapters import public_sources as P

    n_auto = sum(1 for x in P.SOURCES if x.get("mode") != "auth")
    n_auth = sum(1 for x in P.SOURCES if x.get("mode") == "auth")

    def ok(env, module=None, has=(), not_has=(), no_degrade=True, blocks_has=None):
        if module and env.get("module") != module:
            return False, f"module={env.get('module')} 期望 {module}"
        c = env.get("conclusion") or ""
        for w in has:
            if w not in c:
                return False, f"结论缺「{w}」：{c[:80]}"
        for w in not_has:
            if w in c:
                return False, f"结论不该出现「{w}」：{c[:80]}"
        if no_degrade and (env.get("status") or {}).get("degraded"):
            return False, "结果包仍降级"
        if blocks_has:
            txt = json.dumps(env.get("blocks") or [], ensure_ascii=False)
            for w in blocks_has:
                if w not in txt:
                    return False, f"区块缺「{w}」"
        return True, "通过"

    tests = {
        "match_qy_match": ("sc", "客户要临海市港发百山市1万吨煤，5天要拉完，这活能接吗",
                           lambda e: ok(e, "match", ("临海市港→百山市", "煤炭"), ("临海市→临海市港",))),
        "calc_same": ("sc", "临海市港到临海市港，煤炭30吨，空车返回，至少收多少",
                      lambda e: ok(e, "calc", ("同一地点",))),
        "calc_hk": ("sc", "临海市港到香港，煤炭30吨，空车返回，至少收多少",
                    lambda e: ok(e, "calc", ("地图解析不了",))),
        "calc_px": ("sc", "凭祥到新宁市，水果15吨，空车返回，至少收多少",
                    lambda e: ok(e, "calc", ("凭祥→新宁市", "水果", "保本价"))),
        "doc_default": ("hd", "今天回单批次有哪些要处理的",
                        lambda e: ok(e, "doc", ("64 趟",), ("还没有收到",))),
        "doc_notfound": ("hd", "临A60301D 那张卸货单为什么退回重拍",
                         lambda e: ok(e, "doc", blocks_has=("没有找到",))),
        "query_rank_profit": ("sc", "哪个车最赚钱", lambda e: ok(e, "query", ("最赚钱的车是",))),
        "query_rank_loss": ("sc", "哪台车亏得最多", lambda e: ok(e, "query", ("亏得最多的车是",))),
        "query_rank_empty": ("sc", "哪条线路空驶率最高", lambda e: ok(e, "query", ("空驶率最高的线路",))),
        "veh_total": ("cg", "车队一共有多少台车，有多少台可用", lambda e: ok(e, "vehicle", ("73", "55"))),
        "veh_plate": ("cg", "临A60301D 的档案给我看看", lambda e: ok(e, "vehicle", ("临A60301D", "车辆档案"))),
        "veh_maint": ("cg", "甲方给的维保资料齐了吗", lambda e: ok(e, "vehicle", ("0/5", "二期"))),
        "lead_scope": ("sc", "监测范围有哪些网站",
                       lambda e: ok(e, "lead", (f"{len(P.SOURCES)} 个公开信息源", f"自动采集 {n_auto} 个", f"{n_auth} 个"))),
        "watch_where": ("admin", "我的关注词在哪看",
                        lambda e: ok(e, "lead", blocks_has=("关注词",))),
    }
    return tests


def verify_current(items: list[dict]) -> list[dict]:
    db.use_path(Path(tempfile.mkdtemp(prefix="obs_bc_verify_")) / "v.db")
    db.conn()
    seed.seed(force=True)
    from server import orchestrator as O
    checks = _fix_checks()
    out = []
    for it in items:
        user, q, fn = checks[it["key"]]
        env = O.ask(user, q)["envelope"]
        good, why = fn(env)
        out.append({"key": it["key"], "question": q, "fixed": good, "why": why,
                    "module": env.get("module"), "conclusion": (env.get("conclusion") or "")[:120]})
    return out


def record(target_db: Path, items: list[dict]) -> list[dict]:
    db.use_path(target_db)
    db.conn()
    from server import obs
    if not db.one("SELECT 1 AS ok FROM sessions WHERE task_id=?", (TASK_ID,)):
        db.x("INSERT INTO sessions VALUES(?,?,?,?,?,?)",
             (TASK_ID, "pc", "v0.31 全岗位走查 Badcase 归档（14 条）", "lead", db.now(), db.now()))
    recorded = []
    for it in items:
        old = db.one("SELECT turn_id FROM turns WHERE task_id=? AND question=?", (TASK_ID, it["question"]))
        if old:
            tid = old["turn_id"]
        else:
            t = it["turn"]
            tid = db.one("SELECT COALESCE(MAX(turn_id), 0) + 1 AS n FROM turns")["n"]
            db.x("INSERT INTO turns(turn_id, task_id, seq, user_id, question, quote, envelope, trace, ask, expansions,"
                 " elapsed_ms, usage_tok, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (tid, TASK_ID, len(recorded) + 1, it["user_id"], t["question"], t["quote"], t["envelope"], t["trace"],
                  t["ask"], t["expansions"], t["elapsed_ms"], t["usage_tok"], db.now()))
        obs.mark("pc", tid, it["cause"], it["expect"])
        recorded.append({"turn_id": tid, "key": it["key"], "question": it["question"],
                         "cause": it["cause"], "expect": it["expect"]})
    return recorded


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "data" / "xinggang_poc.db"))
    ap.add_argument("--no-regress", action="store_true")
    args = ap.parse_args()
    items = json.loads(FIX.read_text("utf-8"))
    rec = record(Path(args.db), items)
    verified = verify_current(items)
    bad = [v for v in verified if not v["fixed"]]
    print(f"Badcase 归档 {len(rec)} 条；当前代码逐条验证：{len(verified) - len(bad)}/{len(verified)} 已修复")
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
        # 由 Badcase 发现项生成候选改动建议，再由管理员同意生成改动包
        ctx = obs._ctx()
        made = []
        for agent in ("match", "calc", "query", "doc", "vehicle", "lead"):
            for f in obs.findings(agent, ctx):
                if f["rule"] != "badcase":
                    continue
                old = db.one("SELECT pid, status FROM obs_proposals WHERE fkey=?", (f["key"],))
                if old:
                    if old["status"] == "待审":
                        obs.decide("admin", old["pid"], True, "v0.33 已修复并补回归（t_v032_scenarios / t_v033_sources），"
                                                             "观测平台回归全过；本包为 v0.31 Badcase 补录闭环")
                    made.append(old["pid"])
                    continue
                p = obs.propose("pc", f["key"])
                obs.decide("admin", p["pid"], True, "v0.33 已修复并补回归（t_v032_scenarios / t_v033_sources），"
                                                   "观测平台回归全过；本包为 v0.31 Badcase 补录闭环")
                made.append(p["pid"])
        print("改动建议改动包：", "、".join(made) if made else "无（请检查 Badcase 标注是否被 _turns 读到）")


if __name__ == "__main__":
    main()
