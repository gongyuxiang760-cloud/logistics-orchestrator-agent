#!/usr/bin/env python3
"""A03 可研口径经营测算引擎。

按甲方《五车两路线四组合》原表公式复算。金额用 Decimal + ROUND_HALF_UP，
对齐 Excel ROUND。大模型不得改写本引擎输出的金额。
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any


def D(x: Any) -> Decimal:
    return Decimal(str(x))


def rnd(x: Any, n: int = 2) -> Decimal:
    q = Decimal("1") if n == 0 else Decimal("0." + "0" * (n - 1) + "1")
    return D(x).quantize(q, rounding=ROUND_HALF_UP)


# 原表共用参数（手填项）。电价为「暂定」。
COMMON = {
    "liuqi_price": D("16.8"),
    "shaanqi_price": D("17.325"),
    "trailer_price": D("6.65"),
    "liuqi_n": 3,
    "shaanqi_n": 2,
    "loan_rate": D("0.0261"),
    "kwh_loaded": D("1.5"),
    "kwh_empty": D("1"),
    "elec_price": D("0.75"),  # 暂定
    "days_per_month": D("27"),
    "maint_per_km": D("0.55735"),
    "dep_years": D("8"),
    "residual": D("0.05"),
    "battery_rent": D("4767"),
    "battery_base_kwh": D("16600"),
    "over_kwh_price": D("0.4"),
    "liuqi_ins": D("28638.66"),
    "shaanqi_ins": D("27842.77"),
    "mgmt_year_50": D("95.32"),
    "fleet_base": D("50"),
    "vat_out": D("0.09"),
    "surcharge": D("0.12"),
    "stamp": D("0.0003"),
    "cit": D("0.25"),
}

ROUTES = {
    "route1": {
        "name": "路线1",
        "title": "海港市码头→都安上峰水泥→武鸣→临海市港→海港市",
        "trips_per_day": D("0.67"),
        "loaded_km": D("335.82") + D("218"),
        "empty_km": D("141") + D("50"),
        "revenue": D("32") * D("58") + D("32") * D("48"),
        "wage": D("32") * D("16.35") + D("32") * D("13.63"),
        "toll_full": D("129.04") + D("132"),
        "toll_jtt": D("118.12") + D("132"),
    },
    "route2": {
        "name": "路线2",
        "title": "海港市→田东锦鑫→三田碳素→海港市",
        "trips_per_day": D("0.5"),
        "loaded_km": D("328.15") + D("355"),
        "empty_km": D("3.5"),
        "revenue": D("32") * D("59") + D("32") * D("51"),
        "wage": D("32") * D("16.35") + D("32") * D("15.81"),
        "toll_full": D("99.37"),
        "toll_jtt": D("99.37"),
    },
}


def purchase_tax(n: int, price: Decimal) -> Decimal:
    return rnd((D(n) * price / D("1.13")) * D("0.10") * D("0.50"), 2)


def invest(n: int, price: Decimal) -> Decimal:
    return rnd(D(n) * price + purchase_tax(n, price), 2)


def compute(route_id: str, toll_mode: int) -> dict[str, Any]:
    """toll_mode: 0=情形Ⅰ全额缴纳；1=情形Ⅱ仅缴非星联交通。"""
    if route_id not in ROUTES:
        raise ValueError("未知线路")
    if toll_mode not in (0, 1):
        raise ValueError("缴费情形只能是 0 或 1")
    r = ROUTES[route_id]
    c = COMMON
    n_l, n_s = c["liuqi_n"], c["shaanqi_n"]
    n = n_l + n_s

    inv = invest(n_l, c["liuqi_price"]) + invest(n_s, c["shaanqi_price"]) + invest(n, c["trailer_price"])
    inv = rnd(inv, 2)
    interest = rnd(inv * c["loan_rate"], 2)

    km = rnd(r["loaded_km"] + r["empty_km"], 1)
    loaded_km = rnd(r["loaded_km"], 1)
    empty_km = rnd(km - loaded_km, 1)
    revenue = rnd(r["revenue"], 2)
    wage = rnd(r["wage"], 2)
    toll = rnd(r["toll_full"] - r["toll_jtt"] * D(toll_mode), 2)
    kwh = rnd(loaded_km * c["kwh_loaded"] + empty_km * c["kwh_empty"], 0)
    elec = rnd(kwh * c["elec_price"], 2)
    maint = rnd(km * c["maint_per_km"], 2)
    var_cost = rnd(wage + toll + elec + maint, 2)
    contrib = rnd(revenue - var_cost, 2)

    trips_m = rnd(r["trips_per_day"] * c["days_per_month"], 2)
    trips_y = rnd(trips_m * 12, 1)
    month_kwh = rnd(kwh * r["trips_per_day"] * c["days_per_month"], 0)

    year_elec = rnd(month_kwh * c["elec_price"] * 12 * n / 10000, 2)
    year_toll = rnd(toll * trips_y * n / 10000, 2)
    year_maint = rnd(maint * trips_y * n / 10000, 2)
    year_wage = rnd(wage * trips_y * n / 10000, 2)
    year_ops = rnd(year_elec + year_toll + year_maint + year_wage, 2)

    dep = rnd(inv * (1 - c["residual"]) / c["dep_years"], 2)
    base_rent = rnd(c["battery_rent"] * 12 * n / 10000, 2)
    over_rent = rnd(max(D(0), month_kwh - c["battery_base_kwh"]) * c["over_kwh_price"] * 12 * n / 10000, 2)
    battery = rnd(base_rent + over_rent, 2)
    insurance = rnd((c["liuqi_ins"] * n_l + c["shaanqi_ins"] * n_s) / 10000, 2)
    iot = rnd(D(600) * n / 10000, 2)
    monitor = rnd((D(150) * n + D(180000) * n / 50) / 10000, 2)
    hold = rnd(dep + battery + insurance + iot + monitor, 2)
    opex_tax = rnd(hold + year_ops, 2)

    rev_tax = rnd(revenue * trips_y * n / 10000, 2)
    rev_ex = rnd(rev_tax / (1 + c["vat_out"]), 2)

    items_tax = {
        "折旧": dep,
        "电池租金": battery,
        "保险": insurance,
        "IoT": iot,
        "监控外包": monitor,
        "充电": year_elec,
        "通行费": year_toll,
        "轮胎维保": year_maint,
        "司机工资": year_wage,
    }
    rates = {
        "折旧": D("0.13"),
        "电池租金": D("0.13"),
        "保险": D("0.06"),
        "IoT": D("0.06"),
        "监控外包": D("0.06"),
        "充电": D("0.09"),
        "通行费": D("0.03"),
        "轮胎维保": D("0.13"),
        "司机工资": D("0.09"),
    }
    items_ex = {k: rnd(v / (1 + rates[k]), 2) for k, v in items_tax.items()}
    cost_ex = rnd(sum(items_ex.values(), D(0)), 2)
    cost_tax = rnd(sum(items_tax.values(), D(0)), 2)
    gross = rnd(rev_ex - cost_ex, 2)
    input_vat = sum((rates[k] * items_ex[k] for k in items_ex), D(0))
    vat_pay = rnd(max(D(0), c["vat_out"] * rev_ex - input_vat), 2)
    tax_surcharge = rnd(vat_pay * c["surcharge"] + (rev_ex + cost_ex) * c["stamp"], 2)
    mgmt = rnd(c["mgmt_year_50"] * n / c["fleet_base"], 2)
    profit = rnd(gross - tax_surcharge - mgmt - interest, 2)
    net = rnd(profit * (1 - c["cit"]) if profit > 0 else profit, 2)

    total_trips = trips_y * n
    fixed_per_trip = rnd((dep + battery + insurance + iot + monitor + mgmt + interest) * 10000 / total_trips, 2)

    return {
        "route_id": route_id,
        "route_name": r["name"],
        "toll_mode": toll_mode,
        "toll_mode_name": "情形Ⅰ全额缴纳" if toll_mode == 0 else "情形Ⅱ仅缴非星联交通",
        "fleet": n,
        "invest": inv,
        "interest": interest,
        "km": km,
        "loaded_km": loaded_km,
        "empty_km": empty_km,
        "revenue_trip": revenue,
        "wage_trip": wage,
        "toll_trip": toll,
        "kwh_trip": kwh,
        "elec_trip": elec,
        "maint_trip": maint,
        "var_cost_trip": var_cost,
        "contrib_trip": contrib,
        "trips_month": trips_m,
        "trips_year": trips_y,
        "month_kwh": month_kwh,
        "year_ops": year_ops,
        "year_hold": hold,
        "opex_tax": opex_tax,
        "rev_tax": rev_tax,
        "rev_ex": rev_ex,
        "cost_ex": cost_ex,
        "gross": gross,
        "vat_pay": vat_pay,
        "tax_surcharge": tax_surcharge,
        "mgmt": mgmt,
        "profit": profit,
        "net": net,
        "fixed_per_trip": fixed_per_trip,
        "month_rev": rnd(revenue * trips_m, 2),
        "month_net": rnd(net * 10000 / 12 / n, 2),
        "profit_per_truck": rnd(profit / n, 2),
        "net_per_truck": rnd(net / n, 2),
        "over_fee_month": rnd(max(D(0), month_kwh - c["battery_base_kwh"]) * c["over_kwh_price"], 2),
        "flags": [
            "充电电价暂定 0.75 元/度",
            "通行费仅含原表已提供收费路段",
            "结果为估算，非正式对外报价",
        ],
    }


COMBOS = [
    ("route1", 0, "组合1"),
    ("route1", 1, "组合2"),
    ("route2", 0, "组合3"),
    ("route2", 1, "组合4"),
]


def all_combos() -> list[dict[str, Any]]:
    out = []
    for route_id, mode, name in COMBOS:
        row = compute(route_id, mode)
        row["combo"] = name
        out.append(row)
    return out


if __name__ == "__main__":
    for row in all_combos():
        print(
            f"{row['combo']} {row['route_name']} {row['toll_mode_name']}: "
            f"利润总额 {row['profit']} 万 净利润 {row['net']} 万 "
            f"单趟通行费 {row['toll_trip']} 元"
        )
