"""车货匹配纯算法（A07 design v3.0 §5）：走法、最多可等天数、承载、承运商排序与分配、补能；v3.0 加适配漏斗、六因子评分、单吨口径、回程增量利润。

不碰数据库；走法调用甲方原表引擎（调用方须持有 a03.LOCK）。金额 Decimal + ROUND_HALF_UP。
"""
from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from typing import Any, Optional

from .a03 import EB

D = Decimal
ELEC = D("0.75")


def r2(x: Any) -> Decimal:
    return D(x).quantize(D("0.01"), rounding=ROUND_HALF_UP)


def _legs(lane_id: str, tons: Decimal, back_t: Optional[Decimal]) -> tuple[list, list]:
    lane = EB.LANES[lane_id]
    o, b = lane["out"], lane["back"]
    out_leg = {"km": o["km"], "tons": tons, "wage_t": o["wage_t"], "toll": o["toll"], "toll_jtt": o["toll_jtt"]}
    ret = {"km": o["km"], "tons": D(0), "wage_t": D(0), "toll": o["toll"], "toll_jtt": o["toll_jtt"]}
    bt = b["tons"] if back_t is None else back_t
    back = [out_leg,
            {"km": b["empty_before"], "tons": D(0), "wage_t": D(0), "toll": D(0), "toll_jtt": D(0)},
            {"km": b["km"], "tons": bt, "wage_t": b["wage_t"], "toll": D(0), "toll_jtt": D(0)},
            {"km": b["empty_after"], "tons": D(0), "wage_t": D(0), "toll": b["toll"], "toll_jtt": b["toll_jtt"]}]
    return [out_leg, ret], back


def tpd_wait(tpd_full: Decimal, w: Decimal) -> Decimal:
    return r2(1 / (1 / tpd_full + w)) if w > 0 else tpd_full


def _one(name: str, key: str, legs: list, tpd: Decimal, rev_tax: Decimal, back_rev: Decimal, tons: Decimal,
         toll_mode: int) -> dict:
    cc = EB.cycle_cost(legs, tpd, toll_mode, ELEC, D(0))
    raw = EB.profit_at(cc, rev_tax)
    be = r2((EB.breakeven_rev_ex(cc) * (1 + EB.VAT_OUT) - back_rev) / tons)
    return {"key": key, "name": name, "tpd": tpd, "km": cc["km"], "cycle_tax": cc["cycle_tax"],
            "wage": cc["wage"], "toll": cc["toll"], "elec": cc["elec"], "maint": cc["maint"],
            "fixed_trip": cc["fixed_trip"], "rev_tax": r2(rev_tax), "profit_cycle": r2(raw),
            "profit_day": r2(raw * tpd), "be_out": be}


def walks(lane_id: str, price: Decimal, tons: Decimal, toll_mode: int = 0, waits: tuple = (1, 2),
          back_t: Optional[Decimal] = None, back_price: Optional[Decimal] = None, comp: Decimal = D(0),
          back_label: Optional[str] = None) -> list[dict]:
    """五种走法（空返、接回程货、等 w 天、回程不满载）每圈 / 每车每天利润与去程保本价。"""
    lane = EB.LANES[lane_id]
    b = lane["back"]
    bp = b["price_ref"] if back_price is None else back_price
    full = lane["trips_per_day_full"]
    tpd_e = EB.compute(lane_id, tons=tons, scenario="empty", toll_mode=toll_mode, elec_price=str(ELEC))["tpd_empty"]
    l_empty, l_back = _legs(lane_id, tons, None)
    out_rev = price * tons
    back_rev = bp * b["tons"]
    label = back_label or f"接原表回程货（{b['name']} {b['cargo']} {b['tons']:.0f} 吨）"
    rows = [_one("空车返回", "empty", l_empty, tpd_e, out_rev, D(0), tons, toll_mode),
            _one(label, "back", l_back, full, out_rev + back_rev, back_rev, tons, toll_mode)]
    for w in waits:
        w = D(str(w))
        extra = comp * w
        r = _one(f"回程货等 {w.normalize():f} 天", f"wait{w.normalize():f}", l_back, tpd_wait(full, w),
                 out_rev + back_rev + extra, back_rev + extra, tons, toll_mode)
        r["wait"] = w
        rows.append(r)
    bt = D(20) if back_t is None else back_t
    _, l_part = _legs(lane_id, tons, bt)
    rows.append(_one(f"回程只有 {bt.normalize():f} 吨", "partial", l_part, full, out_rev + bp * bt, bp * bt, tons,
                     toll_mode))
    return rows


