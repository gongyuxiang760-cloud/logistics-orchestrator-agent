"""经营问数全量拟真台账（v0.31 · DD-POC-114 / P133）。

按前期调研与 12-26 经营问数头脑风暴倒推：55 台自有车 2026-12-01 至 2026-12-24
（24 个日历日）的运营与财务台账，写入 sim_vehicle_month。
- 确定性：固定随机种子 20261224，按车牌序号生成，重建结果一致、可复核。
- 账账相符：毛利 = 收入 −（电费 + 维保 + 工资 + 通行费 + 固定成本 + 管理费）；
  应收 + 已结 = 收入；总成本 = 各成本项之和。
- 定位：模拟测算（非真账），界面与结论均显式标注；真实数据到位后整表替换。
"""
from __future__ import annotations

import random

from . import db

OWN = "星港物流自营"
PERIOD = ("2026-12-01", "2026-12-24")
DAYS = 24
SEED = 20261224
ELEC_PRICE = 0.75
KWH_LOADED, KWH_EMPTY = 1.5, 1.0
MAINT_PER_KM = 0.55735
WAGE_T_OUT, WAGE_T_BACK = 16.35, 13.63

# 7 条模拟线路：2 条原表基准 + 5 条高德/OSRM 泛化样例（里程、通行费、运价为模拟参数）
ROUTES = [
    {"lane": "lane1", "name": "海港市码头→都安", "cargo": "煤炭", "km": 335.82, "toll": 129.04,
     "price": 58.0, "back_price": 48.0, "back_t": 32, "back_ratio": 0.62},
    {"lane": "lane2", "name": "海港市→田东锦鑫", "cargo": "煤炭", "km": 328.15, "toll": 99.37,
     "price": 59.0, "back_price": 51.0, "back_t": 32, "back_ratio": 0.58},
    {"lane": "map-qzbaise", "name": "临海市港→百山市", "cargo": "砂石", "km": 390.0, "toll": 150.0,
     "price": 68.0, "back_price": 56.0, "back_t": 28, "back_ratio": 0.45},
    {"lane": "map-fcglz", "name": "海港市→龙城市", "cargo": "水泥", "km": 455.0, "toll": 175.0,
     "price": 80.0, "back_price": 66.0, "back_t": 30, "back_ratio": 0.42},
    {"lane": "map-nnlz", "name": "新宁市→龙城市", "cargo": "钢材", "km": 235.0, "toll": 90.0,
     "price": 42.0, "back_price": 35.0, "back_t": 30, "back_ratio": 0.55},
    {"lane": "map-tsgcz", "name": "铁山港→崇山市", "cargo": "铝土矿", "km": 420.0, "toll": 162.0,
     "price": 74.0, "back_price": 60.0, "back_t": 28, "back_ratio": 0.40},
    {"lane": "map-pgqz", "name": "平果→临海市港", "cargo": "矿石", "km": 310.0, "toll": 119.0,
     "price": 55.0, "back_price": 45.0, "back_t": 28, "back_ratio": 0.50},
]


def _route_for(i: int, n: int) -> dict:
    if i <= 5:
        return ROUTES[0]
    if i <= 30:
        return ROUTES[0] if i % 2 == 1 else ROUTES[1]
    if i <= 42:
        return ROUTES[1] if i % 2 == 0 else ROUTES[2]
    if i <= 50:
        return ROUTES[3 + (i % 2)]
    return ROUTES[2 + (i - 51) % 5]


