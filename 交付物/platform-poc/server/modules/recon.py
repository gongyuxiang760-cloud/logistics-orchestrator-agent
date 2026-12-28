"""对账（A04 第 3.2 节 · DOC-015/022、RECON-011–016）：台账只读引用确认记录，与承运商对账表逐行比对。"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any

from .. import db, seed, writes
from ..adapters import tms_sim
from ..contract import envelope
from ..engine.rules import plate_diff
from . import common as C

BLOCK, REVIEW, HINT = "阻断", "需复核", "提示"


def compute(period: tuple = seed.WEEK) -> dict[str, Any]:
    ledger = db.q("SELECT * FROM confirmations WHERE date BETWEEN ? AND ? ORDER BY date, plate", period)
    pkey = f"{period[0]}~{period[1]}"
    stmt = db.q("SELECT * FROM carrier_statements WHERE period=? ORDER BY date, plate", (pkey,))
    by_wb = {r["waybill_no"]: r for r in ledger}
    matched: set = set()
    diffs = []
    for s in stmt:
        L = by_wb.get(s["waybill_no"]) if s["waybill_no"] else None
        if L is None:
            cand = [r for r in ledger if r["plate"] == s["plate"] and r["date"] == s["date"]
                    and r["waybill_no"] not in matched and abs(r["settle_kg"] / 1000 - s["settle_t"]) <= 0.02]
            if len(cand) == 1:
                L = cand[0]
        if L is None:
            diffs.append({"type": "承运商多报", "level": BLOCK, "plate": s["plate"], "date": s["date"],
                          "waybill": s["waybill_no"] or "—", "ledger": "—", "stmt": f"{s['settle_t']:.2f}",
                          "why": "对账表有，台账与运输系统都查不到这一趟"})
            continue
        matched.add(L["waybill_no"])
        if s["plate"] != L["plate"]:
            diffs.append({"type": "车牌不一致", "level": REVIEW, "plate": L["plate"], "date": L["date"],
                          "waybill": L["waybill_no"], "ledger": L["plate"], "stmt": s["plate"],
                          "why": f"两边车牌差 {plate_diff(s['plate'], L['plate'])} 位，核对后更正"})
        t_ledger = round(L["settle_kg"] / 1000, 2)
        if abs(s["settle_t"] - t_ledger) > 0.005:
            trunc = math.floor(L["settle_kg"] / 100) / 10
            big = round(max(L["load_net_kg"], L["unload_net_kg"]) / 1000, 2)
            if abs(s["settle_t"] - trunc) < 1e-9:
                typ, why = "取值规则不符", f"截到 0.1 吨（应保留 2 位：{t_ledger:.2f}，取自{L['settle_from']}）"
            elif abs(s["settle_t"] - big) < 1e-9:
                typ, why = "取值规则不符", f"取了较大一端；铝土矿取两端较小值 {t_ledger:.2f}（取自{L['settle_from']}）"
            else:
                typ, why = "对账表与台账不一致", f"台账 {t_ledger:.2f}，对账表 {s['settle_t']:.2f}"
            diffs.append({"type": typ, "level": BLOCK, "plate": L["plate"], "date": L["date"],
                          "waybill": L["waybill_no"], "ledger": f"{t_ledger:.2f}", "stmt": f"{s['settle_t']:.2f}", "why": why})
    for r in ledger:
        if r["waybill_no"] not in matched:
            diffs.append({"type": "承运商漏报", "level": HINT, "plate": r["plate"], "date": r["date"],
                          "waybill": r["waybill_no"], "ledger": f"{r['settle_kg'] / 1000:.2f}", "stmt": "—",
                          "why": "台账有、对账表没有，提醒承运商补报"})
    pays = tms_sim.payables([r["waybill_no"] for r in ledger])
    for r in ledger:
        p = pays.get(r["waybill_no"])
        if not p or not p["rule_matched"] or not p["est_fee"]:
            diffs.append({"type": "系统值缺失", "level": BLOCK, "plate": r["plate"], "date": r["date"],
                          "waybill": r["waybill_no"], "ledger": f"{r['settle_kg'] / 1000:.2f}", "stmt": "—",
                          "why": "运输系统未匹配计费规则、预计运费为 0；请运营在运输系统补计费规则后重取，不用凭证值代填"})
        pm = abs(r["load_net_kg"] - r["unload_net_kg"]) / r["load_net_kg"] * 1000
        if pm > C.cfg()["r03_permille"]:
            diffs.append({"type": "磅差超阈值", "level": HINT, "plate": r["plate"], "date": r["date"],
                          "waybill": r["waybill_no"], "ledger": f"{pm:.1f}‰", "stmt": "—", "why": "发到净重差超过 3‰"})
    manual = [r for r in ledger if r["tier"] != "可确认" or r["needs_review"]]
    confirmers = sorted({r["confirmer"] for r in ledger})
    reviews = db.q("SELECT * FROM recon_reviews WHERE period=? ORDER BY id", (pkey,))
    return {"period": period, "pkey": pkey, "ledger": ledger, "stmt": stmt, "diffs": diffs, "manual": manual,
            "confirmers": confirmers, "reviews": reviews,
            "tons": sum(r["settle_kg"] for r in ledger) / 1000}


def check_sod(uid: str, res: dict) -> None:
    if uid in res["confirmers"]:
        n = sum(1 for r in res["ledger"] if r["confirmer"] == uid)
        raise writes.Denied(f"你确认过本期 {n} 趟回单，按审核规则对账复核须换人（星港物流对账人）")


def overview(ctx: dict, params: dict = None) -> dict:
    if not (params or {}).get("sample"):
        from . import recon_real
        real = recon_real.compute()
        if real:
            return recon_real.overview(ctx, real)
    C.step(ctx, "找对账表", "对账收件夹里没有承运商对账表，改用规则回归样本（上周确认记录 × 样本对账表）"
           if not (params or {}).get("sample") else "按你的要求看规则回归样本")
    res = compute()
    diffs = res["diffs"]
    cnt = {lv: sum(1 for d in diffs if d["level"] == lv) for lv in (BLOCK, REVIEW, HINT)}
    C.step(ctx, "逐行比对", f"台账（回单确认记录）{len(res['ledger'])} 趟 × 对账表 {len(res['stmt'])} 行：阻断 {cnt[BLOCK]}、需复核 {cnt[REVIEW]}、提示 {cnt[HINT]}")
    a, b = res["period"]
    concl = (f"上周（{a[5:7].lstrip('0')}月{a[8:].lstrip('0')}日—{b[5:7].lstrip('0')}月{b[8:].lstrip('0')}日）台账 "
             f"{len(res['ledger'])} 趟、结算 {res['tons']:.2f} 吨；承运商对账表 {len(res['stmt'])} 行：发现 {len(diffs)} 处差异"
             f"（阻断 {cnt[BLOCK]}、需复核 {cnt[REVIEW]}、提示 {cnt[HINT]}）")
    concl += "；阻断差异清零前不生成运输系统导入文件" if cnt[BLOCK] else "；可生成运输系统导入文件"
    if res["reviews"]:
        concl += f"。已由 {C.uname(res['reviews'][-1]['reviewer'])} 复核"
    cols = ["类型", "级别", "车牌", "日期", "运单", "台账", "对账表", "说明"]
    rows = [{"类型": d["type"], "级别": d["level"], "车牌": d["plate"], "日期": d["date"][5:], "运单": d["waybill"],
             "台账": d["ledger"], "对账表": d["stmt"], "说明": d["why"],
             "_tone": "bad" if d["level"] == BLOCK else "warn" if d["level"] == REVIEW else ""} for d in diffs]
    prev = [{"车号": r["plate"], "发货日期": r["date"][5:], "委托号": r["entrust_no"] or "—", "船名": r["ship"] or "—",
             "装货净重": C.fmt_t(r["load_net_kg"]), "卸货净重": C.fmt_t(r["unload_net_kg"]),
             "回单净重": f"{C.fmt_t(r['settle_kg'])}（{r['settle_from']}）", "运单号": r["waybill_no"],
             "原图": "装货单、卸货单",
             "复核": ("退回人审" if r["needs_review"] else f"经人工复核（{C.uname(r['confirmer'])}）") if r in res["manual"] else "—"}
            for r in res["ledger"]]
    blocks = [
        {"type": "kpis", "items": [
            C.kpi("台账趟数", len(res["ledger"]), "趟"), C.kpi("结算净重", f"{res['tons']:.2f}", "吨"),
            C.kpi("阻断差异", cnt[BLOCK], "处", "bad" if cnt[BLOCK] else "ok"),
            C.kpi("经人工复核行", len(res["manual"]), "行", "warn")]},
        {"type": "table", "title": "差异清单（逐行比对现算）", "columns": cols, "rows": rows},
        {"type": "table", "title": f"承运商台账（只读引用确认记录，附原图）· {len(prev)} 趟",
         "columns": ["车号", "发货日期", "委托号", "船名", "装货净重", "卸货净重", "回单净重", "运单号", "原图", "复核"],
         "rows": prev, "max_rows": 8},
        {"type": "chips", "items": [{"label": "回单批次", "ask": "今天回单批次", "intent": "doc"},
                                    {"label": "抽检与审核周报", "ask": "抽检与审核周报", "intent": "doc.audit"},
                                    {"label": "钉到看板", "pin": True}]},
    ]
    actions = []
    notes = []
    if C.has_perm(ctx["user"], "recon.review"):
        try:
            check_sod(ctx["user"], res)
            actions.append(C.draft_action(
                ctx, "recon.review", "本岗确认", {"period": res["pkey"], "diffs": len(diffs), "block": cnt[BLOCK]},
                label="标记本期已复核", title="标记对账复核",
                question="确认你已逐条看过差异清单与「经人工复核」行。阻断差异仍须承运商更正后重导。",
                rows=[["期间", res["pkey"]], ["差异", f"{len(diffs)} 处（阻断 {cnt[BLOCK]}）"],
                      ["经人工复核行", f"{len(res['manual'])} 行"]], ok_label="确认已复核"))
        except writes.Denied as e:
            notes.append(str(e))
    if C.has_perm(ctx["user"], "recon.export"):
        actions.append(C.draft_action(
            ctx, "recon.export", "仅留痕", {"period": res["pkey"], "rows": len(res["ledger"])},
            label="导出对账表（附原图清单）", title="导出对账表", question="导出按铝土矿模板的对账表与原图清单，记审计。",
            rows=[["行数", f"{len(res['ledger'])}"]], ok_label="导出"))
    if notes:
        blocks.insert(0, {"type": "note", "tone": "warn", "text": "；".join(notes)})
    return envelope("recon", concl, blocks, data={"table": {"columns": cols, "rows": rows}},
                    basis={"rules": ["RECON-011", "RECON-012", "RECON-013", "RECON-014"], "source": [tms_sim.LABEL],
                           "read_at": db.now()},
                    status={"diff_levels": cnt}, actions=actions)


@writes.register("recon.review")
def exec_review(snap: dict, uid: str, ctx: dict) -> dict:
    res = compute()
    check_sod(uid, res)
    db.x("INSERT INTO recon_reviews(period, reviewer, note, at, draft_id) VALUES(?,?,?,?,?)",
         (snap["period"], uid, ctx.get("note", ""), db.now(), ctx["draft_id"]))
    return {"summary": f"{snap['period']} 对账已复核（{len(res['diffs'])} 处差异在案）", "module": "recon"}


@writes.register("recon.export")
def exec_export(snap: dict, uid: str, ctx: dict) -> dict:
    res = compute()
    out = db.DB_PATH.parent / "exports"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"对账表_{snap['period'].replace('~', '_')}_{ctx['draft_id']}.csv"
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["车号", "发货日期", "委托号", "船名", "装货毛重", "装货皮重", "装货净重", "卸货毛重", "卸货皮重",
                    "卸货净重", "回单净重", "取自", "运单号", "磅单号", "原图"])
        for r in res["ledger"]:
            nos = json.loads(r["weigh_nos"])
            w.writerow([r["plate"], r["date"], r["entrust_no"], r["ship"]] +
                       [C.fmt_t(r[k]) for k in ("load_gross_kg", "load_tare_kg", "load_net_kg", "unload_gross_kg",
                                                "unload_tare_kg", "unload_net_kg", "settle_kg")] +
                       [r["settle_from"], r["waybill_no"], "、".join(nos), "、".join(f"{n}.jpg" for n in nos)])
    return {"summary": f"已导出对账表 {len(res['ledger'])} 行（{path.name}），附原图清单", "module": "recon", "file": str(path)}


ACTS: dict = {}