def max_wait(lane_id: str, price: Decimal, tons: Decimal, toll_mode: int = 0, back_price: Optional[Decimal] = None,
             comp: Decimal = D(0)) -> Decimal:
    """接回程货最多可等几天仍不亏（每圈利润 ≥ 0），0.1 天一档，上限 5 天；不等也亏则为 0。"""
    lane = EB.LANES[lane_id]
    b = lane["back"]
    bp = b["price_ref"] if back_price is None else back_price
    _, legs = _legs(lane_id, tons, None)
    best = D(0)
    for i in range(0, 51):
        w = D(i) / 10
        cc = EB.cycle_cost(legs, tpd_wait(lane["trips_per_day_full"], w), toll_mode, ELEC, D(0))
        if EB.profit_at(cc, price * tons + bp * b["tons"] + comp * w) >= 0:
            best = w
        else:
            break
    return best


def per_truck_tons(tpd: Decimal, days: int, tons: Decimal) -> tuple[Decimal, Decimal]:
    """单车工期圈数 = 日趟数 × 工期 × 每月出车天数 ÷ 30；运量 = 圈数 × 实载。"""
    cycles = (tpd * days * EB.COMMON["days_per_month"] / 30).quantize(D("0.1"), rounding=ROUND_HALF_UP)
    return cycles, (cycles * tons).quantize(D(1), rounding=ROUND_HALF_UP)


def carrier_stats(name: str, lane_rows: list[dict], cargo_rows: list[dict], pay: dict[str, dict], days: int) -> dict:
    """lane_rows：本线路近 30 天运单；cargo_rows：同货类运单；pay：运单号 → 应付明细。"""
    sign_t = sum((pay[w["waybill_no"]]["sign_kg"] for w in lane_rows if w["waybill_no"] in pay), 0) / 1000
    prices = [pay[w["waybill_no"]]["est_fee"] / (pay[w["waybill_no"]]["sign_kg"] / 1000)
              for w in lane_rows if w["waybill_no"] in pay and pay[w["waybill_no"]]["sign_kg"]
              and pay[w["waybill_no"]]["est_fee"]]
    return {"carrier": name, "trips": len(lane_rows), "plates": len({w["plate"] for w in lane_rows}),
            "cargo_trips": len(cargo_rows), "last": max((w["start_at"] for w in lane_rows), default=None),
            "tons30": round(sign_t, 1), "unit_price": r2(median(prices)) if prices else None,
            "abnormal": sum(1 for w in lane_rows if w["status"] == "异常"),
            "can_take": int(sign_t / 30 * days) if lane_rows else 0}


def rank(stats: list[dict]) -> list[dict]:
    return sorted(stats, key=lambda s: (-s["trips"], -s["cargo_trips"], s["abnormal"], s["carrier"]))


def allocate(gap: int, ranked: list[dict]) -> tuple[list[dict], int]:
    left, out = max(gap, 0), []
    for s in ranked:
        if left <= 0:
            break
        take = min(left, s["can_take"])
        if take > 0:
            out.append({"carrier": s["carrier"], "tons": take, "unit_price": s["unit_price"]})
            left -= take
    return out, left


def charging(km: Decimal, range_km: Decimal, wage_day: Decimal) -> dict:
    n = max(0, math.ceil(km / range_km) - 1)
    lo, hi = D(n) * D("0.5"), D(n)
    return {"times": n, "hours_lo": lo, "hours_hi": hi,
            "cost_lo": r2(lo * wage_day / 24), "cost_hi": r2(hi * wage_day / 24)}


# —— v3.0：适配漏斗、多因子评分、单吨口径、回程增量利润（A07 design v3.0 §5.7–5.8）——

WEIGHTS = (("cost", 0.35, "综合运输成本"), ("dist", 0.15, "接货距离"), ("time", 0.15, "时间适配度"),
           ("back", 0.20, "返程匹配价值"), ("fulfill", 0.10, "历史履约能力"), ("load", 0.05, "载重利用率"))


def _detail(removed: list[dict], limit: int = 3) -> str:
    if not removed:
        return "无排除"
    names = "、".join(f"{v['plate']}（{v.get('why') or '不符'}）" for v in removed[:limit])
    return names + (f" 等共 {len(removed)} 台" if len(removed) > limit else "")