def build_rows(roster: list[dict]) -> list[tuple]:
    rows: list[tuple] = []
    n = len(roster)
    for idx, r in enumerate(roster, 1):
        plate = r["plate"]
        route = _route_for(idx, n)
        rng = random.Random(SEED + idx * 97)
        model = r.get("model") or "柳汽牵引车"
        cap = float(r.get("cap_t") or 32.0)
        cap = min(cap, 32.0)
        if idx <= 5:
            work_days = 21 + (idx % 3)          # 原表建档：高出勤
        elif 6 <= idx <= 11:
            work_days = rng.randint(12, 16)     # 车型不符：利用偏低
        elif 12 <= idx <= 17:
            work_days = rng.randint(15, 19)     # 28 吨车
        elif 18 <= idx <= 25:
            work_days = rng.randint(8, 13)      # 证照问题：停驶整修
        else:
            work_days = rng.randint(19, 23)
        work_days = min(work_days, DAYS)
        trips = max(1, int(round(work_days * rng.uniform(0.95, 1.15))))
        load_factor = rng.uniform(0.93, 0.995)
        loaded_trip_t = round(cap * load_factor, 2)
        loaded_t = round(trips * loaded_trip_t, 2)
        back_trips = int(round(trips * min(0.95, route["back_ratio"] * rng.uniform(0.75, 1.25))))
        back_trips = min(back_trips, trips)
        back_t = round(back_trips * route["back_t"] * rng.uniform(0.9, 1.0), 2)

        km = route["km"]
        loaded_km = round(trips * km * 1.02, 1)
        # 空驶 = 两端短驳空驶（约 6%）+ 未配到回程货的返空里程（按 92% 计）
        deadhead_km = round(trips * km * rng.uniform(0.04, 0.08), 1)
        empty_km = round(deadhead_km + (trips - back_trips) * km * rng.uniform(0.88, 0.96), 1)
        revenue = round(loaded_t * route["price"] + back_t * route["back_price"], 2)
        wage_cost = round(loaded_t * WAGE_T_OUT + back_t * WAGE_T_BACK, 2)
        energy_cost = round((loaded_km * KWH_LOADED + empty_km * KWH_EMPTY) * ELEC_PRICE * rng.uniform(0.94, 1.08), 2)
        maint_cost = round((loaded_km + empty_km) * MAINT_PER_KM * rng.uniform(0.9, 1.18), 2)
        toll_cost = round(trips * route["toll"] * rng.uniform(0.96, 1.04)
                          + back_trips * route["toll"] * 0.8 * rng.uniform(0.9, 1.05), 2)
        base_fixed = 12500.0 if "陕汽" in model else (9900.0 if "载货" in model else 11800.0)
        # 固定成本（折旧 / 电池月租 / 保险 / 管理）按本期 24/30 天分摊
        fixed_cost = round(base_fixed * DAYS / 30 * rng.uniform(0.97, 1.03), 2)
        mgmt_cost = round(revenue * 0.02 + 600.0, 2)
        total_cost = round(energy_cost + maint_cost + wage_cost + toll_cost + fixed_cost + mgmt_cost, 2)
        gross_profit = round(revenue - total_cost, 2)
        receivable = round(revenue * rng.uniform(0.08, 0.28), 2)
        settled = round(revenue - receivable, 2)
        rows.append((plate, OWN, f"{route['cargo']} · {route['name']}", route["lane"], model, cap, work_days,
                     trips, loaded_t, loaded_km, empty_km, revenue, energy_cost, maint_cost, wage_cost, toll_cost,
                     fixed_cost, mgmt_cost, total_cost, gross_profit, receivable, settled))
    return rows


def ensure(force: bool = False) -> None:
    """幂等：sim_vehicle_month 为空时按车队台账生成 55 台车月度台账。"""
    if not force and db.one("SELECT 1 AS x FROM sim_vehicle_month LIMIT 1"):
        return
    roster = db.q("SELECT * FROM fleet_roster WHERE carrier=? ORDER BY plate", (OWN,))
    if not roster:
        return
    rows = build_rows(roster)
    db.x("DELETE FROM sim_vehicle_month")
    db.many("INSERT INTO sim_vehicle_month VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)


def summary() -> dict:
    """整表合计（供经营问数 Q-FIN-01 / Q-OPS-02 / Q-UNIT-01 使用）。"""
    row = db.one(
        "SELECT COUNT(*) AS vehicles, COALESCE(SUM(work_days),0) AS work_days, COALESCE(SUM(trips),0) AS trips, "
        "COALESCE(SUM(loaded_t),0) AS loaded_t, COALESCE(SUM(loaded_km),0) AS loaded_km, "
        "COALESCE(SUM(empty_km),0) AS empty_km, COALESCE(SUM(revenue),0) AS revenue, "
        "COALESCE(SUM(energy_cost),0) AS energy_cost, COALESCE(SUM(maint_cost),0) AS maint_cost, "
        "COALESCE(SUM(wage_cost),0) AS wage_cost, COALESCE(SUM(toll_cost),0) AS toll_cost, "
        "COALESCE(SUM(fixed_cost),0) AS fixed_cost, COALESCE(SUM(mgmt_cost),0) AS mgmt_cost, "
        "COALESCE(SUM(total_cost),0) AS total_cost, COALESCE(SUM(gross_profit),0) AS gross_profit, "
        "COALESCE(SUM(receivable),0) AS receivable, COALESCE(SUM(settled),0) AS settled "
        "FROM sim_vehicle_month") or {}
    return {k: (v if k == "vehicles" else float(v or 0)) for k, v in row.items()}
