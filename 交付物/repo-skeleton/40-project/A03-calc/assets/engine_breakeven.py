#!/usr/bin/env python3
"""A03 保本价倒推引擎。

依据甲方《五车两路线四组合》原表公式（电耗、维保单价、司机吨工资、通行费、
固定成本、科目税率、增值税附加口径），反解「利润为 0」时的不含税收入，
再换算成去程含税吨保本价、回程最低可接受价、概率回货期望保本、参考价区间。

原表没有的量（空返里程、空返通行费、空返日均趟数）标「推定」，可由人改。
金额 Decimal + ROUND_HALF_UP，对齐 Excel ROUND。大模型不得改写输出金额。
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from engine_keyan import COMMON, D, invest, rnd

FLEET_L, FLEET_S = COMMON["liuqi_n"], COMMON["shaanqi_n"]
FLEET = FLEET_L + FLEET_S

# 原表路段：去程（重载）、回程配货段（含空放调度）
LANES = {
    "lane1": {
        "name": "海港市码头→都安",
        "cargo": "煤炭",
        "out": {"km": D("335.82"), "tons": D("32"), "wage_t": D("16.35"),
                "toll": D("129.04"), "toll_jtt": D("118.12"), "price_ref": D("58")},
        "back": {
            "name": "武鸣→临海市港",
            "cargo": "高钙石",
            "empty_before": D("141"),
            "km": D("218"),
            "tons": D("32"),
            "wage_t": D("13.63"),
            "price_ref": D("48"),
            "empty_after": D("50"),
            "toll": D("132"),
            "toll_jtt": D("132"),
        },
        "trips_per_day_full": D("0.67"),
    },
    "lane2": {
        "name": "海港市→田东锦鑫",
        "cargo": "煤炭",
        "out": {"km": D("328.15"), "tons": D("32"), "wage_t": D("16.35"),
                "toll": D("99.37"), "toll_jtt": D("99.37"), "price_ref": D("59")},
        "back": {
            "name": "三田碳素→海港市",
            "cargo": "碳块",
            "empty_before": D("3.5"),
            "km": D("355"),
            "tons": D("32"),
            "wage_t": D("15.81"),
            "price_ref": D("51"),
            "empty_after": D("0"),
            "toll": D("0"),
            "toll_jtt": D("0"),
        },
        "trips_per_day_full": D("0.5"),
    },
}

RATES = {
    "dep": D("0.13"), "battery": D("0.13"), "insurance": D("0.06"), "iot": D("0.06"),
    "monitor": D("0.06"), "elec": D("0.09"), "toll": D("0.03"), "maint": D("0.13"), "wage": D("0.09"),
}
VAT_OUT = COMMON["vat_out"]
SUR = COMMON["surcharge"]
STAMP = COMMON["stamp"]


def _fleet_invest() -> Decimal:
    c = COMMON
    return rnd(invest(FLEET_L, c["liuqi_price"]) + invest(FLEET_S, c["shaanqi_price"])
               + invest(FLEET, c["trailer_price"]), 2)


def cycle_cost(legs: list[dict[str, Decimal]], trips_per_day: Decimal, toll_mode: int,
               elec_price: Decimal, other: Decimal) -> dict[str, Any]:
    """一圈的含税/不含税成本、进项税、管理费与利息摊销（元/圈）。"""
    c = COMMON
    loaded_km = rnd(sum((l["km"] for l in legs if l["tons"] > 0), D(0)), 1)
    empty_km = rnd(sum((l["km"] for l in legs if l["tons"] == 0), D(0)), 1)
    km = rnd(loaded_km + empty_km, 1)
    wage = rnd(sum((l["tons"] * l["wage_t"] for l in legs), D(0)), 2)
    toll = rnd(sum((l["toll"] - l["toll_jtt"] * D(toll_mode) for l in legs), D(0)), 2)
    kwh = rnd(loaded_km * c["kwh_loaded"] + empty_km * c["kwh_empty"], 0)
    elec = rnd(kwh * elec_price, 2)
    maint = rnd(km * c["maint_per_km"], 2)

    trips_m = rnd(trips_per_day * c["days_per_month"], 2)
    trips_y = rnd(trips_m * 12, 1)
    month_kwh = rnd(kwh * trips_per_day * c["days_per_month"], 0)
    total_trips = trips_y * FLEET

    inv = _fleet_invest()
    dep = rnd(inv * (1 - c["residual"]) / c["dep_years"], 2)
    base_rent = rnd(c["battery_rent"] * 12 * FLEET / 10000, 2)
    over_rent = rnd(max(D(0), month_kwh - c["battery_base_kwh"]) * c["over_kwh_price"] * 12 * FLEET / 10000, 2)
    battery = rnd(base_rent + over_rent, 2)
    insurance = rnd((c["liuqi_ins"] * FLEET_L + c["shaanqi_ins"] * FLEET_S) / 10000, 2)
    iot = rnd(D(600) * FLEET / 10000, 2)
    monitor = rnd((D(150) * FLEET + D(180000) * FLEET / 50) / 10000, 2)
    mgmt = rnd(c["mgmt_year_50"] * FLEET / c["fleet_base"], 2)
    interest = rnd(inv * c["loan_rate"], 2)

    per = lambda wan: wan * 10000 / total_trips  # 万元/年 → 元/圈
    tax_items = {
        "dep": per(dep), "battery": per(battery), "insurance": per(insurance), "iot": per(iot),
        "monitor": per(monitor), "elec": elec, "toll": toll, "maint": maint, "wage": wage,
    }
    ex_items = {k: v / (1 + RATES[k]) for k, v in tax_items.items()}
    cost_ex = sum(ex_items.values(), D(0)) + other
    input_vat = sum((RATES[k] * ex_items[k] for k in ex_items), D(0))
    mi = per(mgmt) + per(interest)
    fixed_trip = per(dep + battery + insurance + iot + monitor + mgmt + interest)
    return {
        "km": km, "loaded_km": loaded_km, "empty_km": empty_km, "kwh": kwh,
        "wage": wage, "toll": toll, "elec": elec, "maint": maint, "other": other,
        "var_tax": rnd(wage + toll + elec + maint + other, 2),
        "fixed_trip": rnd(fixed_trip, 2),
        "cycle_tax": rnd(wage + toll + elec + maint + other + fixed_trip, 2),
        "trips_per_day": trips_per_day, "trips_y": trips_y, "month_kwh": month_kwh,
        "cost_ex": cost_ex, "input_vat": input_vat, "mi": mi,
    }


def breakeven_rev_ex(cc: dict[str, Any]) -> Decimal:
    """利润 = R − C − 附加 − 管理费 − 利息 = 0；附加 = 12%×max(0, 9%R − 进项) + 0.03%×(R + C)。"""
    c_ex, i_vat, mi = cc["cost_ex"], cc["input_vat"], cc["mi"]
    r = (c_ex * (1 + STAMP) + mi - SUR * i_vat) / (1 - SUR * VAT_OUT - STAMP)
    if VAT_OUT * r <= i_vat:
        r = (c_ex * (1 + STAMP) + mi) / (1 - STAMP)
    return r


def profit_at(cc: dict[str, Any], rev_tax: Decimal) -> Decimal:
    r = rev_tax / (1 + VAT_OUT)
    vat = max(D(0), VAT_OUT * r - cc["input_vat"])
    return r - cc["cost_ex"] - (vat * SUR + (r + cc["cost_ex"]) * STAMP) - cc["mi"]


def compute(lane_id: str = "lane1", tons: Any = 32, scenario: str = "empty", back_price: Any = None,
            back_prob: Any = None, toll_mode: int = 0, elec_price: Any = "0.75", other: Any = 0,
            empty_km: Any = None, empty_toll: Any = None, margin_lo: Any = "0.05",
            margin_hi: Any = "0.12") -> dict[str, Any]:
    """scenario: empty=空返；back=确定回货；prob=回程不确定（按回货概率）。"""
    if lane_id not in LANES:
        raise ValueError("未知线路")
    if scenario not in ("empty", "back", "prob"):
        raise ValueError("回程情形只能是 empty/back/prob")
    lane = LANES[lane_id]
    o, b = lane["out"], lane["back"]
    t_out = D(tons)
    if t_out <= 0:
        raise ValueError("实载吨数必须大于 0")
    ep, oth = D(elec_price), D(other)

    out_leg = {"km": o["km"], "tons": t_out, "wage_t": o["wage_t"], "toll": o["toll"], "toll_jtt": o["toll_jtt"]}
    e_km = D(empty_km) if empty_km is not None else o["km"]
    e_toll = D(empty_toll) if empty_toll is not None else o["toll"]
    e_jtt = o["toll_jtt"] if empty_toll is None else D(0)
    ret_empty = {"km": e_km, "tons": D(0), "wage_t": D(0), "toll": e_toll, "toll_jtt": e_jtt}
    full_km = o["km"] + b["empty_before"] + b["km"] + b["empty_after"]
    day_km = lane["trips_per_day_full"] * rnd(full_km, 1)
    tpd_empty = (day_km / rnd(o["km"] + e_km, 1)).quantize(D("0.01"), rounding=ROUND_HALF_UP)

    cc_e = cycle_cost([out_leg, ret_empty], tpd_empty, toll_mode, ep, oth)
    r_e = breakeven_rev_ex(cc_e)
    be_empty = rnd(r_e * (1 + VAT_OUT) / t_out, 2)

    back_legs = [
        out_leg,
        {"km": b["empty_before"], "tons": D(0), "wage_t": D(0), "toll": D(0), "toll_jtt": D(0)},
        {"km": b["km"], "tons": b["tons"], "wage_t": b["wage_t"], "toll": D(0), "toll_jtt": D(0)},
        {"km": b["empty_after"], "tons": D(0), "wage_t": D(0), "toll": b["toll"], "toll_jtt": b["toll_jtt"]},
    ]
    cc_b = cycle_cost(back_legs, lane["trips_per_day_full"], toll_mode, ep, oth)
    r_b = breakeven_rev_ex(cc_b)
    p_back = D(back_price) if back_price is not None else b["price_ref"]
    back_floor = rnd((r_b - r_e) * (1 + VAT_OUT) / b["tons"], 2)
    be_back = rnd((r_b * (1 + VAT_OUT) - p_back * b["tons"]) / t_out, 2)

    p = None
    be_prob = None
    if scenario == "prob":
        if back_prob is None:
            raise ValueError("回程不确定时须给回货概率")
        p = D(back_prob)
        if p < 0 or p > 1:
            raise ValueError("回货概率须在 0 到 1 之间")
        be_prob = rnd((1 - p) * be_empty + p * be_back, 2)

    be = {"empty": be_empty, "back": be_back, "prob": be_prob}[scenario]
    lo, hi = D(margin_lo), D(margin_hi)
    ref_lo = rnd(be / (1 - lo), 2)
    ref_hi = rnd(be / (1 - hi), 2)
    price_ref = o["price_ref"]
    return {
        "lane_id": lane_id, "lane_name": lane["name"], "cargo": lane["cargo"], "tons": t_out,
        "scenario": scenario, "toll_mode": toll_mode, "elec_price": ep, "other": oth,
        "back_name": b["name"], "back_cargo": b["cargo"], "back_tons": b["tons"], "back_price": p_back,
        "back_prob": p,
        "empty_km": e_km, "empty_toll": e_toll, "tpd_empty": tpd_empty,
        "cycle_empty": {k: cc_e[k] for k in ("km", "kwh", "wage", "toll", "elec", "maint", "other",
                                             "var_tax", "fixed_trip", "cycle_tax", "trips_per_day")},
        "cycle_back": {k: cc_b[k] for k in ("km", "kwh", "wage", "toll", "elec", "maint", "other",
                                            "var_tax", "fixed_trip", "cycle_tax", "trips_per_day")},
        "rev_ex_empty": rnd(r_e, 2), "rev_ex_back": rnd(r_b, 2),
        "be_empty": be_empty, "be_back": be_back, "be_prob": be_prob, "breakeven": be,
        "back_floor": back_floor,
        "ref_lo": ref_lo, "ref_hi": ref_hi,
        "price_ref": price_ref, "cushion": rnd(price_ref - be, 2),
        "flags": [
            "充电电价暂定 0.75 元/度",
            "空返里程、空返通行费、空返日均趟数为推定，可改",
            "结果为估算，非正式对外报价",
        ],
    }


def check_against_sheet() -> dict[str, Any]:
    """按原表运价复算整圈单趟利润，应还原原表 D105（路线1 254.17 / 路线2 317.90 元/趟）。"""
    out = {}
    for lane_id, expect in (("lane1", D("254.17")), ("lane2", D("317.90"))):
        lane = LANES[lane_id]
        o, b = lane["out"], lane["back"]
        legs = [
            {"km": o["km"], "tons": o["tons"], "wage_t": o["wage_t"], "toll": o["toll"], "toll_jtt": o["toll_jtt"]},
            {"km": b["empty_before"], "tons": D(0), "wage_t": D(0), "toll": D(0), "toll_jtt": D(0)},
            {"km": b["km"], "tons": b["tons"], "wage_t": b["wage_t"], "toll": D(0), "toll_jtt": D(0)},
            {"km": b["empty_after"], "tons": D(0), "wage_t": D(0), "toll": b["toll"], "toll_jtt": b["toll_jtt"]},
        ]
        cc = cycle_cost(legs, lane["trips_per_day_full"], 0, COMMON["elec_price"], D(0))
        rev = o["tons"] * o["price_ref"] + b["tons"] * b["price_ref"]
        out[lane_id] = {"profit_trip": rnd(profit_at(cc, rev), 2), "sheet": expect,
                        "fixed_trip": cc["fixed_trip"]}
    return out


if __name__ == "__main__":
    print("原表对账：", check_against_sheet())
    for lane in ("lane1", "lane2"):
        r = compute(lane, scenario="prob", back_prob="0.7")
        print(lane, "空返保本", r["be_empty"], "有回货保本", r["be_back"], "期望(0.7)", r["be_prob"],
              "回程底价", r["back_floor"], "参考价", r["ref_lo"], "~", r["ref_hi"],
              "原表运价", r["price_ref"], "空返日均趟", r["tpd_empty"])
