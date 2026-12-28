"""公式代入（POC-26 · DD-POC-26）：按引擎同一组原表参数逐项写出「公式 → 代入 → 结果 → 出处」。

测算当时生成、存进快照；每一项都与引擎输出比对，对不上的行标 ok=False，界面不展示数字。
本文件不改引擎、不改黄金数，只做可读展开。
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Optional

SRC_SHEET = "甲方原表《五车两路线四组合》"
SRC_GUESS = "推定（原表没有，可在右侧条件改）"
SRC_TURN = "本轮条件"
SRC_MINE = "你在右侧栏改的"


def _src(chg: dict, keys: tuple, base: str) -> str:
    """改过的参数在出处里写明「你在右侧栏改的（原表 X）」。"""
    hit = [k for k in keys if k in (chg or {})]
    if not hit:
        return base
    return base + "；" + "、".join(f"{CHG_NAME.get(k, k)}为{SRC_MINE}（原{'推定' if k in GUESS_KEYS else '表'} {chg[k]}）" for k in hit)


CHG_NAME = {"out_km": "去程里程", "wage_t": "去程吨工资", "out_toll": "去程通行费", "kwh_loaded": "重载电耗",
            "kwh_empty": "空驶电耗", "elec_price": "电价", "maint_per_km": "维保单价", "other": "其他",
            "days_per_month": "每月出车天数", "dep_years": "折旧年限", "loan_rate": "贷款利率",
            "empty_km": "空返里程", "empty_toll": "空返通行费", "tpd_empty": "空返日均趟数",
            "back_wage_t": "回程吨工资", "liuqi_price": "柳汽单价", "shaanqi_price": "陕汽单价",
            "trailer_price": "挂车单价", "residual": "残值率", "battery_rent": "电池月租",
            "battery_base_kwh": "电池包月基础电量", "over_kwh_price": "超量电费单价", "liuqi_ins": "柳汽年保险",
            "shaanqi_ins": "陕汽年保险", "mgmt_year_50": "管理费"}
GUESS_KEYS = ("empty_km", "empty_toll", "tpd_empty")
FIXED_KEYS = ("liuqi_price", "shaanqi_price", "trailer_price", "residual", "battery_rent", "battery_base_kwh",
              "over_kwh_price", "liuqi_ins", "shaanqi_ins", "mgmt_year_50", "days_per_month", "dep_years", "loan_rate")


def _s5(x: Any) -> str:
    return format(Decimal(str(x)).normalize(), "f")


def _f(x: Any, n: int = 2) -> str:
    d = Decimal(str(x))
    q = Decimal(1) if n == 0 else Decimal("0." + "0" * (n - 1) + "1")
    return f"{d.quantize(q):,}".replace(",", "")


def _row(key: str, name: str, formula: str, subs: str, result: Any, unit: str, source: str,
         engine: Any = None, n: int = 2) -> dict:
    ok = engine is None or Decimal(str(engine)) == Decimal(str(result))
    return {"key": key, "name": name, "formula": formula, "subs": subs, "result": _f(result, n), "unit": unit,
            "source": source, "ok": ok, "engine": None if engine is None else str(engine)}


# —— 经营测算：保本价倒推 ——

def _legs(EB, lane: dict, p: dict, r: dict) -> tuple[list, list]:
    o, b = lane["out"], lane["back"]
    D = EB.D
    out_leg = {"name": "去程（重载）", "km": o["km"], "tons": D(p["tons"]), "wage_t": o["wage_t"], "toll": o["toll"],
               "toll_jtt": o["toll_jtt"]}
    e_toll_given = p.get("empty_toll") not in (None, "")
    ret_empty = {"name": "空车返回", "km": D(r["empty_km"]), "tons": D(0), "wage_t": D(0), "toll": D(r["empty_toll"]),
                 "toll_jtt": D(0) if e_toll_given else o["toll_jtt"]}
    back = [
        out_leg,
        {"name": "空放调度", "km": b["empty_before"], "tons": D(0), "wage_t": D(0), "toll": D(0), "toll_jtt": D(0)},
        {"name": f"回程（{b['name']}）", "km": b["km"], "tons": b["tons"], "wage_t": b["wage_t"], "toll": D(0), "toll_jtt": D(0)},
        {"name": "回场空驶", "km": b["empty_after"], "tons": D(0), "wage_t": D(0), "toll": b["toll"], "toll_jtt": b["toll_jtt"]},
    ]
    return [out_leg, ret_empty], back


def _fixed_parts(EB, tpd: Any, kwh: Any, chg: Optional[dict] = None) -> tuple[list[dict], dict]:
    c, D, rnd = EB.COMMON, EB.D, EB.rnd
    FL, FS, F = EB.FLEET_L, EB.FLEET_S, EB.FLEET
    trips_m = rnd(D(tpd) * c["days_per_month"], 2)
    trips_y = rnd(trips_m * 12, 1)
    total = trips_y * F
    month_kwh = rnd(D(kwh) * D(tpd) * c["days_per_month"], 0)
    inv = EB._fleet_invest()
    dep = rnd(inv * (1 - c["residual"]) / c["dep_years"], 2)
    base_rent = rnd(c["battery_rent"] * 12 * F / 10000, 2)
    over = max(D(0), month_kwh - c["battery_base_kwh"])
    over_rent = rnd(over * c["over_kwh_price"] * 12 * F / 10000, 2)
    battery = rnd(base_rent + over_rent, 2)
    ins = rnd((c["liuqi_ins"] * FL + c["shaanqi_ins"] * FS) / 10000, 2)
    iot = rnd(D(600) * F / 10000, 2)
    mon = rnd((D(150) * F + D(180000) * F / 50) / 10000, 2)
    mgmt = rnd(c["mgmt_year_50"] * F / c["fleet_base"], 2)
    intr = rnd(inv * c["loan_rate"], 2)
    per = lambda w: w * 10000 / total
    rows = [
        _row("trips", "年趟数（全车队）", "日趟数 × 每月天数 → 月趟数；× 12 → 年趟数/车；× 车数",
             f"{_f(tpd)} × {_f(c['days_per_month'], 0)} = {_f(trips_m)}；× 12 = {_f(trips_y, 1)}；× {F} = {_f(total, 1)}",
             total, "圈/年", _src(chg, ("days_per_month", "tpd_empty"), SRC_SHEET + f"（日趟数、每月 {_f(c['days_per_month'], 0)} 天、{F} 台车）"), n=1),
        _row("invest", "车队投资", "Σ 车数 × 单价 +（车数 × 单价 ÷ 1.13 × 10% × 50%）购置税",
             f"柳汽 {FL} × {_f(c['liuqi_price'], 3)} + 陕汽 {FS} × {_f(c['shaanqi_price'], 3)} + 挂车 {F} × {_f(c['trailer_price'], 2)}（各加购置税）",
             inv, "万元", _src(chg, ("liuqi_price", "shaanqi_price", "trailer_price"), SRC_SHEET)),
        _row("dep", "折旧", "车队投资 ×（1 − 残值率）÷ 折旧年限 ÷ 年总趟数",
             f"{_f(inv)} × {_s5(1 - c['residual'])} ÷ {_s5(c['dep_years'])} = {_f(dep)} 万/年；× 10000 ÷ {_f(total, 1)}",
             per(dep), "元/圈",
             _src(chg, ("dep_years", "residual"), SRC_SHEET + f"（残值率 {_s5(c['residual'] * 100)}%）")),
        _row("battery", "电池租金", "（电池月租 × 12 × 车数 + max(0, 月电量 − 包月基础电量) × 超量电费单价 × 12 × 车数）÷ 10000 ÷ 年总趟数",
             f"月电量 {_f(kwh, 0)} × {_f(tpd)} × {_f(c['days_per_month'], 0)} = {_f(month_kwh, 0)} 度；"
             f"基础 {_s5(c['battery_rent'])} × 12 × {F} ÷ 10000 = {_f(base_rent)}；"
             f"超额 max(0, {_f(month_kwh, 0)} − {_s5(c['battery_base_kwh'])}) × {_s5(c['over_kwh_price'])} × 12 × {F} ÷ 10000 = {_f(over_rent)}；"
             f"合计 {_f(battery)} 万/年；× 10000 ÷ {_f(total, 1)}",
             per(battery), "元/圈", _src(chg, ("battery_rent", "battery_base_kwh", "over_kwh_price", "days_per_month"), SRC_SHEET)),
        _row("insurance", "保险", f"（柳汽年保险 × {FL} + 陕汽年保险 × {FS}）÷ 10000 ÷ 年总趟数",
             f"（{_f(c['liuqi_ins'])} × {FL} + {_f(c['shaanqi_ins'])} × {FS}）÷ 10000 = {_f(ins)} 万/年；× 10000 ÷ {_f(total, 1)}",
             per(ins), "元/圈", _src(chg, ("liuqi_ins", "shaanqi_ins"), SRC_SHEET)),
        _row("iot", "IoT", "600 × 车数 ÷ 10000 ÷ 年总趟数", f"600 × {F} ÷ 10000 = {_f(iot)} 万/年；× 10000 ÷ {_f(total, 1)}",
             per(iot), "元/圈", SRC_SHEET),
        _row("monitor", "监控外包", "（150 × 车数 + 180000 × 车数 ÷ 50）÷ 10000 ÷ 年总趟数",
             f"（150 × {F} + 180000 × {F} ÷ 50）÷ 10000 = {_f(mon)} 万/年；× 10000 ÷ {_f(total, 1)}", per(mon), "元/圈", SRC_SHEET),
        _row("mgmt", "管理费", f"{_s5(c['fleet_base'])} 台车年管理费 × 车数 ÷ {_s5(c['fleet_base'])} ÷ 年总趟数",
             f"{_s5(c['mgmt_year_50'])} × {F} ÷ {_s5(c['fleet_base'])} = {_f(mgmt)} 万/年；× 10000 ÷ {_f(total, 1)}", per(mgmt), "元/圈",
             _src(chg, ("mgmt_year_50",), SRC_SHEET)),
        _row("interest", "利息", "车队投资 × 贷款利率 ÷ 年总趟数",
             f"{_f(inv)} × {_s5(c['loan_rate'] * 100)}% = {_f(intr)} 万/年；× 10000 ÷ {_f(total, 1)}", per(intr), "元/圈",
             _src(chg, ("loan_rate",), SRC_SHEET)),
    ]
    sums = {"total_trips": total, "dep": dep, "battery": battery, "ins": ins, "iot": iot, "mon": mon, "mgmt": mgmt,
            "intr": intr, "fixed": per(dep + battery + ins + iot + mon + mgmt + intr), "mi": per(mgmt) + per(intr)}
    return rows, sums


def _cycle_rows(EB, legs: list, tpd: Any, mode: int, ep: Any, oth: Any, cc: dict, label: str,
                chg: Optional[dict] = None) -> dict:
    c, D, rnd = EB.COMMON, EB.D, EB.rnd
    loaded = [l for l in legs if l["tons"] > 0]
    empty = [l for l in legs if l["tons"] == 0]
    lkm = rnd(sum((l["km"] for l in loaded), D(0)), 1)
    ekm = rnd(sum((l["km"] for l in empty), D(0)), 1)
    km = rnd(lkm + ekm, 1)
    kwh = rnd(lkm * c["kwh_loaded"] + ekm * c["kwh_empty"], 0)
    wage = rnd(sum((l["tons"] * l["wage_t"] for l in legs), D(0)), 2)
    toll = rnd(sum((l["toll"] - l["toll_jtt"] * D(mode) for l in legs), D(0)), 2)
    elec = rnd(kwh * D(ep), 2)
    maint = rnd(km * c["maint_per_km"], 2)
    plus = lambda ls, fn: " + ".join(fn(l) for l in ls) or "0"
    fixed_rows, fs = _fixed_parts(EB, tpd, kwh, chg)
    toll_formula = "Σ 各段（全额通行费 − 星联交通路段 × 缴费情形）" + ("；情形Ⅱ 只缴非星联交通" if mode else "；情形Ⅰ 全额缴纳")
    rows = {
        "km": _row("km", "里程", "重载公里 + 空驶公里",
                   f"重载（{plus(loaded, lambda l: _f(l['km']))}）= {_f(lkm, 1)} + 空驶（{plus(empty, lambda l: _f(l['km']))}）= {_f(ekm, 1)}",
                   km, "km", _src(chg, ("out_km", "empty_km"), SRC_SHEET + "；空车返回里程为" + SRC_GUESS), cc["km"], n=1),
        "kwh": _row("kwh", "电量", "重载公里 × 重载电耗 + 空驶公里 × 空驶电耗",
                    f"{_f(lkm, 1)} × {_f(c['kwh_loaded'])} + {_f(ekm, 1)} × {_f(c['kwh_empty'])}", kwh, "度",
                    _src(chg, ("kwh_loaded", "kwh_empty", "out_km", "empty_km"), SRC_SHEET + "（重载、空驶电耗）"), cc["kwh"], n=0),
        "wage": _row("wage", "司机工资", "Σ 各重载段 实载吨 × 吨工资",
                     plus(loaded, lambda l: f"{_f(l['tons'], 0)} 吨 × {_f(l['wage_t'])}"), wage, "元",
                     _src(chg, ("wage_t", "back_wage_t") if len(loaded) > 1 else ("wage_t",), SRC_SHEET + "（吨工资）；去程实载为" + SRC_TURN), cc["wage"]),
        "toll": _row("toll", "通行费", toll_formula,
                     plus([l for l in legs if l["toll"]], lambda l: f"{l['name']} {_f(l['toll'])}" + (f" − {_f(l['toll_jtt'])}" if mode and l["toll_jtt"] else "")),
                     toll, "元", _src(chg, ("out_toll", "empty_toll"), SRC_SHEET + "（收费路段）；空车返回通行费为" + SRC_GUESS), cc["toll"]),
        "elec": _row("elec", "充电", "电量 × 电价", f"{_f(kwh, 0)} 度 × {_f(ep)} 元/度", elec, "元",
                     (f"电价为{SRC_MINE}（原表暂定 0.75）" if "elec_price" in (chg or {}) else "电价按原表暂定 0.75 元/度"), cc["elec"]),
        "maint": _row("maint", "维保", "里程 × 维保单价", f"{_f(km, 1)} × {_s5(c['maint_per_km'])}", maint, "元",
                      _src(chg, ("maint_per_km",), SRC_SHEET), cc["maint"]),
        "other": _row("other", "其他", "本轮另加的每圈费用", f"{_f(oth)}", D(oth), "元",
                      SRC_MINE if "other" in (chg or {}) else "原表没有这项，默认 0", cc["other"]),
        "fixed_trip": _row("fixed_trip", "固定成本摊销", "（折旧 + 电池租金 + 保险 + IoT + 监控 + 管理费 + 利息）万元/年 × 10000 ÷ 年总趟数",
                           f"（{_f(fs['dep'])} + {_f(fs['battery'])} + {_f(fs['ins'])} + {_f(fs['iot'])} + {_f(fs['mon'])} + {_f(fs['mgmt'])} + {_f(fs['intr'])}）× 10000 ÷ {_f(fs['total_trips'], 1)}",
                           rnd(fs["fixed"], 2), "元", _src(chg, FIXED_KEYS, SRC_SHEET), cc["fixed_trip"]),
    }
    tax = rnd(wage + toll + elec + maint + D(oth) + fs["fixed"], 2)
    rows["cycle_tax"] = _row("cycle_tax", "一圈含税成本", "司机工资 + 通行费 + 充电 + 维保 + 其他 + 固定成本摊销",
                             f"{_f(wage)} + {_f(toll)} + {_f(elec)} + {_f(maint)} + {_f(oth)} + {_f(fs['fixed'])}",
                             tax, "元", "以上各项", cc["cycle_tax"])
    return {"label": label, "items": rows, "fixed": fixed_rows, "fixed_ok": rows["fixed_trip"]["ok"]}


def _rstar_rows(EB, cc: dict, tag: str, rev_ex: Any) -> list[dict]:
    rnd = EB.rnd
    s, v, st = EB.SUR, EB.VAT_OUT, EB.STAMP
    r = EB.breakeven_rev_ex(cc)
    return [
        _row(f"c_ex_{tag}", "不含税成本", "Σ 各科目含税 ÷（1 + 科目税率）+ 其他（折旧、电池、维保 13%；保险、IoT、监控 6%；充电、工资 9%；通行费 3%）",
             "按上面一圈各项逐科目价税分离", rnd(cc["cost_ex"], 2), "元", SRC_SHEET + "（科目税率）"),
        _row(f"in_vat_{tag}", "进项税", "Σ 科目税率 × 不含税金额", "按科目逐项", rnd(cc["input_vat"], 2), "元", SRC_SHEET),
        _row(f"mi_{tag}", "管理费 + 利息（每圈）", "（管理费 + 利息）万元/年 × 10000 ÷ 年总趟数", "见固定成本摊销下一层",
             rnd(cc["mi"], 2), "元", SRC_SHEET),
        _row(f"rstar_{tag}", "保本收入 R*（不含税）",
             "利润 = R − 成本 − 附加 − 管理费 − 利息 = 0；附加 = 12% × (9% × R − 进项) + 0.03% × (R + 成本) → R* = (成本 × 1.0003 + 管理利息 − 12% × 进项) ÷ (1 − 12% × 9% − 0.03%)",
             f"({_f(cc['cost_ex'])} × 1.0003 + {_f(cc['mi'])} − 12% × {_f(cc['input_vat'])}) ÷ (1 − {_f(s * v, 4)} − {_f(st, 4)})",
             rnd(r, 2), "元/圈", SRC_SHEET + "（销项 9%、附加 12%、印花 0.03%）", rev_ex),
    ]


def breakeven_trace(EB, p: dict, r: dict, chg: Optional[dict] = None) -> dict:
    lane = EB.LANES[p["lane"]]
    D, rnd = EB.D, EB.rnd
    mode, ep, oth = int(p.get("toll_mode") or 0), p.get("elec_price") or "0.75", p.get("other") or 0
    legs_e, legs_b = _legs(EB, lane, p, r)
    cc_e = EB.cycle_cost(legs_e, D(r["tpd_empty"]), mode, D(ep), D(oth))
    cc_b = EB.cycle_cost(legs_b, lane["trips_per_day_full"], mode, D(ep), D(oth))
    eng_e = {k: r["cycle_empty"][k] for k in r["cycle_empty"]}
    eng_b = {k: r["cycle_back"][k] for k in r["cycle_back"]}
    empty = _cycle_rows(EB, legs_e, r["tpd_empty"], mode, ep, oth, eng_e, "空返一圈", chg)
    back = _cycle_rows(EB, legs_b, lane["trips_per_day_full"], mode, ep, oth, eng_b, "回货一圈", chg)
    full_km = lane["out"]["km"] + lane["back"]["empty_before"] + lane["back"]["km"] + lane["back"]["empty_after"]
    if "tpd_empty" in (chg or {}):
        empty["tpd"] = _row("tpd", "空返日均趟数", "你在右侧栏直接填的", f"原推定 {chg['tpd_empty']}，改成 {_f(r['tpd_empty'])}",
                            r["tpd_empty"], "圈/天", f"{SRC_MINE}（原推定 {chg['tpd_empty']}）")
    else:
        empty["tpd"] = _row("tpd", "空返日均趟数", "原表整圈日趟数 × 整圈里程 ÷（去程 + 空返里程）",
                            f"{_f(lane['trips_per_day_full'])} × {_f(rnd(full_km, 1), 1)} ÷ {_f(rnd(lane['out']['km'] + D(r['empty_km']), 1), 1)}",
                            r["tpd_empty"], "圈/天", SRC_GUESS)
    t_out, b_t = D(r["tons"]), D(r["back_tons"])
    v = EB.VAT_OUT
    kpi = {
        "be_empty": _rstar_rows(EB, cc_e, "e", r["rev_ex_empty"]) + [
            _row("be_empty", "空返保本", "R*（空返）×（1 + 9%）÷ 去程实载吨",
                 f"{_f(r['rev_ex_empty'])} × 1.09 ÷ {_f(t_out, 0)}", rnd(EB.breakeven_rev_ex(cc_e) * (1 + v) / t_out, 2),
                 "元/吨", "上一步 + " + SRC_TURN, r["be_empty"])],
        "be_back": _rstar_rows(EB, cc_b, "b", r["rev_ex_back"]) + [
            _row("be_back", "有回货保本", "（R*（回货）×（1 + 9%）− 回程吨价 × 回程吨）÷ 去程实载吨",
                 f"({_f(r['rev_ex_back'])} × 1.09 − {_f(r['back_price'])} × {_f(b_t, 0)}) ÷ {_f(t_out, 0)}",
                 rnd((EB.breakeven_rev_ex(cc_b) * (1 + v) - D(r["back_price"]) * b_t) / t_out, 2), "元/吨",
                 "回程吨价为" + (SRC_TURN if p.get("back_price") else SRC_SHEET + "（原表回程运价）"), r["be_back"])],
        "back_floor": [
            _row("back_floor", "回程最低可接受价", "（R*（回货）− R*（空返））×（1 + 9%）÷ 回程吨",
                 f"({_f(r['rev_ex_back'])} − {_f(r['rev_ex_empty'])}) × 1.09 ÷ {_f(b_t, 0)}",
                 rnd((EB.breakeven_rev_ex(cc_b) - EB.breakeven_rev_ex(cc_e)) * (1 + v) / b_t, 2), "元/吨", SRC_SHEET,
                 r["back_floor"])],
    }
    if r.get("be_prob") is not None:
        pb = D(r["back_prob"])
        kpi["be_prob"] = [_row("be_prob", "期望保本", "（1 − 回货概率）× 空返保本 + 回货概率 × 有回货保本",
                               f"(1 − {_f(pb)}) × {_f(r['be_empty'])} + {_f(pb)} × {_f(r['be_back'])}",
                               rnd((1 - pb) * D(r["be_empty"]) + pb * D(r["be_back"]), 2), "元/吨", SRC_TURN, r["be_prob"])]
    be = D(r["breakeven"])
    kpi["ref"] = [_row("ref_lo", "参考价下限", "保本价 ÷（1 − 5%）", f"{_f(be)} ÷ 0.95", rnd(be / D("0.95"), 2), "元/吨", "毛利率 5%", r["ref_lo"]),
                  _row("ref_hi", "参考价上限", "保本价 ÷（1 − 12%）", f"{_f(be)} ÷ 0.88", rnd(be / D("0.88"), 2), "元/吨", "毛利率 12%", r["ref_hi"])]
    return {"cycle_empty": empty, "cycle_back": back, "kpi": kpi}


# —— 经营问数：可研四组合 ——

def keyan_trace(EK, route: str, mode: int, elec: str, cur: dict, other: str) -> dict:
    c, D, rnd = EK.COMMON, EK.D, EK.rnd
    R = EK.ROUTES[route]
    n = cur["fleet"]
    ep = D(elec)
    trips_y = D(cur["trips_year"])
    rows: dict[str, dict] = {}
    rows["收入单趟"] = _row("rev_trip", "单趟收入", "去程吨 × 去程运价 + 回程吨 × 回程运价",
                         "32 × 58 + 32 × 48" if route == "route1" else "32 × 59 + 32 × 51", cur["revenue_trip"], "元", SRC_SHEET, cur["revenue_trip"])
    rows["年趟数/车"] = _row("trips_year", "年趟数/车", "round(日趟数 × 27, 2) × 12",
                          f"{_f(R['trips_per_day'])} × 27 = {_f(cur['trips_month'])}；× 12", cur["trips_year"], "趟", SRC_SHEET, cur["trips_year"], n=1)
    rows["年收入（含税，万）"] = _row("rev_tax", "年收入（含税）", "单趟收入 × 年趟数 × 车数 ÷ 10000",
                                f"{_f(cur['revenue_trip'])} × {_f(trips_y, 1)} × {n} ÷ 10000",
                                rnd(D(cur["revenue_trip"]) * trips_y * n / 10000, 2), "万元", SRC_SHEET, cur["rev_tax"])
    rows["年收入（不含税，万）"] = _row("rev_ex", "年收入（不含税）", "年收入含税 ÷（1 + 9%）", f"{_f(cur['rev_tax'])} ÷ 1.09",
                                 rnd(D(cur["rev_tax"]) / D("1.09"), 2), "万元", SRC_SHEET, cur["rev_ex"])
    lkm, ekm = D(cur["loaded_km"]), D(cur["empty_km"])
    rows["司机工资"] = _row("wage_trip", "司机工资（单趟）", "Σ 吨 × 吨工资",
                        "32 × 16.35 + 32 × 13.63" if route == "route1" else "32 × 16.35 + 32 × 15.81", cur["wage_trip"], "元", SRC_SHEET, cur["wage_trip"])
    rows["通行费"] = _row("toll_trip", "通行费（单趟）", "全额通行费 − 星联交通路段 × 缴费情形",
                       f"{_f(R['toll_full'])} − {_f(R['toll_jtt'])} × {mode}", rnd(R["toll_full"] - R["toll_jtt"] * D(mode), 2), "元",
                       SRC_SHEET, cur["toll_trip"])
    kwh = rnd(lkm * c["kwh_loaded"] + ekm * c["kwh_empty"], 0)
    rows["充电"] = _row("elec_trip", "充电（单趟）", "（重载公里 × 1.5 + 空驶公里 × 1.0）× 电价",
                      f"({_f(lkm, 1)} × 1.5 + {_f(ekm, 1)} × 1.0) = {_f(kwh, 0)} 度 × {_f(ep)}", rnd(kwh * ep, 2), "元",
                      SRC_SHEET + "；电价为" + SRC_TURN, cur["elec_trip"])
    rows["轮胎维保"] = _row("maint_trip", "轮胎维保（单趟）", "里程 × 0.55735", f"{_f(cur['km'], 1)} × 0.55735",
                        rnd(D(cur["km"]) * c["maint_per_km"], 2), "元", SRC_SHEET, cur["maint_trip"])
    rows["单趟变动成本"] = _row("var_cost_trip", "单趟变动成本", "工资 + 通行费 + 充电 + 维保",
                          f"{_f(cur['wage_trip'])} + {_f(cur['toll_trip'])} + {_f(cur['elec_trip'])} + {_f(cur['maint_trip'])}",
                          rnd(D(cur["wage_trip"]) + D(cur["toll_trip"]) + D(cur["elec_trip"]) + D(cur["maint_trip"]), 2), "元",
                          "以上四项", cur["var_cost_trip"])
    rows["年成本（不含税，万）"] = _row("cost_ex", "年成本（不含税）",
                                 "Σ 9 个科目年额 ÷（1 + 科目税率）：折旧、电池租金、轮胎维保 13%；保险、IoT、监控 6%；充电、司机工资 9%；通行费 3%",
                                 f"持有成本 {_f(cur['year_hold'])} 万 + 运营成本 {_f(cur['year_ops'])} 万（含税），逐科目价税分离",
                                 cur["cost_ex"], "万元", SRC_SHEET, cur["cost_ex"])
    rows["毛利（万）"] = _row("gross", "毛利", "年收入（不含税）− 年成本（不含税）", f"{_f(cur['rev_ex'])} − {_f(cur['cost_ex'])}",
                          rnd(D(cur["rev_ex"]) - D(cur["cost_ex"]), 2), "万元", "上两项", cur["gross"])
    rows["增值税及附加（万）"] = _row("tax_surcharge", "增值税及附加", "应交增值税 × 12% +（不含税收入 + 不含税成本）× 0.03%；应交增值税 = max(0, 9% × 收入 − 进项)",
                                f"{_f(cur['vat_pay'])} × 12% + ({_f(cur['rev_ex'])} + {_f(cur['cost_ex'])}) × 0.03%",
                                rnd(D(cur["vat_pay"]) * c["surcharge"] + (D(cur["rev_ex"]) + D(cur["cost_ex"])) * c["stamp"], 2),
                                "万元", SRC_SHEET, cur["tax_surcharge"])
    rows["管理费（万）"] = _row("mgmt", "管理费", "95.32 × 车数 ÷ 50", f"95.32 × {n} ÷ 50", rnd(c["mgmt_year_50"] * n / c["fleet_base"], 2),
                           "万元", SRC_SHEET, cur["mgmt"])
    rows["利息（万）"] = _row("interest", "利息", "车队投资 × 2.61%", f"{_f(cur['invest'])} × 2.61%", rnd(D(cur["invest"]) * c["loan_rate"], 2),
                          "万元", SRC_SHEET, cur["interest"])
    oth = D(other or "0")
    profit_f = "毛利 − 增值税及附加 − 管理费 − 利息" + (" − 其他" if oth else "")
    profit_s = f"{_f(cur['gross'])} − {_f(cur['tax_surcharge'])} − {_f(cur['mgmt'])} − {_f(cur['interest'])}" + (f" − {_f(oth)}" if oth else "")
    rows["利润总额（万）"] = _row("profit", "利润总额", profit_f, profit_s,
                             rnd(D(cur["gross"]) - D(cur["tax_surcharge"]) - D(cur["mgmt"]) - D(cur["interest"]) - oth, 2),
                             "万元", SRC_SHEET + ("；其他为" + SRC_TURN if oth else ""), cur["profit"])
    p = D(cur["profit"])
    rows["净利润（万）"] = _row("net", "净利润", "利润总额 ×（1 − 所得税 25%）；利润不为正时不扣", f"{_f(p)} × 0.75" if p > 0 else f"{_f(p)}（不扣）",
                            rnd(p * (1 - c["cit"]) if p > 0 else p, 2), "万元", SRC_SHEET, cur["net"])
    return rows
