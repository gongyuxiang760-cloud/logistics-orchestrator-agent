"""车辆维保与档案管理（v0.27 · A11 VEH-009–VEH-013）。

一期边界（2026-12-26 用户确认）：
- 维保资料归集：5 类原始资料跟踪到位状态；真实数据待甲方下月（2027-01）提供，POC 标注「待甲方下月提供」。
- 工单事实校验：只查完整性 / 结构异常（缺里程、缺照片、缺单据、里程倒退、日期异常、疑似重复）；
  不判断配件是否真坏、价格是否合理——维保智能体检核列为二期，待数据到位后评估模型可行性。
- 出车前绕车检查：司机现有拍照流程保持不变；项目组只做图片内容辅助初标与预警（待人工确认），不替代安全管理流程、不阻断调度。
POC 里 5 条维保记录与 4 条绕车记录均为演练样例（source='演练样例'），不冒充真实到位数据。
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from .. import db, writes
from ..contract import envelope
from . import common as C

PHASE2_TEXT = "维保智能体检核（配件是否真坏、价格是否合理等）为二期规划；首期不做深度核验模型，待下月原始单据 / 照片 / 里程到位后再评估可行性。"
WALK_TEXT = "出车前绕车检查拍照流程保持不变；项目组仅协助图片内容辅助初标与预警（待人工确认），不替代现有安全管理流程，不阻断调度。"
DATA_TEXT = "5 类维保原始资料目前 0 项到位，全部标注「待甲方下月提供」；当前仅提供演练样例用于演示字段与事实校验，不混入真实数据。"


def _items() -> list[dict]:
    return db.q("SELECT * FROM maint_data_items ORDER BY id")


def readiness() -> dict:
    items = _items()
    got = sum(1 for i in items if i["status"] == "已提供")
    return {"items": items, "total": len(items), "ready": got, "pending": len(items) - got}


def _records() -> list[dict]:
    return db.q("SELECT * FROM maint_records ORDER BY plate, record_date, record_id")


def check_records() -> dict:
    """工单事实校验：只查字段完整性与结构异常。"""
    recs = _records()
    by_plate: dict[str, list[dict]] = defaultdict(list)
    for r in recs:
        by_plate[r["plate"]].append(r)
    today = C.today()
    seen: dict[tuple, str] = {}
    out = []
    for r in recs:
        issues = []
        if r["mileage_km"] is None:
            issues.append({"name": "缺里程", "level": "高", "why": "缺车辆运行里程，无法与工单日期 / 磨损评估关联"})
        if r["record_date"] and r["record_date"] > today:
            issues.append({"name": "日期异常", "level": "中", "why": f"维修日期 {r['record_date']} 晚于当前日期 {today}"})
        if not r["attachment"]:
            issues.append({"name": "缺维修单据", "level": "高", "why": "没有原始维修单据 / 结算清单"})
        if not r["photo"]:
            issues.append({"name": "缺维修照片", "level": "中", "why": "没有换件 / 损坏部位照片"})
        sig = (r["plate"], r["record_date"], r["items"], r["parts"], round(float(r["cost"] or 0), 2))
        if sig in seen:
            issues.append({"name": "疑似重复工单", "level": "中", "why": f"与 {seen[sig]} 车牌、日期、项目、配件、金额相同"})
        else:
            seen[sig] = r["record_id"]
        out.append(dict(r, issues=issues, ok=not issues))
    # 同车里程倒退：按日期顺序比较
    regressions: dict[str, dict] = {}
    for plate, rs in by_plate.items():
        prev = None
        for r in sorted(rs, key=lambda x: (x["record_date"] or "", x["record_id"])):
            if r["mileage_km"] is not None and prev is not None and r["mileage_km"] < prev["mileage_km"]:
                regressions[r["record_id"]] = {
                    "name": "里程倒退", "level": "高",
                    "why": f"本次里程 {r['mileage_km']} km 低于上次 {prev['mileage_km']} km（{prev['record_id']}，{prev['record_date']}）"}
            if r["mileage_km"] is not None:
                prev = r
    for item in out:
        if item["record_id"] in regressions:
            item["issues"].append(regressions[item["record_id"]])
            item["ok"] = False
    return {"records": out, "total": len(out), "ok": sum(1 for r in out if r["ok"]),
            "with_issue": sum(1 for r in out if not r["ok"]),
            "issue_count": sum(len(r["issues"]) for r in out),
            "by_name": {n: sum(1 for r in out for i in r["issues"] if i["name"] == n)
                        for n in ("缺里程", "缺维修照片", "缺维修单据", "里程倒退", "日期异常", "疑似重复工单")}}


def walkarounds() -> dict:
    rs = db.q("SELECT * FROM walkaround_checks ORDER BY check_id")
    return {"rows": rs, "total": len(rs),
            "todo": sum(1 for r in rs if r["status"] == "待初标"),
            "labeled": sum(1 for r in rs if r["status"] == "已初标"),
            "confirmed": sum(1 for r in rs if r["status"] == "已人工确认"),
            "warned": sum(1 for r in rs if r["warning"])}


def overview(ctx: dict) -> dict:
    rd, ck, wk = readiness(), check_records(), walkarounds()
    C.step(ctx, "读维保资料到位台账", f"{rd['total']} 类原始资料：已提供 {rd['ready']} 项、待甲方下月提供 {rd['pending']} 项（真实数据未到位）")
    C.step(ctx, "工单事实校验", f"演练样例 {ck['total']} 条：字段完整 {ck['ok']} 条、有问题 {ck['with_issue']} 条；"
                              f"问题 {ck['issue_count']} 处（只查完整性 / 结构异常）")
    C.step(ctx, "读绕车检查", f"演练 {wk['total']} 次：待初标 {wk['todo']}、已初标待人工确认 {wk['labeled']}、已人工确认 {wk['confirmed']}；"
                            f"辅助预警 {wk['warned']} 条（不替代安全流程）")
    concl = (f"车辆维保一期：5 类原始资料 {rd['ready']}/{rd['total']} 项到位（待甲方下月提供）；"
             f"演练样例 {ck['total']} 条工单事实校验发现 {ck['with_issue']} 条记录 {ck['issue_count']} 处结构问题；"
             f"绕车检查 {wk['total']} 次，{wk['todo']} 次待辅助初标、{wk['labeled']} 次已初标待人工确认；"
             f"维保智能体检核与部件磨损 / 价格模型列二期，首期不做深度核验。")
    data_rows = [{"编号": i["id"], "资料类别": i["name"], "是否必需": "是" if i["required"] else "否",
                  "到位状态": i["status"], "责任方": i["owner"], "计划时间": i["due"], "说明": i["note"],
                  "_tone": "ok" if i["status"] == "已提供" else "warn"} for i in rd["items"]]
    ck_rows = [{"工单号": r["record_id"], "车牌": r["plate"], "日期": r["record_date"],
                "里程(km)": r["mileage_km"] if r["mileage_km"] is not None else "—", "项目": r["work_type"],
                "配件": r["parts"], "金额(元)": f"{float(r['cost'] or 0):,.2f}", "来源": r["source"],
                "校验结果": "通过（仅结构校验）" if r["ok"] else "；".join(i["name"] for i in r["issues"]),
                "_tone": "ok" if r["ok"] else "bad"} for r in ck["records"]]
    wk_rows = [{"检查号": r["check_id"], "车牌": r["plate"], "司机": r["driver"], "时间": r["check_at"], "照片": r["photos"],
                "初标": r["label"], "预警": r["warning"] or "—", "状态": r["status"],
                "_tone": "warn" if r["warning"] else ""} for r in wk["rows"]]
    blocks = [
        {"type": "note", "tone": "warn", "text": DATA_TEXT + " 首期边界：" + PHASE2_TEXT},
        {"type": "kpis", "items": [
            C.kpi("资料到位", f"{rd['ready']}/{rd['total']}", "项", "warn", {"name": "maint.data_items", "params": {}}),
            C.kpi("演练工单", ck["total"], "条", "", {"name": "maint.check", "params": {}}),
            C.kpi("事实校验问题", ck["issue_count"], "处", "bad" if ck["issue_count"] else "ok", {"name": "maint.check", "params": {}}),
            C.kpi("绕车待人工确认", wk["todo"] + wk["labeled"], "次", "warn", {"name": "maint.walkaround", "params": {}}),
        ]},
        {"type": "table", "title": "维保原始资料到位清单（真实数据待甲方下月提供）",
         "columns": ["编号", "资料类别", "是否必需", "到位状态", "责任方", "计划时间"], "rows": data_rows, "max_rows": 6},
        {"type": "table", "title": "工单事实校验（演练样例；只查字段 / 结构异常，不判断配件真坏或价格合理）",
         "columns": ["工单号", "车牌", "日期", "里程(km)", "项目", "配件", "金额(元)", "来源", "校验结果"],
         "rows": ck_rows, "max_rows": 6},
        {"type": "table", "title": "出车前绕车检查 · 辅助初标（流程不变，不替代安全管理）",
         "columns": ["检查号", "车牌", "司机", "时间", "照片", "初标", "预警", "状态"], "rows": wk_rows, "max_rows": 6},
        {"type": "note", "text": WALK_TEXT},
        {"type": "chips", "items": [
            {"label": "资料到位清单", "act": {"name": "maint.data_items", "params": {}}},
            {"label": "工单事实校验", "act": {"name": "maint.check", "params": {}}},
            {"label": "绕车检查初标", "act": {"name": "maint.walkaround", "params": {}}},
            {"label": "二期训练数据清单", "act": {"name": "maint.train_manifest", "params": {}}},
            {"label": "补录维保记录", "act": {"name": "maint.record_form", "params": {}}},
            {"label": "钉到看板", "pin": True},
        ]},
    ]
    return envelope("vehicle", concl, blocks,
                    data={"table": {"columns": ["资料类别", "到位状态", "计划时间"], "rows": data_rows}},
                    basis={"rules": ["VEH-003", "VEH-009", "VEH-010", "VEH-011", "VEH-012", "VEH-013", "POC-91", "POC-92", "POC-93"],
                           "source": ["维保资料到位台账（待甲方下月提供）", "维保演练样例", "绕车检查演练记录"],
                           "read_at": db.now()},
                    status={"readiness": {"total": rd["total"], "ready": rd["ready"]},
                            "fact_check": {"total": ck["total"], "issues": ck["issue_count"]},
                            "walkaround": {"total": wk["total"], "todo": wk["todo"], "labeled": wk["labeled"], "confirmed": wk["confirmed"]}})


def act_data_items(ctx: dict, params: dict) -> dict:
    rd = readiness()
    rows = [{"编号": i["id"], "资料类别": i["name"], "必要性": "必需" if i["required"] else "可选", "状态": i["status"],
             "责任方": i["owner"], "计划到位": i["due"], "用途 / 要求": i["note"],
             "_tone": "ok" if i["status"] == "已提供" else "warn"} for i in rd["items"]]
    return {"expand": [
        {"type": "note", "tone": "warn", "text": DATA_TEXT},
        {"type": "table", "title": f"维保资料到位台账（已提供 {rd['ready']}/{rd['total']} 项）",
         "columns": ["编号", "资料类别", "必要性", "状态", "责任方", "计划到位", "用途 / 要求"], "rows": rows},
        {"type": "note", "text": "到位后动作：项目组按 5 类资料核对完整性 → 评估能否支撑二期维保核验模型（刹车片磨损与里程、配件价格合理性等）→ 输出可行性结论再决定是否开发。"}]}


def act_check(ctx: dict, params: dict) -> dict:
    ck = check_records()
    rows = []
    for r in ck["records"]:
        rows.append({"工单号": r["record_id"], "车牌": r["plate"], "日期": r["record_date"],
                     "里程(km)": r["mileage_km"] if r["mileage_km"] is not None else "—", "项目": r["work_type"],
                     "配件": r["parts"], "金额(元)": f"{float(r['cost'] or 0):,.2f}", "维修单位": r["shop"],
                     "单据": r["attachment"] or "—", "照片": r["photo"] or "—", "来源": r["source"],
                     "校验结果": "通过（仅结构校验）" if r["ok"] else "；".join(f"{i['level']}·{i['name']}：{i['why']}" for i in r["issues"]),
                     "_tone": "ok" if r["ok"] else "bad"})
    by = ck["by_name"]
    return {"expand": [
        {"type": "note", "tone": "warn", "text": "事实校验只查：缺里程、缺照片、缺单据、里程倒退、日期异常、疑似重复工单；"
                                                "不判断配件是否真坏、价格是否合理（二期模型）。当前为演练样例，非真实维保数据。"},
        {"type": "kv", "title": "事实校验汇总", "items": [
            ["记录数", f"{ck['total']} 条（通过 {ck['ok']} 条 / 有问题 {ck['with_issue']} 条）"],
            ["问题合计", f"{ck['issue_count']} 处"],
            ["按类型", "、".join(f"{k} {v}" for k, v in by.items() if v) or "无"],
            ["二期边界", PHASE2_TEXT]]},
        {"type": "table", "title": "工单事实校验明细（演练样例）",
         "columns": ["工单号", "车牌", "日期", "里程(km)", "项目", "配件", "金额(元)", "单据", "照片", "校验结果"],
         "rows": rows, "max_rows": 10}]}


def act_walkaround(ctx: dict, params: dict) -> dict:
    wk = walkarounds()
    rows = []
    for r in wk["rows"]:
        acts = []
        if r["status"] == "待初标":
            acts.append({"label": "AI 辅助初标", "act": {"name": "maint.walkaround_label", "params": {"check_id": r["check_id"]}}})
        elif r["status"] == "已初标":
            acts.append({"label": "人工确认", "act": {"name": "maint.walkaround_confirm", "params": {"check_id": r["check_id"]}}})
        rows.append({"检查号": r["check_id"], "车牌": r["plate"], "司机": r["driver"], "检查时间": r["check_at"],
                     "照片数": r["photos"], "初标": r["label"], "预警": r["warning"] or "—", "状态": r["status"],
                     "人工确认": f"{C.uname(r['confirmed_by'])} {r['confirmed_at']}" if r["confirmed_by"] else "—",
                     "_tone": "warn" if r["warning"] else ("warn" if r["status"] == "待初标" else "ok"),
                     "_acts": acts})
    return {"expand": [
        {"type": "note", "text": WALK_TEXT},
        {"type": "kv", "title": "绕车检查辅助初标汇总", "items": [
            ["检查次数", f"{wk['total']} 次（待初标 {wk['todo']} / 已初标待人工确认 {wk['labeled']} / 已人工确认 {wk['confirmed']}）"],
            ["辅助预警", f"{wk['warned']} 条（仅提醒，待人工确认；不阻断调度）"],
            ["流程边界", "司机仍按原流程出车前绕车拍照上传；AI 初标结果仅作为辅助参考，不替代安全管理流程"]]},
        {"type": "table", "title": "绕车检查记录与辅助初标（点行处理）",
         "columns": ["检查号", "车牌", "司机", "检查时间", "照片数", "初标", "预警", "状态"], "rows": rows, "max_rows": 10}]}


def act_train_manifest(ctx: dict, params: dict) -> dict:
    rd = readiness()
    rows = [{"编号": i["id"], "数据类别": i["name"], "到位状态": i["status"], "责任方": i["owner"],
             "计划到位": i["due"], "二期用途": {
                 "MD-01": "识别配件名称 / 数量 / 单价，训练价格合理性比对",
                 "MD-02": "判断换件 / 损坏真实性（图像辅助）",
                 "MD-03": "评估磨损与运行里程关联（如刹车片 vs 里程）",
                 "MD-04": "车辆检测结论与维修记录交叉验证",
                 "MD-05": "汇总台账与原始单据一致性、配件价格基线"}.get(i["id"], "二期模型训练 / 评估"),
             "_tone": "warn"} for i in rd["items"]]
    return {"expand": [
        {"type": "note", "tone": "warn", "text": "二期训练数据清单：维保智能体检核列为二期规划；首期不训练模型，待甲方下月提供以下 5 类原始资料后，先做数据质量与可行性评估。"},
        {"type": "table", "title": "二期训练数据清单（当前均待甲方下月提供）",
         "columns": ["编号", "数据类别", "到位状态", "责任方", "计划到位", "二期用途"], "rows": rows},
        {"type": "note", "text": "需要的一手数据：原始维修单据（配件 / 单价 / 工时）、维修照片、车辆运行里程、检测 / 评定表、工单汇总表与配件价格。到位前不出「配件真坏 / 价格合理」结论。"}]}


def act_record_form(ctx: dict, params: dict) -> dict:
    plates = [v["plate"] for v in db.q("SELECT plate FROM vehicles ORDER BY plate")]
    return {"expand": [
        {"type": "note", "tone": "warn", "text": "补录仅用于演练样例 / 手工归档；会写入维保台账并参与事实校验（只查字段 / 结构异常）。真实原始资料待甲方下月提供。"},
        {"type": "form", "title": "补录维保记录（演练）", "submit": {"label": "保存并校验", "act": "maint.record_upload"},
         "fields": [
             {"key": "plate", "label": "车牌", "value": plates[0] if plates else "", "placeholder": "须为现有车辆，例：" + (plates[0] if plates else "")},
             {"key": "record_date", "label": "维修日期", "value": C.today(), "placeholder": "YYYY-MM-DD"},
             {"key": "mileage_km", "label": "当前里程（km）", "value": "", "placeholder": "必填，整数；缺里程会被事实校验标出"},
             {"key": "work_type", "label": "维修类型", "value": "修理", "placeholder": "例：二级维护 / 修理 / 检测 / 换件"},
             {"key": "items", "label": "维修项目", "value": "", "placeholder": "必填，例：更换刹车片"},
             {"key": "parts", "label": "配件", "value": "", "placeholder": "例：刹车片×1副"},
             {"key": "cost", "label": "金额（元）", "value": "", "placeholder": "例：1860"},
             {"key": "shop", "label": "维修单位", "value": "", "placeholder": "例：服务站"},
             {"key": "attachment", "label": "原始维修单据索引", "value": "", "placeholder": "例：结算单_006.jpg（可空，空则标缺单据）"},
             {"key": "photo", "label": "维修 / 换件照片索引", "value": "", "placeholder": "例：照片_006.jpg（可空，空则标缺照片）"},
         ]}]}


def act_record_upload(ctx: dict, params: dict) -> dict:
    writes.require(ctx["user"], "vehicle.edit")
    vals = params.get("values") or params
    plate = (vals.get("plate") or "").strip()
    if not plate or not db.one("SELECT 1 AS x FROM vehicles WHERE plate=?", (plate,)):
        raise writes.Denied("车牌须为现有车辆")
    record_date = (vals.get("record_date") or "").strip()
    try:
        date.fromisoformat(record_date)
    except ValueError:
        raise writes.Denied("维修日期格式应为 YYYY-MM-DD")
    mileage_raw = (vals.get("mileage_km") or "").strip()
    try:
        mileage = int(mileage_raw) if mileage_raw else None
        if mileage is not None and mileage < 0:
            raise ValueError
    except ValueError:
        raise writes.Denied("当前里程应为非负整数（可空，但缺里程会被事实校验标出）")
    work_type = (vals.get("work_type") or "").strip()
    items = (vals.get("items") or "").strip()
    if not work_type or not items:
        raise writes.Denied("维修类型与维修项目必填")
    cost_raw = (vals.get("cost") or "0").strip() or "0"
    try:
        cost = round(float(cost_raw), 2)
        if cost < 0:
            raise ValueError
    except ValueError:
        raise writes.Denied("金额应为非负数字")
    existing = [r["record_id"] for r in db.q("SELECT record_id FROM maint_records")]
    n = len(existing) + 1
    while f"MR-{n:03d}" in existing:
        n += 1
    rid = f"MR-{n:03d}"
    snap = {"record_id": rid, "plate": plate, "record_date": record_date, "mileage_km": mileage,
            "work_type": work_type, "items": items, "parts": (vals.get("parts") or "").strip(),
            "cost": cost, "shop": (vals.get("shop") or "").strip(),
            "attachment": (vals.get("attachment") or "").strip() or None,
            "photo": (vals.get("photo") or "").strip() or None,
            "note": "手工补录（演练样例，仅演示字段与事实校验，不代表真实到位）"}
    a = C.draft_action(ctx, "maint.record", "本岗确认", snap, label="保存并校验", title="补录维保记录（演练）",
                       question="确认后写入维保台账并参与事实校验；只查字段 / 结构异常，不判断配件是否真坏、价格是否合理。",
                       rows=[["工单号", rid], ["车牌", plate], ["维修日期", record_date],
                             ["里程（km）", str(mileage) if mileage is not None else "空（将被标缺里程）"],
                             ["项目 / 配件", f"{work_type} / {items}"], ["金额", f"{cost:,.2f} 元"],
                             ["单据 / 照片", f"{snap['attachment'] or '空'} / {snap['photo'] or '空'}"]],
                       ok_label="确认入档")
    return {"ask": C.ask_from_action(a)}


def act_walkaround_label(ctx: dict, params: dict) -> dict:
    writes.require(ctx["user"], "vehicle.edit")
    r = db.one("SELECT * FROM walkaround_checks WHERE check_id=?", (params["check_id"],))
    if not r:
        raise writes.Denied("检查记录不存在")
    if r["status"] != "待初标":
        raise writes.Denied("这次检查已初标或已人工确认")
    label, warning = "正常", ""
    snap = {"action": "label", "check_id": r["check_id"], "label": label, "warning": warning}
    a = C.draft_action(ctx, "maint.walkaround", "本岗确认", snap, label="记录辅助初标", title="绕车检查 · 图片辅助初标（演练）",
                       question="AI 图片初标仅作辅助参考，不替代出车前绕车检查与安全管理流程，也不阻断调度；结果标记为待人工确认。",
                       rows=[["检查号", r["check_id"]], ["车牌", r["plate"]], ["司机", r["driver"]],
                             ["初标结果", "正常（未发现明显异常；模拟初标，待人工确认）"],
                             ["流程边界", "原绕车拍照流程不变；只提示，不阻断"]],
                       ok_label="保存初标（待人工确认）")
    return {"ask": C.ask_from_action(a)}


def act_walkaround_confirm(ctx: dict, params: dict) -> dict:
    writes.require(ctx["user"], "vehicle.edit")
    r = db.one("SELECT * FROM walkaround_checks WHERE check_id=?", (params["check_id"],))
    if not r:
        raise writes.Denied("检查记录不存在")
    if r["status"] != "已初标":
        raise writes.Denied("只有已辅助初标、待人工确认的记录可以确认")
    snap = {"action": "confirm", "check_id": r["check_id"]}
    a = C.draft_action(ctx, "maint.walkaround", "本岗确认", snap, label="人工确认", title="绕车检查 · 人工确认初标结果",
                       question="确认后记录人工确认人与时间；如发现安全风险仍走现有安全管理流程，不由智能体阻断调度。",
                       rows=[["检查号", r["check_id"]], ["车牌", r["plate"]], ["初标", r["label"]],
                             ["预警", r["warning"] or "—"], ["流程边界", "不替代现有安全管理流程"]],
                       ok_label="确认初标结果")
    return {"ask": C.ask_from_action(a)}


ACTS = {
    "maint.overview": overview,
    "maint.data_items": act_data_items,
    "maint.check": act_check,
    "maint.walkaround": act_walkaround,
    "maint.train_manifest": act_train_manifest,
    "maint.record_form": act_record_form,
    "maint.record_upload": act_record_upload,
    "maint.walkaround_label": act_walkaround_label,
    "maint.walkaround_confirm": act_walkaround_confirm,
    # 设计文档 / Plan 里的动作名别名（实现与文档同名兼容）
    "maint.readiness": act_data_items,
    "maint.records": act_check,
    "maint.boundary": act_train_manifest,
    "maint.record_save": act_record_upload,
}


@writes.register("maint.record")
def exec_record(snap: dict, uid: str, ctx: dict) -> dict:
    db.x("INSERT INTO maint_records(record_id,plate,record_date,mileage_km,work_type,items,parts,cost,shop,source,attachment,photo,created_by,created_at,note)"
         " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
         (snap["record_id"], snap["plate"], snap["record_date"], snap["mileage_km"], snap["work_type"], snap["items"],
          snap["parts"], snap["cost"], snap["shop"], "手工补录（演练）", snap["attachment"], snap["photo"], uid, db.now(), snap["note"]))
    db.audit(uid, "maint.record.add", snap["record_id"], ctx.get("task_id", ""),
             {"plate": snap["plate"], "work_type": snap["work_type"], "cost": snap["cost"], "mileage_km": snap["mileage_km"]})
    return {"summary": f"已补录维保记录 {snap['record_id']}（{snap['plate']} {snap['record_date']}，{snap['work_type']}：{snap['items']}）；"
                       f"来源标为手工补录（演练样例），将参与事实校验", "module": "vehicle"}


@writes.register("maint.walkaround")
def exec_walkaround(snap: dict, uid: str, ctx: dict) -> dict:
    r = db.one("SELECT * FROM walkaround_checks WHERE check_id=?", (snap["check_id"],))
    if not r:
        raise writes.Denied("检查记录不存在")
    now = db.now()
    if snap["action"] == "label":
        if r["status"] != "待初标":
            raise writes.Denied("这次检查已初标或已人工确认")
        db.x("UPDATE walkaround_checks SET label=?, warning=?, status=?, note=? WHERE check_id=?",
             (snap["label"], snap["warning"], "已初标",
              (r["note"] or "") + "；图片辅助初标（模拟）：未发现明显异常，待人工确认", snap["check_id"]))
        db.audit(uid, "maint.walkaround.label", snap["check_id"], ctx.get("task_id", ""),
                 {"plate": r["plate"], "label": snap["label"], "warning": snap["warning"], "note": "辅助初标，待人工确认；不替代安全流程"})
        return {"summary": f"已完成 {snap['check_id']}（{r['plate']}）图片辅助初标：{snap['label']}，待人工确认；不替代现有安全管理流程", "module": "vehicle"}
    if snap["action"] == "confirm":
        if r["status"] != "已初标":
            raise writes.Denied("只有已辅助初标、待人工确认的记录可以确认")
        db.x("UPDATE walkaround_checks SET status=?, confirmed_by=?, confirmed_at=?, note=? WHERE check_id=?",
             ("已人工确认", uid, now, (r["note"] or "") + f"；人工确认：{C.uname(uid)}", snap["check_id"]))
        db.audit(uid, "maint.walkaround.confirm", snap["check_id"], ctx.get("task_id", ""),
                 {"plate": r["plate"], "label": r["label"], "warning": r["warning"]})
        return {"summary": f"已人工确认 {snap['check_id']}（{r['plate']}）初标结果「{r['label']}」；安全处置仍按现有流程", "module": "vehicle"}
    raise writes.Denied("未知的绕车检查操作")
