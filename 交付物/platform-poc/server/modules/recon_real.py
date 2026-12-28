"""对账报账 · 真流程（US-P0-19 · POC-33/34）：读承运商对账表与项目台账（Excel）→ 按项目计量口径重算 → 三方比对 →
人逐条处理差异 → 换人复核锁定 → 生成运输系统「应付账单 · 导入对账数据」文件与结算材料 → 人在运输系统导入、生成、发送 →
承运商确认或驳回 → 智能体读回账单状态。

AI 只读表、重算、比对、出文件；运输系统里的导入、生成账单、发送、确认都由人点。收票支付不碰。
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Optional

from .. import db, writes
from ..adapters import tms_sim, xlsx as X
from ..contract import envelope
from . import common as C, intake

BLOCK, REVIEW, HINT = "阻断", "需复核", "提示"
VAT = 0.09
# 项目计量口径（DD-POC-32）：接新项目时加一行
RULES = {"荔玉路": {"settle": "收货净重", "text": "按收货净重（项目净重 − 扣重）结算，保留 2 位小数", "digits": 2}}
ACTIONS = {"按凭证更正": "按台账 / 计量口径的值更正", "退承运商补证": "本行不进本期账单，退承运商补证后再对",
           "认可对账表值": "认可承运商报值（须写理由）"}


def _d(v: float, n: int = 2) -> float:
    return float(Decimal(str(v)).quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_UP))


def split_vat(amount_incl: float, rate: float = VAT) -> dict:
    """价税分离（与 A05 结算引擎同口径）：税额 = 含税 × 税率 ÷ (1 + 税率)，四舍五入到分。"""
    tax = _d(amount_incl * rate / (1 + rate))
    return {"incl": _d(amount_incl), "tax": tax, "excl": _d(amount_incl - tax)}


def _lev1(a: str, b: str) -> bool:
    """车牌差一位：替换、多一位或少一位。"""
    if a == b:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    if abs(len(a) - len(b)) != 1:
        return False
    s, t = (a, b) if len(a) < len(b) else (b, a)
    return any(t[:i] + t[i + 1:] == s for i in range(len(t)))


# —— 读表 ——

def find_files() -> dict[str, Optional[Path]]:
    intake.RECON_DIR.mkdir(parents=True, exist_ok=True)
    out: dict[str, Optional[Path]] = {"stmt": None, "ledger": None}
    for p in sorted(intake.RECON_DIR.glob("*.xlsx"), key=lambda p: p.stat().st_mtime):
        if p.name.startswith("~$"):
            continue
        try:
            book = X.read(p)
        except Exception:  # noqa: BLE001
            continue
        heads = " ".join(str(c) for rows in book.values() for r in rows[:6] for c in r if c)
        if "石场发货编号" in heads or "应签收实重" in heads:
            out["ledger"] = p
        elif "结算重量" in heads and "发货编号" in heads:
            out["stmt"] = p
    return out


def _text_after(book: dict, label: str) -> str:
    for rows in book.values():
        for r in rows[:6]:
            for c in r:
                if isinstance(c, str) and label in c:
                    return c.split("：", 1)[-1].strip()
    return ""


def parse_stmt(path: Path) -> dict:
    book = X.read(path)
    rows, summary = [], []
    for name, sh in book.items():
        head_i = next((i for i, r in enumerate(sh[:10]) if "发货编号" in [str(c) for c in r]), None)
        if head_i is None:
            if any("数量" in str(c) for r in sh[:8] for c in r):
                hi = next(i for i, r in enumerate(sh) if any("数量" in str(c) for c in r))
                for k, r in enumerate(sh[hi + 1:]):
                    if isinstance(X.cell(r, 0), (int, float)) and X.cell(r, 3) is not None:
                        summary.append({"seq": X.cell(r, 0), "goods": X.cell(r, 1), "spec": X.cell(r, 2), "qty": X.cell(r, 3),
                                        "price": X.cell(r, 4), "excl": X.cell(r, 5), "rate": X.cell(r, 6), "tax": X.cell(r, 7),
                                        "incl": X.cell(r, 8), "sheet": name.strip(), "row": hi + 2 + k})
            continue
        for k, r in enumerate(sh[head_i + 1:]):
            if not isinstance(X.cell(r, 0), (int, float)) or not X.cell(r, 3):
                continue
            rows.append({"sheet": name.strip(), "row": head_i + 2 + k, "seq": X.cell(r, 0),
                         "ship_date": X.as_date(X.cell(r, 1)), "sign_date": X.as_date(X.cell(r, 2)),
                         "ship_no": str(X.cell(r, 3)).strip(), "sign_no": str(X.cell(r, 4) or "").strip(),
                         "plate": str(X.cell(r, 5) or "").strip(), "goods": X.cell(r, 6), "spec": X.cell(r, 7),
                         "weight": float(X.cell(r, 8)), "price": float(X.cell(r, 9)), "amount": float(X.cell(r, 10))})
    period = _text_after(book, "结算周期")
    return {"file": path.name, "carrier": _text_after(book, "承运单位") or _text_after(book, "承运方名称"),
            "contract": _text_after(book, "合同编号"), "project": _text_after(book, "供货项目") or _text_after(book, "项目名称"),
            "period": period, "rows": rows, "summary": summary}


def parse_ledger(path: Path) -> dict:
    book = X.read(path)
    name, sh = next(iter(book.items()))
    hi = next(i for i, r in enumerate(sh[:10]) if "石场发货编号" in [str(c) for c in r])
    head = [str(c or "").replace(" ", "") for c in sh[hi]]
    idx = lambda key: next(i for i, h in enumerate(head) if key in h)
    cols = {"no": idx("石场发货编号"), "out_net": idx("出库净重"), "proj_net": idx("项目净重"), "deduct": idx("扣重"),
            "sign": idx("应签收实重"), "plate": idx("车牌号"), "ship_date": idx("发货日期"), "sign_no": idx("标段签收编号"),
            "out_gross": idx("出库毛重"), "proj_gross": idx("项目毛重")}
    rows = {}
    for k, r in enumerate(sh[hi + 1:]):
        no = X.cell(r, cols["no"])
        if not no:
            continue
        rows[str(no).strip()] = dict({key: X.cell(r, i) for key, i in cols.items()}, _row=hi + 2 + k)
    return {"file": path.name, "sheet": name, "rows": rows}


# —— 比对 ——

def run_id_for(files: dict) -> str:
    h = hashlib.sha1()
    for k in ("stmt", "ledger"):
        h.update(files[k].read_bytes())
    return f"RC-{h.hexdigest()[:8]}"


def compute(files: Optional[dict] = None) -> Optional[dict]:
    files = files or find_files()
    if not files["stmt"]:
        return None
    st = parse_stmt(files["stmt"])
    led = parse_ledger(files["ledger"]) if files["ledger"] else {"file": None, "rows": {}}
    rid = run_id_for(files) if files["ledger"] else f"RC-{hashlib.sha1(files['stmt'].read_bytes()).hexdigest()[:8]}"
    proj_key = next((k for k in RULES if k in (st["project"] or "") + files["stmt"].name), None)
    rule = RULES.get(proj_key or "", {"settle": "收货净重", "text": "未登记计量口径，暂按收货净重", "digits": 2})
    diffs: list[dict] = []
    lines = []
    for r in st["rows"]:
        key = r["ship_no"]
        L = led["rows"].get(key)
        line = dict(r, ledger=None, expect=None, issues=[])
        base = {"key": key, "sheet": r["sheet"], "plate": r["plate"], "date": r["ship_date"], "stmt": f"{r['weight']:.2f}"}
        if round(r["amount"], 2) != r["amount"]:
            ok_amt = _d(r["weight"] * r["price"])
            diffs.append(dict(base, key=f"{key}#amt", type="金额未保留到分", level=HINT, ledger=f"{ok_amt:.2f}",
                              stmt=f"{r['amount']}", why=f"{r['weight']:.2f} × {r['price']} = {r['weight'] * r['price']:.3f}，"
                                                         f"应四舍五入到分 {ok_amt:.2f}", fix=ok_amt, field="amount"))
            line["issues"].append("金额未到分")
        if L is None:
            diffs.append(dict(base, type="台账查无", level=BLOCK, ledger="—",
                              why="项目台账里查不到这个发货编号；台账与运输系统都没有这一趟", fix=None, field="weight"))
            line["issues"].append("台账查无")
            lines.append(line)
            continue
        line["ledger"] = L
        expect = _d(float(L["proj_net"]) - float(L["deduct"] or 0), rule["digits"])
        line["expect"] = expect
        lp = str(L["plate"] or "").strip()
        if lp and lp != r["plate"]:
            diffs.append(dict(base, key=f"{key}#plate", type="车牌差一位" if _lev1(lp, r["plate"]) else "车牌不一致",
                              level=REVIEW, ledger=lp, stmt=r["plate"], why=f"对账表 {r['plate']}，台账 {lp}；核对后按台账更正",
                              fix=lp, field="plate"))
            line["issues"].append("车牌")
        out_net = float(L["out_net"]) if L["out_net"] is not None else None
        sign = float(L["sign"]) if L["sign"] is not None else None
        w = r["weight"]
        if out_net is not None and abs(w - out_net) < 1e-9 and abs(w - expect) > 1e-9:
            diffs.append(dict(base, key=f"{key}#rule", type="用了发货净重", level=BLOCK, ledger=f"{expect:.2f}",
                              why=f"报 {w:.2f} 等于发货净重；{rule['text']}，应为 {expect:.2f}", fix=expect, field="weight"))
            line["issues"].append("用了发货净重")
        elif abs(w - expect) > 1e-9 and abs(w - (int(expect * 10) / 10)) < 1e-9:
            diffs.append(dict(base, key=f"{key}#trunc", type="截位", level=BLOCK, ledger=f"{expect:.2f}",
                              why=f"报 {w:.2f}，被截到 0.1 吨；应保留 2 位 {expect:.2f}", fix=expect, field="weight"))
            line["issues"].append("截位")
        if sign is None or abs(w - sign) > 1e-9:
            diffs.append(dict(base, key=f"{key}#ledger", type="与台账不一致", level=BLOCK,
                              ledger=f"{sign:.2f}" if sign is not None else "—",
                              why=f"台账应签收实重 {sign:.2f}，对账表 {w:.2f}" + ("" if sign is None or abs(sign - expect) < 1e-9
                                                                         else f"（台账本身也与计量口径 {expect:.2f} 不符）"),
                              fix=expect, field="weight"))
            line["issues"].append("与台账不一致")
        lines.append(line)

    # 汇总与明细：按规格合计比对；价税分离按 A05 口径
    by_spec: dict[str, dict] = defaultdict(lambda: {"qty": 0.0, "amount": 0.0, "n": 0})
    for r in st["rows"]:
        s = by_spec[str(r["spec"]).replace("mm", "")]
        s["qty"] += r["weight"]
        s["amount"] += r["amount"]
        s["n"] += 1
    for sm in st["summary"]:
        spec = str(sm["spec"]).replace("mm", "")
        d = by_spec.get(spec)
        if not d:
            continue
        if abs(_d(d["qty"]) - float(sm["qty"])) > 0.005:
            diffs.append({"key": f"sum#{spec}#qty", "type": "汇总与明细不符", "level": BLOCK, "plate": "—", "date": "—",
                          "sheet": "对账单汇总", "ledger": f"{_d(d['qty']):.2f}", "stmt": f"{sm['qty']}",
                          "why": f"{sm['spec']} 明细合计 {_d(d['qty']):.2f} 吨，汇总写 {sm['qty']}", "fix": _d(d["qty"]), "field": "qty"})
        sv = split_vat(float(sm["incl"]))
        if abs(sv["tax"] - float(sm["tax"])) > 0.005:
            diffs.append({"key": f"sum#{spec}#tax", "type": "价税分离口径", "level": HINT, "plate": "—", "date": "—",
                          "sheet": "对账单汇总", "ledger": f"{sv['tax']:.2f}", "stmt": f"{sm['tax']}",
                          "why": f"{sm['spec']} 含税 {sm['incl']}：按含税 × 9% ÷ 1.09 税额 {sv['tax']:.2f}，"
                                 f"汇总按不含税 × 9% 得 {sm['tax']}（差 {abs(sv['tax'] - float(sm['tax'])):.2f} 元）",
                          "fix": sv["tax"], "field": "tax"})
    seqs = [int(sm["seq"]) for sm in st["summary"]]
    if seqs and seqs != list(range(1, len(seqs) + 1)):
        diffs.append({"key": "sum#seq", "type": "汇总序号不连续", "level": HINT, "plate": "—", "date": "—", "sheet": "对账单汇总",
                      "ledger": "—", "stmt": "、".join(map(str, seqs)), "why": "汇总序号跳号，确认是否漏了一个规格", "fix": None,
                      "field": "seq"})

    # 系统值（运输系统应付费用明细）
    sys_rows = tms_sim.payables([r["ship_no"] for r in st["rows"]])
    marks = {m["row_key"]: m for m in db.q("SELECT * FROM recon_marks WHERE run_id=?", (rid,))}
    lock = db.one("SELECT * FROM recon_locks WHERE run_id=?", (rid,))
    bills = tms_sim.bills(rid)
    if not db.one("SELECT 1 AS x FROM recon_runs WHERE run_id=?", (rid,)):
        db.x("INSERT INTO recon_runs VALUES(?,?,?,?,?,?,?,?)",
             (rid, st["period"], st["carrier"], st["project"], json.dumps([st["file"], led["file"]], ensure_ascii=False),
              json.dumps({"rows": len(st["rows"]), "diffs": len(diffs)}), "system", db.now()))
    return {"run_id": rid, "stmt": st, "ledger": led, "rule": rule, "lines": lines, "diffs": diffs, "marks": marks,
            "lock": lock, "bills": bills, "sys_rows": sys_rows, "files": files}


def _final(res: dict) -> list[dict]:
    """按已处理的差异得出每行最终结算值；退承运商补证的行不进本期账单。"""
    marks = res["marks"]
    by_key = {d["key"]: d for d in res["diffs"]}
    out = []
    for ln in res["lines"]:
        key = ln["ship_no"]
        w, plate, excluded, notes = ln["weight"], ln["plate"], False, []
        for k in (f"{key}#rule", f"{key}#trunc", f"{key}#ledger", key, f"{key}#plate"):
            d, m = by_key.get(k), marks.get(k)
            if not d or not m:
                continue
            if m["action"] == "退承运商补证":
                excluded = True
            elif m["action"] == "按凭证更正":
                if d["field"] == "weight" and d["fix"] is not None:
                    w = d["fix"]
                elif d["field"] == "plate":
                    plate = d["fix"]
            notes.append(f"{d['type']}：{m['action']}")
        amount = _d(w * ln["price"])
        out.append(dict(ln, final_weight=w, final_plate=plate, final_amount=amount, excluded=excluded, notes=notes))
    return out


def _counts(res: dict) -> dict:
    marks = res["marks"]
    open_block = [d for d in res["diffs"] if d["level"] == BLOCK and d["key"] not in marks]
    open_review = [d for d in res["diffs"] if d["level"] == REVIEW and d["key"] not in marks]
    by_type = defaultdict(int)
    for d in res["diffs"]:
        by_type[d["type"]] += 1
    return {"open_block": len(open_block), "open_review": len(open_review), "by_type": dict(by_type)}


def _bill_state(res: dict) -> str:
    if not res["bills"]:
        return ""
    b = res["bills"][0]
    s = f"运输系统应付账单 {b['bill_no']}：{b['status']}"
    if b["status"] == "已驳回":
        s += f"（承运商驳回：{b['opinion']}；已回到差异处理）"
    return s


def overview(ctx: dict, res: dict) -> dict:
    st, cnt = res["stmt"], _counts(res)
    fin = _final(res)
    marks = res["marks"]
    from . import recon_voucher
    req_keys = {x["ship_no"] for x in fin if not x["excluded"]}
    vs = recon_voucher.stats(res, req_keys)
    n_block = sum(1 for d in res["diffs"] if d["level"] == BLOCK)
    bt = cnt["by_type"]
    head = "、".join(f"{t} {bt[t]}" for t in ("用了发货净重", "截位", "与台账不一致", "台账查无", "车牌差一位", "车牌不一致",
                                               "金额未保留到分", "汇总与明细不符", "价税分离口径", "汇总序号不连续") if bt.get(t))
    concl = (f"{st['carrier'] or '承运商'} {st['project'] or ''}对账（{st['period']}）：对账表 {len(st['rows'])} 行 × 台账 "
             f"{len(res['ledger']['rows'])} 车次，发现 {len(res['diffs'])} 处差异（{head}）")
    sheets = sorted({r["sheet"] for r in st["rows"]})
    C.step(ctx, "读承运商对账表", f"{st['file']}：工作表「{'」「'.join(sheets)}」明细 {len(st['rows'])} 行、汇总 {len(st['summary'])} 行；"
                               f"承运单位 {st['carrier'] or '未写'}，结算周期 {st['period'] or '未写'}")
    C.step(ctx, "读项目台账", f"{res['ledger']['file']}：工作表「{res['ledger'].get('sheet', '')}」{len(res['ledger']['rows'])} 个车次"
           if res["ledger"]["file"] else "没有台账，只能做表内核对", ok=bool(res["ledger"]["file"]))
    C.step(ctx, "按计量口径重算", f"{res['rule']['text']}；对账表 {len(st['rows'])} 行逐行算应为值，"
                               f"其中 {sum(1 for ln in res['lines'] if ln['ledger'])} 行在台账里找到")
    lv = Counter(d["level"] for d in res["diffs"])
    C.step(ctx, "三方比对", f"发现 {len(res['diffs'])} 处差异（{head or '无'}）；阻断 {lv.get(BLOCK, 0)}、需复核 {lv.get(REVIEW, 0)}、提示 {lv.get(HINT, 0)}")
    C.step(ctx, "读处理记录", f"本期（{res['run_id']}）已处理 {len(marks)} 处，阻断待处理 {cnt['open_block']} 处"
           + (f"；{C.uname(res['lock']['reviewer'])} 已复核锁定" if res["lock"] else "；未锁定"))
    C.step(ctx, "读运输系统", f"应付费用明细读到 {len(res['sys_rows'])} 行；" + (_bill_state(res) or "还没有应付账单"))
    C.step(ctx, "核对电子凭证", recon_voucher.ready_text(vs) + f"（本期结算 {vs['total']} 行；来源为模拟司机确认记录 / 附件 / 微信群截图，待接真系统）",
           ok=vs["ready"])
    if res["lock"]:
        concl += f"；已由 {C.uname(res['lock']['reviewer'])} 复核锁定"
    elif cnt["open_block"]:
        concl += f"；还有 {cnt['open_block']} 处阻断差异待处理，处理完才能复核、生成运输系统导入文件"
    else:
        concl += "；阻断差异已全部处理，待换人复核锁定"
    concl += "；" + recon_voucher.ready_text(vs) + ("，补齐后才能复核锁定 / 导出" if not vs["ready"] else "")
    bs = _bill_state(res)
    if bs:
        concl += "。" + bs

    incl = sum(x["final_amount"] for x in fin if not x["excluded"])
    tons = sum(x["final_weight"] for x in fin if not x["excluded"])
    blocks: list[dict] = [
        {"type": "note", "text": f"读了两张表：{st['file']}（承运商报值）、{res['ledger']['file'] or '未提供台账'}（凭证值）；"
                                 f"计量口径：{res['rule']['text']}；运输系统应付费用明细（系统值）"
                                 + ("本期没有记录——测试环境只有 1 单 1 运单，联调须造数（Q-DOC-23）" if not res["sys_rows"] else f"读到 {len(res['sys_rows'])} 行")},
        {"type": "kpis", "items": [
            C.kpi("对账表行数", len(st["rows"]), "行"),
            C.kpi("阻断差异", n_block, "处", "bad" if cnt["open_block"] else "ok", {"name": "recon.diffs", "params": {"level": BLOCK}}),
            C.kpi("待处理", cnt["open_block"] + cnt["open_review"], "处", "warn" if cnt["open_block"] + cnt["open_review"] else "ok",
                  {"name": "recon.diffs", "params": {"open": True}}),
            C.kpi("本期应付（含税，处理后）", f"{incl:,.2f}", "元", "", {"name": "recon.settle", "params": {}}),
            C.kpi("电子凭证覆盖", f"{vs['active']}/{vs['total']}", "行", "ok" if vs["ready"] else "warn",
                  {"name": "recon.vouchers", "params": {}}),
        ]},
    ]
    rows = []
    for d in res["diffs"]:
        m = marks.get(d["key"])
        row = {"类型": d["type"], "级别": d["level"], "表": d["sheet"], "发货编号": d["key"].split("#")[0], "车牌": d["plate"],
               "凭证 / 应为": d["ledger"], "对账表": d["stmt"], "说明": d["why"],
               "处理": f"{m['action']}（{C.uname(m['by_user'])}{'：' + m['note'] if m['note'] else ''}）" if m else "待处理",
               "_tone": "" if m else "bad" if d["level"] == BLOCK else "warn" if d["level"] == REVIEW else ""}
        row["_act"] = {"name": "recon.source", "params": {"key": d["key"]}}
        row["_acts"] = [{"label": "看源数据", "act": {"name": "recon.source", "params": {"key": d["key"]}}}]
        if not m and d["level"] != HINT and not res["lock"]:
            row["_acts"] += [{"label": "按凭证更正", "act": {"name": "recon.mark", "params": {"key": d["key"], "action": "按凭证更正"}}},
                            {"label": "退承运商补证", "act": {"name": "recon.mark", "params": {"key": d["key"], "action": "退承运商补证"}}},
                            {"label": "认可对账表值", "act": {"name": "recon.mark_form", "params": {"key": d["key"]}}}]
        rows.append(row)
    rows.sort(key=lambda r: (r["处理"] != "待处理", {"阻断": 0, "需复核": 1, "提示": 2}[r["级别"]]))
    blocks.append({"type": "table", "title": "差异清单（逐行比对现算；人逐条处理，提示类不阻断）",
                   "columns": ["类型", "级别", "表", "发货编号", "车牌", "凭证 / 应为", "对账表", "说明", "处理"],
                   "rows": rows, "max_rows": 12})
    vrows = []
    for r in vs["rows"]:
        if r["status"] == recon_voucher.STATUS_OK:
            continue
        acts = []
        if r["status"] == recon_voucher.STATUS_PENDING:
            acts.append({"label": "转为电子凭证", "act": {"name": "recon.voucher_convert", "params": {"key": r["row_key"]}}})
        else:
            acts.append({"label": "补登记凭证", "act": {"name": "recon.voucher_form", "params": {"key": r["row_key"]}}})
        vrows.append({"凭证号": r["voucher_id"], "发货编号": r["ship_no"], "车牌": r["plate"], "来源": r["source"],
                      "状态": r["status"], "说明": r["note"] or "",
                      "_tone": "bad" if r["status"] in (recon_voucher.STATUS_MISSING, recon_voucher.STATUS_VOID) else "warn",
                      "_acts": acts})
    if vrows:
        blocks.append({"type": "table", "title": f"电子凭证待处理（{len(vrows)} 行；每笔结算须绑定有效凭证，阻断锁定 / 导出）",
                       "columns": ["凭证号", "发货编号", "车牌", "来源", "状态", "说明"], "rows": vrows, "max_rows": 8})
    elif not vs["ready"]:
        blocks.append({"type": "note", "tone": "warn", "text": recon_voucher.ready_text(vs)})
    else:
        blocks.append({"type": "note", "tone": "ok", "text": "电子凭证已全覆盖：本期结算行均有生效凭证（司机确认记录 / 附件 / 微信群截图转凭证）。"})
    chips = []
    for t in ("用了发货净重", "截位"):
        n_open = sum(1 for d in res["diffs"] if d["type"] == t and d["key"] not in marks)
        if n_open and not res["lock"]:
            chips.append({"label": f"把 {n_open} 行「{t}」按计量口径更正", "act": {"name": "recon.mark_type", "params": {"type": t, "action": "按凭证更正"}}})
    chips += [{"label": f"电子凭证台账（{vs['active']}/{vs['total']}）", "act": {"name": "recon.vouchers", "params": {}}},
              {"label": "结算材料（价税分离）", "act": {"name": "recon.settle", "params": {}}},
              {"label": "处理与复核分工", "act": {"name": "recon.duty", "params": {}}},
              {"label": "钉到看板", "pin": True}]
    blocks.append({"type": "chips", "items": chips})
    links = [{"label": "运输系统 · 财务对账 · 应付账单（模拟）", "url": "/tms.html#bills", "note": "导入、生成、发送由人点"}]
    blocks.append({"type": "links", "title": "到运输系统", "items": links})

    actions = []
    if not res["lock"] and not cnt["open_block"] and not vs["ready"]:
        blocks.insert(0, {"type": "note", "tone": "warn",
                          "text": recon_voucher.ready_text(vs) + "；补齐电子凭证后才能复核锁定（点下方电子凭证逐行转凭证 / 补登记）。"})
    if not res["lock"] and not cnt["open_block"] and vs["ready"] and C.has_perm(ctx["user"], "recon.review"):
        markers = {m["by_user"] for m in marks.values()}
        if ctx["user"] in markers:
            blocks.insert(0, {"type": "note", "tone": "warn", "text": "差异是你处理的，复核锁定须换人（对账主管或另一位对账人）"})
        else:
            actions.append(C.draft_action(
                ctx, "recon.lock", "本岗确认", {"run_id": res["run_id"], "diffs": len(res["diffs"]), "marks": len(marks),
                                               "incl": round(incl, 2)},
                label="复核并锁定本期对账", title="复核锁定",
                question="确认你已逐条看过差异处理结果。锁定后不能再改处理，才能生成运输系统导入文件。",
                rows=[["期间", st["period"]], ["差异", f"{len(res['diffs'])} 处，已处理 {len(marks)} 处"],
                      ["处理人", "、".join(C.uname(u) for u in sorted(markers)) or "—"],
                      ["本期应付（含税）", f"{incl:,.2f} 元 / {tons:.2f} 吨"]], ok_label="确认锁定"))
    if res["lock"] and vs["ready"] and C.has_perm(ctx["user"], "recon.export"):
        live = [b for b in res["bills"] if b["status"] != "已驳回"]
        if not live:
            keep = [x for x in fin if not x["excluded"]]
            actions.append(C.draft_action(
                ctx, "recon.bill_file", "本岗确认", {"run_id": res["run_id"], "rows": len(keep), "incl": round(incl, 2)},
                label="生成运输系统导入文件", title="生成应付账单导入文件",
                question="生成「财务对账-应付账单 · 导入对账数据」用的文件和结算材料。生成后由运营到运输系统里导入、生成账单、发送；智能体不替人点。",
                rows=[["行数", f"{len(keep)} 行（退承运商补证 {len(fin) - len(keep)} 行不进本期）"],
                      ["合计", f"{tons:.2f} 吨 / 含税 {incl:,.2f} 元"]], ok_label="生成文件"))
    return envelope("recon", concl, blocks, data={"table": {"columns": ["类型", "级别", "发货编号", "说明", "处理"], "rows": rows},
                                                  "run_id": res["run_id"]},
                    basis={"rules": ["RECON-011", "RECON-012", "RECON-013", "RECON-014", "RECON-017", "RECON-018", "RECON-019", "POC-33", "POC-34", "POC-85", "POC-86"],
                           "source": [f"承运商对账表 {st['file']}", f"项目台账 {res['ledger']['file']}", tms_sim.LABEL],
                           "read_at": db.now()},
                    status={"diff_levels": {BLOCK: n_block, REVIEW: sum(1 for d in res["diffs"] if d["level"] == REVIEW),
                                            HINT: sum(1 for d in res["diffs"] if d["level"] == HINT)},
                            "by_type": bt, "run_id": res["run_id"],
                            "vouchers": {"total": vs["total"], "active": vs["active"], "pending": vs["pending"],
                                         "missing": vs["missing"], "void": vs["void"], "ready": vs["ready"]}},
                    actions=actions)


# —— 原位操作 ——

def _need() -> dict:
    res = compute()
    if not res:
        raise writes.Denied("没有找到对账表，请先把承运商对账表和台账发进对话")
    return res


def act_diffs(ctx: dict, params: dict) -> dict:
    res = _need()
    ds = [d for d in res["diffs"] if (not params.get("level") or d["level"] == params["level"])
          and (not params.get("open") or (d["key"] not in res["marks"] and d["level"] != HINT))]
    return {"expand": [{"type": "table", "title": f"差异 · {len(ds)} 处", "columns": ["类型", "级别", "发货编号", "车牌", "凭证 / 应为", "对账表", "说明"],
                        "rows": [{"类型": d["type"], "级别": d["level"], "发货编号": d["key"].split("#")[0], "车牌": d["plate"],
                                  "凭证 / 应为": d["ledger"], "对账表": d["stmt"], "说明": d["why"],
                                  "_act": {"name": "recon.source", "params": {"key": d["key"]}},
                                  "_acts": [{"label": "看源数据", "act": {"name": "recon.source", "params": {"key": d["key"]}}}]}
                                 for d in ds], "max_rows": 15}]}


def _mark(res: dict, key: str, action: str, note: str, uid: str) -> None:
    if res["lock"]:
        raise writes.Denied("本期已复核锁定，不能再改处理")
    d = next((x for x in res["diffs"] if x["key"] == key), None)
    if not d:
        raise writes.Denied("这处差异不存在，请刷新")
    if action not in ACTIONS:
        raise writes.Denied("处理方式只能是：" + "、".join(ACTIONS))
    if action == "认可对账表值" and not note.strip():
        raise writes.Denied("认可承运商报值须写理由")
    if action == "按凭证更正" and d["fix"] is None:
        raise writes.Denied("这一行没有凭证值可更正，只能退承运商补证")
    db.x("INSERT OR REPLACE INTO recon_marks VALUES(?,?,?,?,?,?,?)",
         (res["run_id"], key, action, json.dumps(d["fix"]), note, uid, db.now()))
    db.audit(uid, "recon.mark", key, "", {"run": res["run_id"], "action": action, "note": note})


def act_mark(ctx: dict, params: dict) -> dict:
    writes.require(ctx["user"], "recon.review")
    res = _need()
    _mark(res, params["key"], params["action"], (params.get("values") or {}).get("note", params.get("note", "")), ctx["user"])
    d = next(x for x in res["diffs"] if x["key"] == params["key"])
    return {"expand": [{"type": "note", "text": f"已记：{d['key'].split('#')[0]} {d['type']} → {params['action']}"
                                                f"（处理人记为你，复核须换人）。"}] + _remaining()}


def _remaining() -> list[dict]:
    """处理一处后，原位给出还没处理的差异，接着点。"""
    res = compute()
    ds = [d for d in res["diffs"] if d["key"] not in res["marks"] and d["level"] != HINT]
    if not ds:
        return [{"type": "note", "text": "阻断与需复核的差异已全部处理。请对账主管（或另一位对账人）在对话里说「复核宏润这期对账」锁定，锁定后生成运输系统导入文件。"}]
    return [{"type": "table", "title": f"还剩 {len(ds)} 处待处理", "columns": ["类型", "级别", "发货编号", "车牌", "凭证 / 应为", "对账表", "说明"],
             "rows": [{"类型": d["type"], "级别": d["level"], "发货编号": d["key"].split("#")[0], "车牌": d["plate"],
                       "凭证 / 应为": d["ledger"], "对账表": d["stmt"], "说明": d["why"], "_tone": "bad" if d["level"] == BLOCK else "warn",
                       "_act": {"name": "recon.source", "params": {"key": d["key"]}},
                       "_acts": [{"label": "看源数据", "act": {"name": "recon.source", "params": {"key": d["key"]}}}]
                       + ([] if d["fix"] is None else [{"label": "按凭证更正", "act": {"name": "recon.mark", "params": {"key": d["key"], "action": "按凭证更正"}}}])
                       + [{"label": "退承运商补证", "act": {"name": "recon.mark", "params": {"key": d["key"], "action": "退承运商补证"}}},
                          {"label": "认可对账表值", "act": {"name": "recon.mark_form", "params": {"key": d["key"]}}}]}
                      for d in ds], "max_rows": 8}]


def act_mark_form(ctx: dict, params: dict) -> dict:
    return {"expand": [{"type": "form", "title": f"认可对账表值：{params['key'].split('#')[0]}（须写理由）",
                        "fields": [{"key": "note", "label": "理由", "value": "", "placeholder": "例：承运商出具补充磅单，经项目部确认"}],
                        "submit": {"label": "记下理由并认可", "act": "recon.mark"},
                        "params": {"key": params["key"], "action": "认可对账表值"}}]}


def act_mark_type(ctx: dict, params: dict) -> dict:
    writes.require(ctx["user"], "recon.review")
    res = _need()
    ds = [d for d in res["diffs"] if d["type"] == params["type"] and d["key"] not in res["marks"]]
    for d in ds:
        _mark(res, d["key"], params["action"], "", ctx["user"])
        # 同一行的「与台账不一致」随之按同一更正值处理
        twin = f"{d['key'].split('#')[0]}#ledger"
        if twin in {x["key"] for x in res["diffs"]} and twin not in res["marks"]:
            _mark(res, twin, params["action"], "", ctx["user"])
    return {"expand": [{"type": "note", "text": f"已把 {len(ds)} 行「{params['type']}」按计量口径更正（同一行的「与台账不一致」一并按应为值处理）。"
                                                f"每行仍可在差异清单里看到处理人与时间。"}] + _remaining()}


def act_settle(ctx: dict, params: dict) -> dict:
    res = _need()
    fin = [x for x in _final(res) if not x["excluded"]]
    by_spec: dict[str, dict] = defaultdict(lambda: {"qty": 0.0, "incl": 0.0, "n": 0, "goods": ""})
    for x in fin:
        s = by_spec[str(x["spec"])]
        s["qty"] += x["final_weight"]
        s["incl"] += x["final_amount"]
        s["n"] += 1
        s["goods"] = x["goods"]
    price = fin[0]["price"] if fin else 0
    rows = []
    tot = {"qty": 0.0, "incl": 0.0, "tax": 0.0, "excl": 0.0}
    for spec, s in by_spec.items():
        sv = split_vat(s["incl"])
        rows.append({"规格": spec, "货物": s["goods"], "车次": s["n"], "数量（吨）": f"{_d(s['qty']):.2f}", "含税单价": f"{price}",
                     "含税金额": f"{sv['incl']:,.2f}", "不含税金额": f"{sv['excl']:,.2f}", "税额（9%）": f"{sv['tax']:,.2f}"})
        for k in ("incl", "tax", "excl"):
            tot[k] += sv[k]
        tot["qty"] += s["qty"]
    carrier_incl = sum(float(sm["incl"]) for sm in res["stmt"]["summary"])
    rows.append({"规格": "合计", "货物": "", "车次": len(fin), "数量（吨）": f"{_d(tot['qty']):.2f}", "含税单价": "",
                 "含税金额": f"{tot['incl']:,.2f}", "不含税金额": f"{tot['excl']:,.2f}", "税额（9%）": f"{tot['tax']:,.2f}"})
    return {"expand": [
        {"type": "table", "title": "结算材料（按处理后的结算重量现算；价税分离：税额 = 含税 × 9% ÷ 1.09，四舍五入到分）",
         "columns": ["规格", "货物", "车次", "数量（吨）", "含税单价", "含税金额", "不含税金额", "税额（9%）"], "rows": rows},
        {"type": "kv", "title": "与承运商汇总对照", "items": [
            ["承运商汇总含税合计", f"{carrier_incl:,.2f} 元"], ["处理后含税合计", f"{tot['incl']:,.2f} 元"],
            ["差额", f"{tot['incl'] - carrier_incl:+,.2f} 元（来自已处理的差异；退补证行不进本期）"],
            ["说明", "金额为对账口径的结算值，付款以运输系统账单确认与收票为准；收票支付不由智能体处理"]]}]}


def act_duty(ctx: dict, params: dict) -> dict:
    return {"expand": [{"type": "kv", "title": "对账报账：人做什么、AI 做什么、运输系统里谁点", "items": [
        ["① 发表", "对账人把承运商对账表、项目台账（Excel）发进对话或放进「星港物流收件夹/对账」"],
        ["② AI 比对", "读表、按项目计量口径重算每行结算重量与金额、对照台账（凭证值）与运输系统（系统值），出差异清单"],
        ["③ 人处理", "对账人逐条：按凭证更正 / 退承运商补证 / 认可对账表值（须写理由）；同类可一键按口径更正"],
        ["④ 换人复核", "对账主管（不是处理差异的人，也不是本批回单确认人）复核锁定"],
        ["⑤ AI 出文件", "生成运输系统「应付账单 · 导入对账数据」文件 + 结算材料（价税分离）"],
        ["⑥ 运输系统里人点", "运营：导入对账数据 → 生成账单 → 发送；承运商：应收账单确认 / 驳回"],
        ["⑦ AI 读回", "每次问「对账」都读回账单状态；驳回则回到差异处理"],
        ["不碰", "收票、支付；不替人点运输系统里的生成、发送、确认"]]}]}


# —— 看源数据（POC-41，只读）——

STMT_COLS = [("seq", "序号"), ("ship_date", "发货日期"), ("sign_date", "签收日期"), ("ship_no", "发货编号"), ("sign_no", "签收编号"),
             ("plate", "车牌"), ("goods", "货物"), ("spec", "规格"), ("weight", "结算重量（吨）"), ("price", "单价（元/吨）"),
             ("amount", "金额（元）")]
LEDGER_COLS = [("no", "石场发货编号"), ("plate", "车牌号"), ("ship_date", "发货日期"), ("sign_no", "标段签收编号"),
               ("out_gross", "出库毛重"), ("out_net", "出库净重（发货净重）"), ("proj_gross", "项目毛重"), ("proj_net", "项目净重"),
               ("deduct", "扣重"), ("sign", "应签收实重")]


def _v(x: Any, label: str = "") -> str:
    if x is None or x == "":
        return "（空）"
    if "日期" in label and isinstance(x, (int, float)) and 30000 < x < 80000:
        return (date(1899, 12, 30) + timedelta(days=int(x))).isoformat()
    if isinstance(x, float):
        return f"{x:g}"
    return str(x)


def act_source(ctx: dict, params: dict) -> dict:
    res = _need()
    key = params["key"]
    d = next((x for x in res["diffs"] if x["key"] == key), None)
    if not d:
        raise writes.Denied("这处差异不存在，请刷新")
    st, led = res["stmt"], res["ledger"]
    m = res["marks"].get(key)
    head = {"type": "note", "tone": "warn" if not m else "",
            "text": f"{d['type']}（{d['level']}）：{d['why']}。" + (f"已处理：{m['action']}（{C.uname(m['by_user'])}）" if m else "还没处理")}
    if key == "sum#seq":
        return {"expand": [head, {"type": "table", "title": f"承运商对账表 · {st['file']} · 汇总原行",
                                  "columns": ["工作表", "第几行", "序号", "货物", "规格", "数量", "含税金额"],
                                  "rows": [{"工作表": x["sheet"], "第几行": x["row"], "序号": _v(x["seq"]), "货物": _v(x["goods"]),
                                            "规格": _v(x["spec"]), "数量": _v(x["qty"]), "含税金额": _v(x["incl"])}
                                           for x in st["summary"]]}]}
    if key.startswith("sum#"):
        spec = key.split("#")[1]
        sm = next((x for x in st["summary"] if str(x["spec"]).replace("mm", "") == spec), None)
        mine = [r for r in st["rows"] if str(r["spec"]).replace("mm", "") == spec]
        blocks = [head]
        if sm:
            blocks.append({"type": "kv", "title": f"承运商对账表 · {st['file']} · 工作表「{sm['sheet']}」第 {sm['row']} 行（汇总原行）",
                           "items": [["序号", _v(sm["seq"])], ["货物", _v(sm["goods"])], ["规格", _v(sm["spec"])], ["数量", _v(sm["qty"])],
                                     ["单价", _v(sm["price"])], ["不含税金额", _v(sm["excl"])], ["税率", _v(sm["rate"])],
                                     ["税额", _v(sm["tax"])], ["含税金额", _v(sm["incl"])]]})
        if mine:
            q, a = sum(r["weight"] for r in mine), sum(r["amount"] for r in mine)
            sv = split_vat(float(sm["incl"])) if sm else None
            rows = [{"步骤": "明细合计数量", "公式": "该规格各行结算重量相加", "本轮代入": f"{len(mine)} 行（第 {mine[0]['row']}–{mine[-1]['row']} 行）",
                     "结果": f"{_d(q):.2f} 吨"},
                    {"步骤": "明细合计金额", "公式": "该规格各行金额相加", "本轮代入": f"{len(mine)} 行", "结果": f"{_d(a):,.2f} 元"}]
            if sv:
                rows.append({"步骤": "税额（价税分离）", "公式": "含税 × 9% ÷ (1 + 9%)，四舍五入到分",
                             "本轮代入": f"{sm['incl']} × 0.09 ÷ 1.09", "结果": f"{sv['tax']:.2f} 元（汇总写 {sm['tax']}）"})
            blocks.append({"type": "table", "title": "按明细重算", "columns": ["步骤", "公式", "本轮代入", "结果"], "rows": rows})
        return {"expand": blocks}
    no = key.split("#")[0]
    r = next((x for x in st["rows"] if x["ship_no"] == no), None)
    blocks = [head]
    if r:
        blocks.append({"type": "kv", "title": f"承运商对账表 · {st['file']} · 工作表「{r['sheet']}」第 {r['row']} 行",
                       "items": [[lbl, _v(r[k], lbl)] for k, lbl in STMT_COLS]})
    L = led["rows"].get(no)
    if L:
        blocks.append({"type": "kv", "title": f"项目台账 · {led['file']} · 工作表「{led['sheet']}」第 {L['_row']} 行",
                       "items": [[lbl, _v(L[k], lbl)] for k, lbl in LEDGER_COLS]})
        expect = _d(float(L["proj_net"]) - float(L["deduct"] or 0), res["rule"]["digits"])
        calc = [{"步骤": "结算重量（计量口径）", "公式": res["rule"]["text"].split("，")[0],
                 "本轮代入": f"{_v(L['proj_net'])} − {_v(L['deduct'] or 0)}", "结果": f"{expect:.2f} 吨"}]
        if r:
            calc += [{"步骤": "对账表报的重量", "公式": "对账表「结算重量」列原值", "本轮代入": "—", "结果": f"{r['weight']:.2f} 吨"},
                     {"步骤": "差", "公式": "报值 − 应为", "本轮代入": f"{r['weight']:.2f} − {expect:.2f}",
                      "结果": f"{_d(r['weight'] - expect):+.2f} 吨"},
                     {"步骤": "应付金额", "公式": "结算重量 × 单价，四舍五入到分", "本轮代入": f"{expect:.2f} × {r['price']:g}",
                      "结果": f"{_d(expect * r['price']):,.2f} 元（对账表写 {_v(r['amount'])}）"}]
        blocks.append({"type": "table", "title": "按计量口径重算", "columns": ["步骤", "公式", "本轮代入", "结果"], "rows": calc})
    else:
        blocks.append({"type": "note", "tone": "warn",
                       "text": f"项目台账 {led['file'] or '（未提供）'} 的 {len(led['rows'])} 个车次里查不到发货编号 {no}"})
    p = res["sys_rows"].get(no)
    blocks.append({"type": "kv", "title": "运输系统 · 应付费用明细（系统值）",
                   "items": [["运单 / 发货编号", no], ["是否匹配计费规则", "是" if p["rule_matched"] else "否"],
                             ["预计运费", f"{p['est_fee']:,.2f} 元" if p["est_fee"] else "0"],
                             ["签收重量", f"{p['sign_kg'] / 1000:.2f} 吨" if p["sign_kg"] else "（空）"]] if p else
                            [["运单 / 发货编号", no], ["系统值", "运输系统应付费用明细里没有这一趟（测试环境只有 1 单 1 运单，联调须造数）"]]})
    return {"expand": blocks}


@writes.register("recon.lock")
def exec_lock(snap: dict, uid: str, ctx: dict) -> dict:
    res = _need()
    if res["run_id"] != snap["run_id"]:
        raise writes.Denied("对账表已换，请重新对账")
    if _counts(res)["open_block"]:
        raise writes.Denied("还有阻断差异没处理")
    if uid in {m["by_user"] for m in res["marks"].values()}:
        raise writes.Denied("差异是你处理的，复核须换人")
    from . import recon_voucher
    fin = _final(res)
    vs = recon_voucher.ready(res, {x["ship_no"] for x in fin if not x["excluded"]})
    voucher_ops = {r["confirmed_by"] for r in vs["rows"] if r["confirmed_by"] and r["confirmed_by"] != "system"}
    if uid in voucher_ops:
        raise writes.Denied("本期电子凭证是你补录 / 转凭证的，复核锁定须换人（职责分离）")
    db.x("INSERT OR REPLACE INTO recon_locks VALUES(?,?,?,?,?)", (snap["run_id"], uid, ctx.get("note", ""), db.now(), ctx["draft_id"]))
    return {"summary": f"本期对账已复核锁定（{len(res['diffs'])} 处差异、{len(res['marks'])} 处处理在案）；可以生成运输系统导入文件",
            "module": "recon"}


IMPORT_COLS = ["运单号/发货编号", "签收编号", "车牌号", "发货日期", "签收日期", "货物", "规格", "装货重量（吨）", "签收重量（吨）",
               "结算重量（吨）", "含税单价（元/吨）", "预计应付（元）", "调整说明"]


@writes.register("recon.bill_file")
def exec_bill_file(snap: dict, uid: str, ctx: dict) -> dict:
    res = _need()
    if not res["lock"]:
        raise writes.Denied("还没复核锁定")
    fin = [x for x in _final(res) if not x["excluded"]]
    from . import recon_voucher
    vs = recon_voucher.ready(res, {x["ship_no"] for x in fin})
    vby = {r["row_key"]: r for r in vs["rows"]}
    out = db.DB_PATH.parent / "exports"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"应付账单导入_{res['run_id']}_{ctx['draft_id']}.xlsx"
    rows = [IMPORT_COLS]
    for x in fin:
        L = x["ledger"] or {}
        rows.append([x["ship_no"], x["sign_no"], x["final_plate"], x["ship_date"], x["sign_date"], x["goods"], x["spec"],
                     L.get("out_net"), L.get("proj_net"), x["final_weight"], x["price"], x["final_amount"], "；".join(x["notes"])])
    incl = round(sum(x["final_amount"] for x in fin), 2)
    tons = round(sum(x["final_weight"] for x in fin), 2)
    sv = split_vat(incl)
    st = res["stmt"]
    vrows = [["凭证号", "发货编号", "车牌", "来源", "状态", "附件 / 凭证索引", "确认人", "确认时间"]]
    for x in fin:
        v = vby.get(x["ship_no"])
        vrows.append([v["voucher_id"] if v else "—", x["ship_no"], x["final_plate"],
                      v["source"] if v else "—", v["status"] if v else "缺失",
                      v["attachment"] if v and v["attachment"] else "—",
                      C.uname(v["confirmed_by"]) if v and v["confirmed_by"] else "—",
                      v["confirmed_at"] if v and v["confirmed_at"] else "—"])
    X.write(path, {"导入对账数据": rows, "电子凭证清单": vrows,
                   "结算材料": [["项目", "值"], ["承运单位", st["carrier"]], ["合同编号", st["contract"]],
                                ["结算周期", st["period"]], ["车次", len(fin)], ["数量（吨）", tons],
                                ["含税金额（元）", sv["incl"]], ["不含税金额（元）", sv["excl"]], ["税额（元）", sv["tax"]],
                                ["复核人", C.uname(res["lock"]["reviewer"])], ["电子凭证清单行数", len(fin)]]})
    db.kv_set(f"bill_file:{res['run_id']}", {"path": str(path), "rows": len(fin), "tons": tons, "incl": incl,
                                             "vouchers": len(fin),
                                             "period": st["period"], "carrier": st["carrier"], "project": st["project"],
                                             "by": uid, "at": db.now()})
    return {"summary": f"已生成运输系统导入文件（{len(fin)} 行，{tons:.2f} 吨，含税 {incl:,.2f} 元），附「电子凭证清单」{len(fin)} 行和结算材料；"
                       f"请运营到运输系统「财务对账-应付账单」点「导入对账数据」",
            "rows": [["文件", path.name], ["含税 / 不含税 / 税额", f"{sv['incl']:,.2f} / {sv['excl']:,.2f} / {sv['tax']:,.2f} 元"],
                     ["电子凭证清单", f"{len(fin)} 行（随导入文件一起导出，供财务审计）"]],
            "links": [{"label": "到运输系统导入对账数据", "url": "/tms.html#bills", "note": "导入、生成账单、发送由运营点"}],
            "module": "recon"}


def pending_file(run_id: str) -> Optional[dict]:
    return db.kv_get(f"bill_file:{run_id}")


ACTS = {"recon.source": act_source, "recon.diffs": act_diffs, "recon.mark": act_mark, "recon.mark_form": act_mark_form, "recon.mark_type": act_mark_type,
        "recon.settle": act_settle, "recon.duty": act_duty}