def funnel(fleet: list[dict]) -> list[dict]:
    """硬约束适配漏斗：逐层筛，每层记剩余台数与本层排除原因。flags 见 modules/match._own_fleet。"""
    cur = list(fleet)
    steps: list[dict] = []
    collected = sum(1 for v in fleet if v.get("collected"))
    real = sum(1 for v in fleet if v.get("source") == "原表建档")
    mock = sum(1 for v in fleet if v.get("source") == "演示假数据")
    steps.append({"step": "1 全部自有车", "cond": "车队台账", "remain": len(cur), "excluded": 0,
                  "detail": f"车队台账 {len(cur)} 台（原表建档 {real} 台、演示假数据 {mock} 台、待收集 {len(cur) - collected} 台）"})

    def add(step: str, cond: str, key: str, extra: str = "") -> None:
        nonlocal cur
        removed = [v for v in cur if not v["flags"].get(key)]
        cur = [v for v in cur if v["flags"].get(key)]
        steps.append({"step": step, "cond": cond, "remain": len(cur), "excluded": len(removed),
                      "detail": extra if (extra and not removed) else _detail(removed)})

    rem2 = [v for v in cur if not v["flags"].get("model")]
    cur = [v for v in cur if v["flags"].get("model")]
    if rem2 and all(not v.get("collected") for v in rem2):
        d2 = f"{len(rem2)} 台档案待收集（未证明车型适配，不通过）"
    else:
        d2 = _detail(rem2)
    steps.append({"step": "2 车型匹配", "cond": "已录车型且为专用牵引车", "remain": len(cur),
                  "excluded": len(rem2), "detail": d2})
    add("3 载重匹配", "已录载重 ≥ 本单实载", "cap")
    add("4 资质有效", "行驶证、道路运输证齐全未过期", "doc")
    add("5 时间适配", "今日空闲（可承接）", "time")
    add("6 合同与货物兼容", "自营不受外部合同限制、货物通用", "contract")
    if any(v["flags"].get("dist") is None for v in cur):
        steps.append({"step": "7 接货距离", "cond": "车辆位置 → 装货点", "remain": len(cur), "excluded": 0,
                      "detail": "位置未接入，未筛（待车队收集）"})
    else:
        add("7 接货距离", "空驶距离在阈值内", "dist")
    return steps


def score_vehicles(cands: list[dict], tons: Decimal, weights: Optional[dict] = None) -> list[dict]:
    """六因子推荐评分：0–100；缺数据因子不计并重新归一；逐车列因子分、权重与综合分。"""
    w = {k: d for k, d, _ in WEIGHTS} if weights is None else dict(weights)
    mx = max((v.get("lane_trips", 0) for v in cands), default=0)
    out = []
    for v in cands:
        cap = v.get("cap_t")
        n30, bad30 = int(v.get("trips_30d", 0)), int(v.get("bad_30d", 0))
        fulfill = round(100.0 * (1 - bad30 / n30), 1) if n30 > 0 else None
        factors = {
            "cost": {"score": 100.0, "note": "候选同车型同线路，单圈成本相同（按设计并列 100）"},
            "dist": {"score": None, "note": "位置未接入，待车队收集（不计）"},
            "time": {"score": 100.0 if v.get("state") == "空闲" else 0.0, "note": v.get("state") or "—"},
            "back": {"score": round(v.get("lane_trips", 0) / mx * 100, 1) if mx else 0.0,
                     "note": f"近 30 天本线路 {v.get('lane_trips', 0)} 趟"},
            "fulfill": {"score": fulfill,
                        "note": f"近 30 天 {n30} 趟、异常 {bad30} 趟" if n30 > 0 else "近 30 天无运单记录（不计）"},
            "load": {"score": round(min(100.0, float(tons) / float(cap) * 100), 1) if cap else None,
                     "note": f"实载 {tons} / 额定 {cap if cap else '—'} 吨"},
        }
        present = [k for k, _, _ in WEIGHTS if factors[k]["score"] is not None and w.get(k, 0) > 0]
        wsum = sum(w[k] for k in present)
        total = sum(w[k] * factors[k]["score"] for k in present) / wsum if wsum else 0.0
        out.append({"plate": v["plate"], "source": v.get("source") or "", "factors": factors,
                    "weights": {k: w[k] for k, _, _ in WEIGHTS},
                    "labels": {k: label for k, _, label in WEIGHTS},
                    "present": present,
                    "reweighted": {k: round(w[k] / wsum, 4) for k in present} if wsum else {},
                    "score": round(total, 1),
                    "missing": [label for k, _, label in WEIGHTS if factors[k]["score"] is None]})
    out.sort(key=lambda x: (-x["score"], x["plate"]))
    return out


def unit_economics(best: dict, tons: Decimal, price: Decimal) -> dict:
    """单吨口径：单吨运输成本 = 一圈含税成本 ÷ 实载；单吨运输毛利 = 每圈利润 ÷ 实载。"""
    t = D(str(tons))
    return {"unit_cost": r2(D(str(best["cycle_tax"])) / t), "unit_price": r2(D(str(price))),
            "unit_margin": r2(D(str(best["profit_cycle"])) / t)}


def return_increment(best: dict, empty: dict, tons: Decimal) -> dict:
    """回程增量利润：接回程货每圈利润 − 空车返回每圈利润（机会成本默认 0，未计入时写明）。"""
    per_cycle = r2(D(str(best["profit_cycle"])) - D(str(empty["profit_cycle"])))
    per_day = r2(D(str(best["profit_day"])) - D(str(empty["profit_day"])))
    return {"per_cycle": per_cycle, "per_ton": r2(per_cycle / D(str(tons))), "per_day": per_day,
            "opp_cost": D(0)}
