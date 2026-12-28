"""货源发现（A01）与政策监测（A02）：变化类型由本次快照与上次快照比对现算。"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta
from typing import Any, Optional
from urllib.parse import urlparse

from .. import db, writes
from ..adapters import public_sources as P
from ..contract import envelope
from . import common as C

LEAD_NEED = ("新增", "状态变化", "补充公告")
REJECT_REASONS = ["不是运输需求", "区域不在范围", "已有承运方", "重复线索"]


def _snaps(table: str) -> tuple[dict, dict]:
    prev = {r["item_id"]: json.loads(r["data"]) for r in db.q(f"SELECT * FROM {table} WHERE run='prev'")}
    curr = {r["item_id"]: json.loads(r["data"]) for r in db.q(f"SELECT * FROM {table} WHERE run='curr'")}
    return prev, curr


def lead_items() -> list[dict]:
    prev, curr = _snaps("lead_snapshots")
    marks = {m["item_id"]: m for m in db.q("SELECT * FROM lead_marks")}
    out = []
    for iid, it in curr.items():
        p = prev.get(iid)
        if p is None:
            ch = "新增"
        elif it["status"] == "已截止":
            ch = "已截止"
        elif it["status"] != p["status"]:
            ch = "状态变化"
        elif it["addenda"] > p["addenda"]:
            ch = "补充公告"
        else:
            ch = "无变化"
        it = dict(it, change=ch, mark=marks.get(iid))
        out.append(it)
    order = {"新增": 0, "状态变化": 1, "补充公告": 2, "无变化": 3, "已截止": 4}
    return sorted(out, key=lambda i: (order[i["change"]], i["id"]))


def policy_items() -> list[dict]:
    prev, curr = _snaps("policy_snapshots")
    today = C.today()
    h = lambda it: hashlib.sha256(it["excerpt"].encode()).hexdigest()
    out = []
    for iid, it in curr.items():
        p = prev.get(iid)
        if it.get("valid_to") and it["valid_to"] < today:
            ch = "已失效"
        elif p is None:
            ch = "新增"
        elif h(it) != h(p):
            ch = "修订"
        elif it.get("attachments", 0) > p.get("attachments", 0):
            ch = "补充"
        else:
            ch = "无变化"
        out.append(dict(it, change=ch))
    return sorted(out, key=lambda i: i["id"])


def lead_overview(ctx: dict) -> dict:
    items = lead_items()
    cnt = {k: sum(1 for i in items if i["change"] == k) for k in ("新增", "状态变化", "补充公告", "无变化", "已截止")}
    need = cnt["新增"] + cnt["状态变化"] + cnt["补充公告"]
    open_bid = sum(1 for i in items if i["kind"] == "直接需求" and i["change"] != "已截止")
    C.step(ctx, "读采集快照", f"{last_run_text()}；货源快照里 {len(items)} 条")
    C.step(ctx, "与上次比对", "；".join(f"{k} {v}" for k, v in cnt.items()) + f"；在招运输招标 {open_bid} 条")
    scope = db.kv_get("lead_scope")
    auth = [s["name"] for s in scope["sources"] if s["mode"] == "auth"]
    concl = (f"{window_text('lead')}监测到 {len(items)} 条：需要你看 {need} 条（新增 {cnt['新增']}、有变化 "
             f"{cnt['状态变化'] + cnt['补充公告']}），在招运输招标 {open_bid} 条；已截止 {cnt['已截止']} 条留作线路参考；"
             f"无变化 {cnt['无变化']} 条不再推送")
    rows = [{"类型": i["kind"], "标题": i["short"], "品类": i["cargo"], "区域": i["region"], "时间": i["date"],
             "相对上次": i["change"], "下一步": (f"已{i['mark']['mark']}" if i["mark"] else i["next"]),
             "_act": {"name": "lead.card", "params": {"id": i["id"]}},
             "_tone": "warn" if i["change"] in LEAD_NEED else ""} for i in _shown(items, LEAD_NEED)]
    blocks = [
        {"type": "kpis", "items": [C.kpi("需要你看", need, "条", "warn"), C.kpi("在招运输招标", open_bid, "条"),
                                   C.kpi("已截止参考", cnt["已截止"], "条"), C.kpi("无变化不推送", cnt["无变化"], "条")]},
        {"type": "note", "text": f"覆盖盲区：{'、'.join(auth)}需站方授权，只登记不自动抓取；变化类型由本次与上次采集快照比对得出；"
                                 + last_run_text()},
        {"type": "table", "title": "商机清单（点行看商机卡）" + _hidden_note(items, rows), "columns": ["类型", "标题", "品类", "区域", "时间", "相对上次", "下一步"], "rows": rows},
        {"type": "chips", "items": [{"label": "监测范围", "act": {"name": "lead.scope", "params": {}}},
                                    {"label": "我的关注词", "act": {"name": "watch.list", "params": {"module": "lead"}}},
                                    {"label": "政策与货源关联", "ask": "政策和货源有什么关联", "intent": "policy.rel"},
                                    {"label": "钉到看板", "pin": True}]},
    ]
    return envelope("lead", concl, blocks, data={"table": {"columns": ["标题", "相对上次"], "rows": rows}},
                    basis={"rules": ["LEAD-001", "LEAD-004"], "source": ["公开原文采集快照（上次 / 本次）"], "read_at": db.now()},
                    status={"changes": cnt})


def act_lead_card(ctx: dict, params: dict) -> dict:
    it = next(i for i in lead_items() if i["id"] == params["id"])
    pols = {p["id"]: p for p in policy_items()}
    blocks = [
        {"type": "kv", "title": it["title"], "items": [
            ["相对上次", f"{it['change']}（{it['changeNote']}）"], ["货物", it["goods"]], ["运输", it["transport"]],
            ["时间", it["timeInfo"]], ["企业", it["firms"]], ["商机分析", it["analysis"]],
            ["已明确", "、".join(it["known"])], ["待人工确认", "、".join(it["toVerify"])],
            ["提醒", "起讫、货量、货权人核实前不报价、不派车"]]},
        {"type": "links", "title": "信息依据", "items": [{"label": b["label"], "url": b["url"],
                                                       "note": f"{b['loc']} · {b['level']}" + ("（须找回原件）" if "转述" in b["level"] or "新闻" in b["level"] else "")}
                                                      for b in it["basis"]]},
    ]
    # 关联政策 = 商机自身引用 ∪ 政策快照里指向本商机的 leadIds（新采集线索 policyIds 为空也能反向关联）
    pids = list(it.get("policyIds") or [])
    for p in pols.values():
        if it["id"] in (p.get("leadIds") or []) and p["id"] not in pids:
            pids.append(p["id"])
    chips = [{"label": f"关联政策：{pols[pid]['title'][:14]}…", "act": {"name": "policy.card", "params": {"id": pid}}}
             for pid in pids if pid in pols]
    if C.has_perm(ctx["user"], "lead.edit"):
        chips += [{"label": "标记跟进", "act": {"name": "lead.follow_draft", "params": {"id": it["id"]}}},
                  {"label": "退回误报", "act": {"name": "lead.reject_draft", "params": {"id": it["id"]}}}]
    if it.get("calcAsk"):
        chips.append({"label": "拿这条线路去测算", "ask": it["calcAsk"], "intent": "calc"})
    chips.append({"label": f"关注「{it['cargo']}」", "act": {"name": "watch.add", "params": {"module": "lead", "word": it["cargo"]}}})
    blocks.append({"type": "chips", "items": chips})
    return {"expand": blocks}


def act_follow_draft(ctx: dict, params: dict) -> dict:
    it = next(i for i in lead_items() if i["id"] == params["id"])
    a = C.draft_action(ctx, "lead.follow", "本岗确认", {"id": it["id"], "mark": "跟进", "title": it["short"]},
                       label="标记跟进", title="标记跟进", question=f"把「{it['short']}」标为跟进，推给市场部。",
                       rows=[["下一步", it["next"]]], ok_label="确认跟进")
    return {"ask": C.ask_from_action(a)}


def act_reject_draft(ctx: dict, params: dict) -> dict:
    it = next(i for i in lead_items() if i["id"] == params["id"])
    reason = params.get("reason")
    if not reason:
        return {"ask": {"kind": "choose", "title": "退回误报", "question": "选退回理由（理由会回灌筛选规则）：",
                        "options": [{"label": r, "act": {"name": "lead.reject_draft", "params": {"id": it["id"], "reason": r}}}
                                    for r in REJECT_REASONS], "allow_text": True,
                        "text_act": {"name": "lead.reject_draft", "params": {"id": it["id"]}, "param": "reason"}}}
    a = C.draft_action(ctx, "lead.reject", "本岗确认", {"id": it["id"], "mark": "退回", "reason": reason, "title": it["short"]},
                       label="退回误报", title="退回误报", question=f"退回「{it['short']}」。", rows=[["理由", reason]],
                       ok_label="确认退回")
    return {"ask": C.ask_from_action(a)}


@writes.register("lead.follow")
@writes.register("lead.reject")
def exec_mark(snap: dict, uid: str, ctx: dict) -> dict:
    db.x("INSERT OR REPLACE INTO lead_marks VALUES(?,?,?,?,?)", (snap["id"], snap["mark"], snap.get("reason"), uid, db.now()))
    return {"summary": f"「{snap['title']}」已{snap['mark']}" + (f"（理由：{snap['reason']}）" if snap.get("reason") else ""),
            "module": "lead"}


DEFAULT_SECTORS = P.DEFAULT_SECTORS
DEFAULT_BUSINESS = P.DEFAULT_BUSINESS
MODULE_CN = {"lead": "货源发现", "policy": "政策监测"}
MODE_CN = {"auto": "自动采集", "auth": "需授权只登记"}


def _scope_extra(scope: dict) -> tuple[list[str], list[str]]:
    """用户选择的关注板块 / 业务 → (商机筛选词, 政策筛选词)。"""
    sectors = [w.strip() for w in re.split(r"[、，,；;]", scope.get("sectors", DEFAULT_SECTORS)) if w.strip()]
    biz = [w.strip() for w in re.split(r"[、，,；;]", scope.get("business", DEFAULT_BUSINESS)) if w.strip()]
    lead_words: list[str] = []
    policy_words: list[str] = []
    for sec in sectors:
        kws = list(P.SECTOR_KW.get(sec, [])) or list(P.BIZ.get(sec, [sec]))
        lead_words += kws
        policy_words += kws
    for b in biz:
        kws = list(P.BUSINESS_KW.get(b, [])) or [b]
        if not kws:
            for cname, ws in CARGO_MAP:
                if b in cname or cname in b:
                    kws += list(ws)
        lead_words += kws
        policy_words += kws
    out: list[str] = []
    for w in lead_words:
        if w and w not in out:
            out.append(w)
    p_out: list[str] = []
    for w in policy_words + sectors + biz:
        if w and w not in p_out:
            p_out.append(w)
    return out, p_out


def _policy_extra() -> list[str]:
    _, words = _scope_extra(db.kv_get("lead_scope", {}).get("scope", {}))
    return words


def _src_module(x: dict) -> str:
    if x.get("module") in ("lead", "policy"):
        return x["module"]
    return "policy" if str(x.get("id", "")).startswith("P") else "lead"


def active_sources() -> list[dict]:
    """把用户维护的监测源登记表转成采集器可用的源清单（尊重启用 / 停用 / 新增 / 改名 / 改链接）。"""
    sc = db.kv_get("lead_scope") or {}
    reg = sc.get("sources") or []
    if not reg:
        return list(P.SOURCES)
    builtin = {x["id"]: x for x in P.SOURCES}
    out = []
    for x in reg:
        url = (x.get("url") or "").strip()
        if not url:
            continue
        mod = _src_module(x)
        b = builtin.get(x.get("id"))
        if x.get("mode") == "auth":
            out.append({"id": x["id"], "module": mod, "name": x.get("name") or url, "kind": "auth",
                        "level": x.get("kind") or "需授权", "mode": "auth", "url": url})
            continue
        if not x.get("on", True):
            continue
        if b and not x.get("custom"):
            item = dict(b, name=x.get("name") or b["name"], url=url, module=mod)
        else:
            item = {"id": x["id"], "module": mod, "name": x.get("name") or url, "kind": "generic",
                    "level": x.get("kind") if x.get("kind") in ("官方原文", "标题级", "行业网站") else "标题级",
                    "url": url, "mode": "auto"}
        out.append(item)
    return out


def _norm_source_url(raw: str) -> str:
    url = (raw or "").strip()
    if not re.match(r"^https?://[^\s/]+\.[^\s/]+", url, re.I):
        raise writes.Denied("网址要以 http:// 或 https:// 开头并包含完整域名，例如 https://example.gov.cn/list/")
    host = (urlparse(url).hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "0.0.0.0") or host.endswith(".local"):
        raise writes.Denied("不能登记本机或内网地址，请填公开网站")
    return url


def _find_source(sc: dict, sid: str) -> Optional[dict]:
    return next((x for x in sc.get("sources") or [] if x.get("id") == sid), None)


def _next_source_id(sc: dict) -> str:
    have = {x.get("id") for x in sc.get("sources") or []}
    n = len(sc.get("sources") or []) + 1
    while f"SN{n}" in have:
        n += 1
    return f"SN{n}"


# —— v0.35 聚焦具体货源：重点企业 / 重点项目档案、渠道绑定与一句话新建 ——
FOCUS_CARGO_WORDS = ["砂石骨料", "砂石", "水泥", "熟料", "钢材", "钢铁", "煤炭", "焦炭", "矿石", "铝土", "铝材",
                     "食糖", "白糖", "甘蔗", "粮食", "农产品", "集装箱", "港口集疏运", "沥青", "土石方", "矿建",
                     "工程物资", "大宗原料", "能源", "设备"]
FOCUS_EVENT_WORDS = ["运输招标", "运输服务采购", "运输采购", "运输需求", "招标", "采购公告", "中标公告", "中标",
                     "开工", "施工", "扩产", "投产", "搬迁", "立项", "环评"]
FOCUS_CMD = ["帮我关注一下", "帮我关注", "帮我盯着点", "帮我盯着", "帮我盯住", "帮我盯", "帮我跟进", "帮我看看", "帮我",
             "关注一下", "关注", "盯着点", "盯着", "盯紧", "盯住", "盯", "看住", "跟踪", "跟进", "麻烦", "请", "我想", "我要", "想", "要"]
FOCUS_GENERIC = {"我", "我们", "货源", "货运", "运输", "物流", "华南", "最近", "项目", "公司", "企业", "这个公司", "这个项目",
                 "运输招标", "招标", "采购", "中标", "货源线索", "这个公众号", "这个网站"}


def _find_focus(sc: dict, fid: str) -> Optional[dict]:
    return next((x for x in sc.get("focus") or [] if x.get("id") == fid), None)


def _next_focus_id(sc: dict) -> str:
    have = {x.get("id") for x in sc.get("focus") or []}
    n = len(sc.get("focus") or []) + 1
    while f"FT{n}" in have:
        n += 1
    return f"FT{n}"


def _focus_channels(sc: dict, f: dict) -> list[dict]:
    out = []
    for sid in f.get("channel_ids") or []:
        s = _find_source(sc, sid)
        if not s:
            continue
        out.append({"type": s.get("column") or "信息源", "name": s.get("name"), "url": s.get("url"),
                    "mode": s.get("mode", "auto"), "source_id": sid, "note": s.get("note", "")})
    for ch in f.get("channels") or []:
        out.append(dict(ch))
    return out


def _focus_channel_summary(chs: list[dict]) -> str:
    if not chs:
        return "—（待补渠道）"
    parts = []
    for c in chs:
        tag = "授权登记" if c.get("mode") == "auth" else "自动"
        parts.append(f"{c.get('name') or c.get('url')}［{c.get('type', '渠道')}·{tag}］")
    return "；".join(parts)


def _focus_rows(sc: dict) -> list[dict]:
    rows = []
    for f in sc.get("focus") or []:
        rows.append({"聚焦对象": f.get("target", ""), "类型": f.get("type", ""), "关注品类": f.get("cargo", ""),
                     "区域": f.get("region", ""), "绑定渠道": _focus_channel_summary(_focus_channels(sc, f)),
                     "核实方式": f.get("verify", ""), "状态": f.get("status", "已登记"),
                     "_acts": [{"label": "改", "act": {"name": "lead.focus_edit", "params": {"id": f["id"]}}},
                               {"label": "删", "act": {"name": "lead.focus_delete", "params": {"id": f["id"]}}}]})
    return rows


def _strip_focus_cmd(text: str) -> str:
    t = (text or "").strip(" ：:，,。")
    changed = True
    while changed:
        changed = False
        for c in FOCUS_CMD:
            if t.startswith(c) and len(t) > len(c):
                t = t[len(c):].strip(" ：:，,。")
                changed = True
    return t


def _parse_focus_brief(sc: dict, brief: str) -> dict:
    text = (brief or "").strip()
    url = _extract_url(text)
    body = text.replace(url, " ") if url else text
    best, best_len = None, 0
    for f in sc.get("focus") or []:
        for a in [f.get("target", "")] + list(f.get("aliases") or []):
            if a and len(a) >= 2 and a in body and len(a) > best_len:
                best, best_len = f, len(a)
    cargos: list[str] = []
    for w in FOCUS_CARGO_WORDS:
        if w in body and not any(w in c or c in w for c in cargos):
            cargos.append(w)
    events = [w for w in FOCUS_EVENT_WORDS if w in body]
    target = ""
    core = _strip_focus_cmd(body)
    if best:
        target = best.get("target", "")
    else:
        if "的" in core:
            cand = _strip_focus_cmd(core.split("的", 1)[0]).strip("，,。 ")
            if 2 <= len(cand) <= 20 and cand not in FOCUS_GENERIC:
                target = cand
        if not target:
            first = None
            for w in FOCUS_CARGO_WORDS:
                i = core.find(w)
                if i > 0 and (first is None or i < first[0]):
                    first = (i, w)
            if first:
                cand = _strip_focus_cmd(core[:first[0]]).strip("的，,。 ")
                if len(cand) >= 2 and cand not in FOCUS_GENERIC:
                    target = cand
        if not target:
            m = re.search(r"([\u4e00-\u9fa5A-Za-z0-9]{2,20}(?:公司|集团|糖业|水泥|钢铁|港口|港务|项目部|工程|矿山|电厂|糖厂|水泥厂|钢厂))", core)
            if m and m.group(1) not in FOCUS_GENERIC:
                target = m.group(1)
        if target in FOCUS_GENERIC:
            target = ""
    return {"matched": best, "url": url, "target": target, "cargos": cargos, "events": events}


def _looks_focus(brief: str) -> bool:
    if _extract_url(brief) or "公众号" in brief or "网站" in brief:
        return False
    strong = any(v in brief for v in ("盯着", "盯住", "盯紧", "跟进", "跟踪", "看住"))
    cargo = any(w in brief for w in FOCUS_CARGO_WORDS)
    return strong or (cargo and "关注" in brief)


def _focus_from_values(sc: dict, v: dict, base: Optional[dict]) -> dict:
    b = base or {}
    target = (v.get("target") if isinstance(v.get("target"), str) else b.get("target") or "").strip()
    if not target:
        raise writes.Denied("请填写要聚焦的公司或项目名称")
    ev = v.get("events", b.get("events") or [])
    events = ev if isinstance(ev, list) else [x.strip() for x in re.split(r"[、，,；;]", str(ev or "")) if x.strip()]
    item = dict(b)
    item.update({
        "id": b.get("id") or _next_focus_id(sc),
        "type": (v.get("type") if isinstance(v.get("type"), str) and v.get("type").strip() else b.get("type") or "重点企业"),
        "target": target,
        "aliases": v.get("aliases") if isinstance(v.get("aliases"), list) else (b.get("aliases") or [target]),
        "cargo": (v.get("cargo") if isinstance(v.get("cargo"), str) and v.get("cargo").strip()
                  else b.get("cargo") or "按公告识别"),
        "region": (v.get("region") if isinstance(v.get("region"), str) and v.get("region").strip()
                   else b.get("region") or "华南"),
        "events": events or b.get("events") or ["运输招标", "采购", "中标", "扩产"],
        "verify": (v.get("verify") if isinstance(v.get("verify"), str) and v.get("verify").strip()
                   else b.get("verify") or "须回原始公告 / 官网核实主体与项目；商业平台单源标「单源待核」"),
        "note": (v.get("note") if isinstance(v.get("note"), str) and v.get("note").strip()
                 else b.get("note") or "人工聚焦对象"),
        "status": (v.get("status") if isinstance(v.get("status"), str) and v.get("status").strip()
                   else b.get("status") or "已登记"),
    })
    if isinstance(v.get("channels"), list):
        item["channels"] = v["channels"]
    if isinstance(v.get("channel_ids"), list):
        item["channel_ids"] = v["channel_ids"]
    item.setdefault("channels", [])
    item.setdefault("channel_ids", [])
    return item


def _focus_draft_ask(ctx: dict, sc: dict, item: dict, new_source: Optional[dict] = None) -> dict:
    base = _find_focus(sc, item["id"])
    chs = _focus_channels(sc, item)
    if new_source:
        chs.append({"type": "新增信息源", "name": new_source["name"], "url": new_source["url"], "mode": new_source["mode"]})
    rows = [["操作", ("修改 " if base else "新增 ") + item["target"]],
            ["类型 / 品类", f"{item.get('type')} · {item.get('cargo')}"],
            ["区域", item.get("region", "华南")],
            ["关注事件", "、".join(item.get("events") or [])],
            ["绑定渠道", _focus_channel_summary(chs)],
            ["核实方式", item.get("verify", "")],
            ["状态", item.get("status", "已登记")]]
    if new_source:
        rows += [["同时登记信息源", f"{new_source['name']}（{new_source['url']}）"],
                 ["信息源接入判断", "自动采集" if new_source["mode"] == "auto" else "需授权 / 商业平台只登记，零请求"],
                 ["试抓 / 探测说明", new_source.get("note", "")]]
    a = C.draft_action(ctx, "lead.focus", "本岗确认", {"op": "upsert", "item": item, "new_source": new_source},
                       label="保存聚焦对象", title="AI 聚焦公司 / 项目 · 确认保存",
                       question="确认后写入聚焦清单；带链接时同时登记信息源（只读公开页、robots、同站间隔；商业平台只登记零请求），下次采集起生效。确认前不写入。",
                       rows=rows, ok_label="确认保存")
    return {"ask": C.ask_from_action(a)}


def _focus_form(f: dict, title: str) -> dict:
    return {"type": "form", "title": title, "submit": {"label": "提交修改", "act": "lead.focus_draft"},
            "params": {"id": f.get("id", "")}, "fields": [
                {"key": "target", "label": "公司 / 项目名称", "value": f.get("target", "")},
                {"key": "type", "label": "类型（重点企业 / 重点项目 / 产业关注 / 核实辅助）", "value": f.get("type", "")},
                {"key": "cargo", "label": "关注品类", "value": f.get("cargo", "")},
                {"key": "region", "label": "区域", "value": f.get("region", "")},
                {"key": "events", "label": "关注事件（顿号隔开）", "value": "、".join(f.get("events") or [])},
                {"key": "verify", "label": "核实方式", "value": f.get("verify", "")},
                {"key": "note", "label": "备注", "value": f.get("note", "")},
                {"key": "status", "label": "状态（已登记 / 待核实）", "value": f.get("status", "已登记")}]}


def _source_form(sc: dict, x: Optional[dict], title: str) -> dict:
    x = x or {}
    href = x.get("url") or ""
    val = {"name": x.get("name", ""), "url": href, "column": x.get("column", "招采 / 公共资源"),
           "module": MODULE_CN[_src_module(x)] if x else "货源发现",
           "mode": MODE_CN.get(x.get("mode", "auto"), x.get("mode", "自动采集")) if x else "自动采集",
           "on": "启用" if x.get("on", True) else "停用", "note": x.get("note", "")}
    return {"type": "form", "title": title, "submit": {"label": "提交修改" if x else "新增信息源",
            "act": "lead.source_draft"}, "params": {"id": x.get("id", "")}, "fields": [
        {"key": "name", "label": "名称", "value": val["name"]},
        {"key": "url", "label": "页面链接（含 https://）", "value": val["url"]},
        {"key": "column", "label": "栏目", "value": val["column"]},
        {"key": "module", "label": "归属（货源发现 / 政策监测）", "value": val["module"]},
        {"key": "mode", "label": "接入（自动采集 / 需授权只登记）", "value": val["mode"]},
        {"key": "on", "label": "状态（启用 / 停用）", "value": val["on"]},
        {"key": "note", "label": "备注", "value": val["note"]}]}


def act_scope(ctx: dict, params: dict) -> dict:
    sc = db.kv_get("lead_scope")
    s = sc["scope"]
    s.setdefault("sectors", DEFAULT_SECTORS)
    s.setdefault("business", DEFAULT_BUSINESS)
    rows = []
    for x in sc["sources"]:
        rows.append({"信息源": x["name"], "栏目": x["column"],
                     "归属": MODULE_CN[_src_module(x)],
                     "接入": "自动采集" if x["mode"] == "auto" else "需授权",
                     "状态": "启用" if x["on"] else "停用", "说明": x["note"],
                     "_acts": [{"label": "改", "act": {"name": "lead.source_edit", "params": {"id": x["id"]}}},
                               {"label": "删", "act": {"name": "lead.source_delete", "params": {"id": x["id"]}}}]})
    sc.setdefault("focus", [])
    frows = _focus_rows(sc)
    guide_rows = [dict(x) for x in P.FOCUS_CHANNEL_GUIDE]
    blocks = [
        {"type": "note", "text": "找货源先盯「具体公司 / 项目」，再盯网站：聚焦清单把重点企业、重点项目、产业品类和已登记信息源绑在一起，"
                                 "每条都写清关注品类、关注事件与核实方式；一条线索至少能回到原始公告 / 官网核实。"},
        {"type": "note", "text": "聚焦渠道按货源距离分 6 类（见下表）：企业招采与官网、公众号、公共资源交易中标公示、立项环评、"
                                 "天眼查 / 企查查等商业平台（只登记零请求，优先用官方公告核实）、行业网站与上市公司公告。"},
        {"type": "table", "title": f"聚焦公司 / 项目 · {len(frows)} 个（点右侧按钮可改 / 删）",
         "columns": ["聚焦对象", "类型", "关注品类", "区域", "绑定渠道", "核实方式", "状态"], "rows": frows},
        {"type": "form", "title": "AI 帮我聚焦公司 / 项目（只说一句话即可，先识别再确认；保存须确认）",
         "submit": {"label": "让 AI 识别关注对象与渠道", "act": "lead.focus_auto"}, "params": {}, "fields": [
             {"key": "brief", "label": "你想盯哪家公司 / 项目、哪类货源（例：帮我盯着新宁市糖业的食糖运输招标；关注星海运河项目的砂石货源；盯住北辰投资的路网工程水泥钢材采购）", "value": ""}]},
        {"type": "table", "title": "聚焦渠道口径（6 类 · 能不能自动抓、怎么核实）",
         "columns": ["渠道类型", "怎么接", "怎么核实"], "rows": guide_rows},
        {"type": "note", "text": "每个信息源都能手动新增、改链接 / 改名 / 改归属、停用或删除；"
                                 "保存前都要确认。已标注「需授权」的站点（含微信公众号）只登记、零抓取；"
                                 "新增公开网站将按同一纪律（robots、同站间隔、只读公开栏目）采集。"},
        {"type": "note", "text": "不知道怎么接？在下面「AI 帮我接入」里直接说一句话或贴一个链接（网站 / 栏目 / 公众号文章都行）；"
                                 "我先探测它是 RSS 订阅源、标题列表页、需要登录还是要公众号授权，再给你看测试结果后确认。"
                                 "说不清楚的地方我会反问，不瞎猜。"},
        {"type": "table", "title": f"信息源 · {len(rows)} 个（点右侧按钮可改 / 删）",
         "columns": ["信息源", "栏目", "归属", "接入", "状态", "说明"], "rows": rows},
        {"type": "chips", "items": [
            {"label": "＋ 新增信息源", "act": {"name": "lead.source_new", "params": {}}},
            {"label": "看当前关注板块 / 业务", "act": {"name": "lead.scope", "params": {}}}]},
        {"type": "form", "title": "AI 帮我接入信息源（只说一句话或贴一个链接也行，保存须确认）",
         "submit": {"label": "让 AI 判断接入方式并试抓", "act": "lead.source_auto"}, "params": {}, "fields": [
             {"key": "brief", "label": "你想关注什么 / 链接（例：帮我加华南交通厅的公众号；或直接贴 https://… 栏目链接）", "value": ""},
             {"key": "module", "label": "归属（可不填，AI 按内容判断：货源发现 / 政策监测）", "value": ""}]},
        _source_form(sc, None, "新增公开信息源（保存须确认，次日生效）"),
        {"type": "form", "title": "监测范围与关注板块 / 业务（保存须确认，次日生效）",
         "submit": {"label": "保存", "act": "lead.scope_draft"}, "params": {}, "fields": [
             {"key": "sectors", "label": "关注板块（可多选，顿号隔开：基础设施与工程建设、建材与砂石、钢铁与冶金、煤炭与能源、农林与食品、矿山与矿产、港口与航运、综合物流与制造业）", "value": s["sectors"]},
             {"key": "business", "label": "关注业务（顿号隔开：普通货物公路运输、大宗散货运输、集装箱运输、港口集疏运、工程物资运输、建材运输、煤炭及矿石运输、钢材及工业原料运输、农产品及食糖运输、仓储及装卸、多式联运、物流外包及运输服务采购）", "value": s["business"]},
             {"key": "regions", "label": "区域", "value": s["regions"]}, {"key": "firms", "label": "重点企业", "value": s["firms"]},
             {"key": "cargos", "label": "品类", "value": s["cargos"]}, {"key": "keywords", "label": "关键词", "value": s["keywords"]},
             {"key": "cycle", "label": "监测周期", "value": s["cycle"]}, {"key": "push", "label": "推送", "value": s["push"]}]},
    ]
    return {"expand": blocks}


def act_source_new(ctx: dict, params: dict) -> dict:
    sc = db.kv_get("lead_scope")
    return {"expand": [_source_form(sc, None, "新增公开信息源（保存须确认，次日生效）")]}


def act_source_edit(ctx: dict, params: dict) -> dict:
    sc = db.kv_get("lead_scope")
    x = _find_source(sc, params.get("id", ""))
    if not x:
        raise writes.Denied("找不到这个信息源，可能已被删除")
    return {"expand": [_source_form(sc, x, f"修改信息源：{x['name']}（保存须确认，次日生效）")]}


def _source_from_values(sc: dict, v: dict, base: Optional[dict]) -> dict:
    name = (v.get("name") or "").strip()
    url = _norm_source_url(v.get("url"))
    if not name:
        raise writes.Denied("请填写信息源名称")
    mod_txt = (v.get("module") or "").strip()
    if "政策" in mod_txt or mod_txt == "policy":
        mod = "policy"
    elif "货源" in mod_txt or mod_txt == "lead":
        mod = "lead"
    else:
        raise writes.Denied("归属请写「货源发现」或「政策监测」")
    mode_txt = (v.get("mode") or "").strip()
    host = (urlparse(url).hostname or "").lower()
    auth_domain = any(host == d or host.endswith("." + d) for d in sc.get("authDomains") or [])
    auth = auth_domain or "授权" in mode_txt or mode_txt == "auth"
    on_txt = (v.get("on") or "").strip()
    on = False if auth else ("停用" not in on_txt and on_txt != "off" and on_txt != "0")
    col = (v.get("column") or "").strip() or ("政策 / 通知" if mod == "policy" else "招采 / 公共资源")
    note = (v.get("note") or "").strip() or ("需站方授权 / 站方法律声明禁止自动抓取，只登记不抓取" if auth else "人工维护的公开栏目，只读采集")
    out = {"name": name, "url": url, "column": col, "module": mod, "mode": "auth" if auth else "auto",
           "on": on, "note": note}
    if base:
        out["id"] = base["id"]
        out["kind"] = base.get("kind") or ("需授权" if auth else "标题级")
        if base.get("url") != url or base.get("name") != name or auth != (base.get("mode") == "auth"):
            out["custom"] = True
    else:
        out["id"] = _next_source_id(sc)
        out["kind"] = "需授权" if auth else "人工新增"
        out["custom"] = True
    return out


def act_source_draft(ctx: dict, params: dict) -> dict:
    sc = db.kv_get("lead_scope")
    v = params.get("values") or {}
    sid = (params.get("id") or "").strip()
    base = _find_source(sc, sid) if sid else None
    if sid and not base:
        raise writes.Denied("找不到这个信息源，可能已被删除")
    item = _source_from_values(sc, v, base)
    changed = ["新增信息源"] if not base else []
    if base:
        for k in ("name", "url", "column", "module", "mode", "on", "note"):
            if base.get(k) != item.get(k):
                changed.append(k)
    if not changed:
        raise writes.Denied("没有改动")
    label = {"name": "名称", "url": "链接", "column": "栏目", "module": "归属", "mode": "接入", "on": "状态", "note": "备注"}
    rows = [["操作", f"新增 {item['name']}"] if not base else ["操作", f"修改 {item['name']}"]]
    if base:
        rows += [[f"{label.get(k, k)}：改前 → 改后", f"{base.get(k)} → {item.get(k)}"] for k in changed if k in label]
    else:
        rows += [["名称", item["name"]], ["链接", item["url"]], ["归属", MODULE_CN[item["module"]]],
                 ["接入", MODE_CN[item["mode"]]], ["状态", "启用" if item["on"] else "停用"],
                 ["备注", item["note"]]]
    a = C.draft_action(ctx, "lead.source", "本岗确认", {"op": "upsert", "item": item},
                       label="保存信息源", title="保存信息源", question="确认后次日生效。", rows=rows, ok_label="确认保存")
    return {"ask": C.ask_from_action(a)}


def act_source_delete(ctx: dict, params: dict) -> dict:
    sc = db.kv_get("lead_scope")
    x = _find_source(sc, params.get("id", ""))
    if not x:
        raise writes.Denied("找不到这个信息源，可能已被删除")
    a = C.draft_action(ctx, "lead.source", "本岗确认", {"op": "del", "id": x["id"], "name": x["name"]},
                       label="删除信息源", title="删除信息源",
                       question=f"删除后不再采集「{x['name']}」，历史快照与已采集结果保留。",
                       rows=[["删除信息源", f"{x['name']}（{x['url']}）"]], ok_label="确认删除")
    return {"ask": C.ask_from_action(a)}


@writes.register("lead.source")
def exec_source(snap: dict, uid: str, ctx: dict) -> dict:
    sc = db.kv_get("lead_scope")
    srcs = sc.get("sources") or []
    if snap["op"] == "del":
        before = len(srcs)
        sc["sources"] = [x for x in srcs if x.get("id") != snap["id"]]
        deleted = list(sc.get("deleted") or [])
        if snap["id"] not in deleted:
            deleted.append(snap["id"])
        sc["deleted"] = deleted
        db.kv_set("lead_scope", sc)
        return {"summary": f"已删除信息源「{snap['name']}」（原 {before} 个，现 {len(sc['sources'])} 个），下次采集起不再抓取",
                "module": "lead"}
    item = snap["item"]
    idx = next((i for i, x in enumerate(srcs) if x.get("id") == item["id"]), None)
    if idx is None:
        srcs.append(item)
        verb = "新增"
    else:
        srcs[idx] = dict(srcs[idx], **item)
        verb = "修改"
    sc["sources"] = srcs
    db.kv_set("lead_scope", sc)
    return {"summary": f"已{verb}信息源「{item['name']}」：{item['url']}（{MODULE_CN[item['module']]} · "
                       f"{MODE_CN[item['mode']]} · {'启用' if item['on'] else '停用'}），下次采集起生效",
            "module": "lead"}


# —— v0.35 聚焦公司 / 项目：一句话识别 → 反问缺失 → 试抓 / 合规判断 → 确认卡 → 落库 ——
def act_focus_auto(ctx: dict, params: dict) -> dict:
    sc = db.kv_get("lead_scope")
    v = params.get("values") or {}
    brief = (v.get("brief") or params.get("brief") or "").strip()
    if not brief:
        return {"expand": [
            {"type": "note", "text": "用一句话告诉我要盯哪家公司 / 项目、哪类货源。例：帮我盯着新宁市糖业的食糖运输招标；"
                                     "关注星海运河项目的砂石货源；盯住北辰投资的路网工程水泥钢材采购。也可以直接贴官网 / 招采栏目 / "
                                     "公众号文章 / 天眼查公司页链接。"},
            {"type": "chips", "items": [
                {"label": "看已聚焦清单", "act": {"name": "lead.scope", "params": {}}}]}]}
    p = _parse_focus_brief(sc, brief)
    if p["matched"] and not p["url"]:
        f = p["matched"]
        chs = _focus_channels(sc, f)
        extra = ("你提到的品类是「" + "、".join(p["cargos"]) + "」，可在「改」里补充；") if p["cargos"] else ""
        return {"expand": [
            {"type": "note", "text": f"「{f['target']}」已经在聚焦清单里（{f.get('type')} · 关注 {f.get('cargo')} · {f.get('region')}）。"
                                     f"已绑定渠道：{_focus_channel_summary(chs)}。核实方式：{f.get('verify')}。" + extra +
                                     "若还要补该公司的官网 / 招采栏目 / 公众号文章 / 中标公告链接，直接把链接发我。"},
            {"type": "chips", "items": [
                {"label": f"改：{f['target']}", "act": {"name": "lead.focus_edit", "params": {"id": f["id"]}}},
                {"label": f"删：{f['target']}", "act": {"name": "lead.focus_delete", "params": {"id": f["id"]}}}]}]}
    if not p["target"]:
        return {"expand": [
            {"type": "note", "text": "我还不能确定你要盯哪家公司或项目。请按「帮我盯着【公司 / 项目名】的【货物品类】运输 / 招标 / 中标」"
                                     "再说一次；也可以直接把该公司的官网、招采栏目、公众号文章或天眼查公司页链接贴给我。"},
            {"type": "chips", "items": [
                {"label": "看已聚焦清单", "act": {"name": "lead.scope", "params": {}}}]}]}
    target = p["target"]
    if not p["cargos"] and not p["events"]:
        chips = [{"label": c, "act": {"name": "lead.focus_auto", "params": {"values": {"brief": f"{target}的{c}运输招标"}}}}
                 for c in ("砂石骨料", "水泥", "钢材", "煤炭", "食糖", "集装箱")]
        return {"expand": [
            {"type": "note", "text": f"已识别关注对象「{target}」。你要重点看哪类货源 / 什么事件？比如砂石、水泥、钢材、煤炭、食糖，"
                                     "或运输招标、中标公告。点一个，或把渠道链接贴给我。"},
            {"type": "chips", "items": chips}]}
    typ = "重点项目" if any(w in target for w in ("项目", "工程", "运河")) else "重点企业"
    cargos = "、".join(p["cargos"]) or "按公告识别"
    events = p["events"] or ["运输招标", "采购", "中标", "扩产"]
    item = {"id": _next_focus_id(sc), "type": typ, "target": target, "aliases": [target], "cargo": cargos,
            "region": "华南", "events": events, "channel_ids": [], "channels": [],
            "verify": "须回原始公告 / 官网核实主体与项目；商业平台单源标「单源待核」",
            "note": "业务人员一句话新建；渠道待补", "status": "待核实（渠道待补）"}
    new_source = None
    if p["url"]:
        url = _norm_source_url(p["url"])
        host = (urlparse(url).hostname or "").lower()
        try:
            pr = P.probe_url(url)
        except P.FetchError as e:
            return {"expand": [
                {"type": "note", "text": f"这个链接我没能打开（{e}）。麻烦确认是不是完整的公开栏目页 / 官网 / 公众号文章 / 公司页链接；"
                                         "也可以点下面先登记关注对象（待核实）。"},
                {"type": "chips", "items": [
                    {"label": "先登记关注对象（待核实）", "act": {"name": "lead.focus_draft", "params": {"values": dict(item)}}}]}]}
        mode = "auth" if pr["mode"] == "auth" else "auto"
        on = mode == "auto" and bool(pr.get("ok"))
        is_auth_hint = any(host == k or host.endswith("." + k) for k in P.AUTH_HINT_HOSTS)
        if "weixin" in host:
            ctype = "公众号 / 文章"
        elif is_auth_hint:
            ctype = "商业平台中标公告"
        else:
            ctype = "官网 / 招采栏目"
        ch = {"type": ctype, "name": _brief_name(brief, url, pr), "url": url, "mode": mode,
              "note": (f"AI 探测：{pr['reason']}" + (f"（HTTP {pr.get('status')}，试抓 {pr.get('n', 0)} 条）" if pr.get("status") else ""))[:300]}
        item["status"] = "已登记（渠道接入：" + ("自动采集" if mode == "auto" and on else "需授权只登记") + "）"
        item["note"] = "业务人员一句话 + 链接新建；已做只读接入判断"
        exist = next((s for s in sc.get("sources") or [] if (s.get("url") or "").strip() == url), None)
        if exist:
            item["channel_ids"] = [exist["id"]]
        else:
            item["channels"] = [ch]
            new_source = {"id": _next_source_id(sc), "name": ch["name"], "url": url, "column": "聚焦对象渠道",
                          "module": "lead", "mode": mode, "on": on, "note": ch["note"], "kind": "AI 探测",
                          "custom": True, "focus_id": item["id"]}
        return _focus_draft_ask(ctx, sc, item, new_source=new_source)
    return {"expand": [
        {"type": "note", "text": f"已识别你要关注「{target}」的「{cargos}」（{typ}，区域暂按华南）。要核实到能用的货源线索，还需要渠道。"
                                 "请给我任意一项：① 公司官网 / 招采栏目的链接；② 公司或项目公众号的名称 / 任意一篇文章链接；"
                                 "③ 天眼查公司页或中标公告链接（登录 / 会员内容不抓，只作人工核实入口，并会提示去公共资源交易平台找原始公告）。"
                                 "点下面可先登记关注对象，后续再补渠道。"},
        {"type": "chips", "items": [
            {"label": "先登记关注对象（待核实，渠道后补）", "act": {"name": "lead.focus_draft", "params": {"values": dict(item)}}},
            {"label": "看聚焦渠道口径", "act": {"name": "lead.scope", "params": {}}}]}]}


def act_focus_draft(ctx: dict, params: dict) -> dict:
    sc = db.kv_get("lead_scope")
    v = params.get("values") or {}
    sid = (params.get("id") or "").strip()
    base = _find_focus(sc, sid) if sid else None
    if sid and not base:
        raise writes.Denied("找不到这个聚焦对象，可能已被删除")
    item = _focus_from_values(sc, v, base)
    if base:
        changed = [k for k in ("target", "type", "cargo", "region", "events", "verify", "note", "status")
                   if base.get(k) != item.get(k)]
        if not changed:
            raise writes.Denied("没有改动")
    return _focus_draft_ask(ctx, sc, item, new_source=None)


def act_focus_edit(ctx: dict, params: dict) -> dict:
    sc = db.kv_get("lead_scope")
    f = _find_focus(sc, params.get("id", ""))
    if not f:
        raise writes.Denied("找不到这个聚焦对象，可能已被删除")
    return {"expand": [_focus_form(f, f"修改聚焦对象：{f['target']}（保存须确认）")]}


def act_focus_delete(ctx: dict, params: dict) -> dict:
    sc = db.kv_get("lead_scope")
    f = _find_focus(sc, params.get("id", ""))
    if not f:
        raise writes.Denied("找不到这个聚焦对象，可能已被删除")
    a = C.draft_action(ctx, "lead.focus", "本岗确认", {"op": "del", "id": f["id"], "target": f["target"]},
                       label="删除聚焦对象", title="删除聚焦对象",
                       question=f"删除后不再把「{f['target']}」作为聚焦对象；绑定的信息源、历史采集与快照保留。",
                       rows=[["删除聚焦对象", f"{f['target']}（{f.get('type')} · {f.get('cargo')}）"],
                             ["绑定渠道（保留）", _focus_channel_summary(_focus_channels(sc, f))]],
                       ok_label="确认删除")
    return {"ask": C.ask_from_action(a)}


@writes.register("lead.focus")
def exec_focus(snap: dict, uid: str, ctx: dict) -> dict:
    sc = db.kv_get("lead_scope")
    fl = sc.setdefault("focus", [])
    if snap["op"] == "del":
        before = len(fl)
        sc["focus"] = [x for x in fl if x.get("id") != snap["id"]]
        db.kv_set("lead_scope", sc)
        return {"summary": f"已删除聚焦对象「{snap.get('target')}」（原 {before} 个，现 {len(sc['focus'])} 个），"
                           "绑定信息源与历史采集保留", "module": "lead"}
    item = snap["item"]
    new_source = snap.get("new_source")
    idx = next((i for i, x in enumerate(fl) if x.get("id") == item["id"]), None)
    if idx is None:
        fl.append(item)
        verb = "新增"
    else:
        fl[idx] = dict(fl[idx], **item)
        verb = "修改"
    sc["focus"] = fl
    extra = ""
    if new_source:
        srcs = sc.setdefault("sources", [])
        if not any((x.get("url") or "") == new_source.get("url") for x in srcs):
            srcs.append(new_source)
            extra = f"；同时登记信息源「{new_source['name']}」（{'自动采集' if new_source['mode'] == 'auto' else '需授权只登记，零请求'}）"
        else:
            extra = "；链接已在监测范围，未重复登记"
    db.kv_set("lead_scope", sc)
    return {"summary": f"已{verb}聚焦对象「{item['target']}」（{item.get('type')} · {item.get('cargo')} · "
                       f"{item.get('status')}）{extra}", "module": "lead"}


def act_scope_draft(ctx: dict, params: dict) -> dict:
    sc = db.kv_get("lead_scope")
    cur_scope = dict(sc["scope"])
    cur_scope.setdefault("sectors", DEFAULT_SECTORS)
    cur_scope.setdefault("business", DEFAULT_BUSINESS)
    v = params.get("values") or {}
    new = None
    if (v.get("new_name") or "").strip() and (v.get("new_url") or "").strip():
        url = _norm_source_url(v["new_url"])
        auth = any(d in url for d in sc["authDomains"])
        new = {"id": _next_source_id(sc), "name": v["new_name"].strip(), "column": "—", "kind": "新增",
               "module": "lead", "mode": "auth" if auth else "auto", "on": not auth, "url": url,
               "note": "站方禁止自动抓取或需授权，只登记" if auth else "人工新增", "custom": True}
    scope = {k: ((v.get(k) or "").strip() or cur_scope[k]) for k in cur_scope}
    changed = [k for k in scope if scope[k] != cur_scope[k]]
    if not changed and not new:
        raise writes.Denied("没有改动")
    label = {"regions": "区域", "firms": "重点企业", "cargos": "品类", "keywords": "关键词", "cycle": "监测周期",
             "push": "推送", "sectors": "关注板块", "business": "关注业务"}
    rows = [[label.get(k, k), scope[k]] for k in changed]
    if new:
        rows.append(["新增网站", f"{new['name']}（{'需授权，只登记不抓取' if new['mode'] == 'auth' else '自动采集'}）"])
    a = C.draft_action(ctx, "lead.scope", "本岗确认", {"scope": scope, "new": new}, label="保存监测范围",
                       title="保存监测范围", question="确认后次日生效。", rows=rows, ok_label="确认保存")
    return {"ask": C.ask_from_action(a)}


@writes.register("lead.scope")
def exec_scope(snap: dict, uid: str, ctx: dict) -> dict:
    sc = db.kv_get("lead_scope")
    sc["scope"] = snap["scope"]
    sc["scope"].setdefault("sectors", DEFAULT_SECTORS)
    sc["scope"].setdefault("business", DEFAULT_BUSINESS)
    if snap["new"]:
        sc["sources"].append(snap["new"])
    db.kv_set("lead_scope", sc)
    msg = "监测范围已保存（含关注板块 / 业务），次日生效"
    if snap["new"]:
        msg += f"；{snap['new']['name']} 登记为{'需授权（不自动抓取）' if snap['new']['mode'] == 'auth' else '自动采集'}"
    return {"summary": msg, "module": "lead"}


def policy_overview(ctx: dict, rel: bool = False) -> dict:
    items = policy_items()
    cnt = {k: sum(1 for i in items if i["change"] == k) for k in ("新增", "修订", "补充", "已失效", "无变化")}
    leads = {l["id"]: l for l in lead_items()}
    linked = sorted({lid for i in items for lid in i["leadIds"] if lid in leads})
    calc_n = sum(1 for i in items if i["calc"])
    C.step(ctx, "读采集快照", f"{last_run_text()}；政策快照里 {len(items)} 份")
    C.step(ctx, "与上次比对", "；".join(f"{k} {v}" for k, v in cnt.items()))
    C.step(ctx, "关联货源", f"{len(linked)} 条货源线索与政策关联；{calc_n} 份可能影响测算参数（只提示）")
    concl = (f"{window_text('policy')}政策：新增 {cnt['新增']}、修订 {cnt['修订']}、补充 {cnt['补充']}、已失效 {cnt['已失效']} 份；"
             f"关联到 {len(linked)} 条货源线索；{calc_n} 份可能影响测算参数（只提示，不自动改）")
    blocks = [
        {"type": "kpis", "items": [C.kpi("新增", cnt["新增"], "份", "warn"), C.kpi("修订", cnt["修订"], "份"),
                                   C.kpi("补充", cnt["补充"], "份"), C.kpi("已失效", cnt["已失效"], "份", "bad" if cnt["已失效"] else "")]},
    ]
    if rel:
        rrows = [{"政策": i["title"][:18], "商机": leads[lid]["short"], "关联理由": "；".join(e["text"][:30] for e in i["effects"][:1]),
                  "建议动作": i["action"], "_act": {"name": "lead.card", "params": {"id": lid}}}
                 for i in items for lid in i["leadIds"] if lid in leads]
        blocks.append({"type": "table", "title": "政策 × 货源（点行看商机卡）", "columns": ["政策", "商机", "关联理由", "建议动作"], "rows": rrows})
    rows = [{"文件": i["title"], "机关": i["agency"], "文号与日期": f"{i['docNo']} · {i['date']}", "相对上次": i["change"],
             "领域": i["domain"], "影响": "、".join(i["impact"]), "_act": {"name": "policy.card", "params": {"id": i["id"]}},
             "_tone": "warn" if i["change"] in ("新增", "修订", "补充", "已失效") else ""}
            for i in _shown(items, ("新增", "修订", "补充", "已失效"))]
    blocks.append({"type": "note", "text": last_run_text()})
    blocks.append({"type": "note", "text": "政策监测只做政策变化与影响提示，不改测算参数；政策只给货源发现指引方向，不作为货源存在的证据。"})
    blocks.append({"type": "table", "title": "政策清单（点行看政策卡）" + _hidden_note(items, rows), "columns": ["文件", "机关", "文号与日期", "相对上次", "领域", "影响"], "rows": rows})
    blocks.append({"type": "chips", "items": [{"label": "政策与货源关联", "ask": "政策和货源有什么关联", "intent": "policy.rel"},
                                              {"label": "我的关注词", "act": {"name": "watch.list", "params": {"module": "policy"}}},
                                              {"label": "钉到看板", "pin": True}]})
    return envelope("policy", concl, blocks, data={"table": {"columns": ["文件", "相对上次"], "rows": rows}},
                    basis={"rules": ["PMON-001", "PMON-003"], "source": ["政策原文采集快照（上次 / 本次）"], "read_at": db.now()},
                    status={"changes": cnt})


def act_policy_card(ctx: dict, params: dict) -> dict:
    it = next(i for i in policy_items() if i["id"] == params["id"])
    leads = {l["id"]: l for l in lead_items()}
    blocks = [
        {"type": "kv", "title": it["title"], "items": [
            ["相对上次", f"{it['change']}（{it['changeNote']}）"], ["发文", f"{it['agency']} · {it['docNo']} · {it['date']}"],
            ["原文摘录", it["excerpt"]], ["证据级别", it["level"] + ("（须找回原件）" if "转述" in it["level"] else "")]]
            + [[e["type"], e["text"]] for e in it["effects"]] + [["建议动作", it["action"]]]},
        {"type": "links", "title": "原文", "items": [{"label": "原文链接", "url": it["url"], "note": it["level"]}]},
    ]
    chips = [{"label": f"关联货源：{leads[l]['short']}", "act": {"name": "lead.card", "params": {"id": l}}}
             for l in it["leadIds"] if l in leads]
    chips.append({"label": "去货源发现看相关线索", "act": {"name": "policy.to_lead", "params": {"id": it["id"]}}})
    if it["calc"]:
        chips.append({"label": "去经营测算看参数", "act": {"name": "policy.to_calc", "params": {"id": it["id"]}}})
    chips.append({"label": f"关注「{it['domain']}」", "act": {"name": "watch.add", "params": {"module": "policy", "word": it["domain"]}}})
    blocks.append({"type": "chips", "items": chips})
    return {"expand": blocks}


def act_policy_to_lead(ctx: dict, params: dict) -> dict:
    """政策监测 → 货源发现：政策只作方向引导，不作为货源存在的证据；不改政策计数与货源快照。"""
    it = next(i for i in policy_items() if i["id"] == params["id"])
    leads = {l["id"]: l for l in lead_items()}
    linked = [leads[l] for l in it["leadIds"] if l in leads]
    blocks = [
        {"type": "note", "tone": "warn",
         "text": "政策只给货源发现指引方向，不作为货源存在的证据；起讫、货量、货权人核实前不报价、不派车。"},
        {"type": "kv", "title": "政策指引（去货源发现核对）", "items": [
            ["来源政策", it["title"]], ["领域", it["domain"]], ["业务影响", "、".join(it["impact"])],
            ["建议动作", it["action"]],
            ["怎么用这条指引", "按条款涉及的项目、品类与区域，到货源发现核对招标 / 中标 / 立项线索；核实前不据此报价或派车"]]},
        {"type": "chips", "items": [
            {"label": "打开货源发现", "ask": "近期有什么新货源", "intent": "lead"},
            {"label": "政策与货源关联", "ask": "政策和货源有什么关联", "intent": "policy.rel"},
            {"label": f"关注「{it['domain']}」", "act": {"name": "watch.add", "params": {"module": "lead", "word": it["domain"]}}},
        ]},
    ]
    if linked:
        blocks.insert(1, {
            "type": "table", "title": "按这条政策关联到的货源线索（政策只作指引，点行看商机卡）",
            "columns": ["标题", "品类", "区域", "相对上次", "下一步"],
            "rows": [{"标题": l["short"], "品类": l["cargo"], "区域": l["region"], "相对上次": l["change"],
                      "下一步": l["next"], "_act": {"name": "lead.card", "params": {"id": l["id"]}}} for l in linked],
        })
    else:
        blocks.insert(1, {"type": "note",
                          "text": "当前快照里还没有与这条政策直接关联的货源线索；可先打开货源发现查看全部线索，或按政策涉及的品类 / 区域调整关注范围。"})
    return {"expand": blocks}


def act_to_calc(ctx: dict, params: dict) -> dict:
    return {"expand": [{"type": "note", "tone": "warn",
                        "text": "测算参数没有改。政策原文没给具体额度，要调整电价或通行费，请在经营测算右侧条件栏手动改后重算。"},
                       {"type": "chips", "items": [{"label": "打开经营测算", "ask": "海港市码头到都安，煤炭 32 吨，回程不确定，七成有货", "intent": "calc"}]}]}


# —— 采集入库 · 固定报告 · 关注推送（US-P0-17）——
WINDOW_DAYS = {"lead": 15, "policy": 30}
MOD_NAMES = {"lead": "货源发现", "policy": "政策监测"}
TABLES = {"lead": "lead_snapshots", "policy": "policy_snapshots"}
PERIODS = {"daily": ("日报", 1), "weekly": ("周报", 7), "monthly": ("月报", 30)}
EVENT_CHANGES = {"lead": ("新增", "状态变化", "补充公告", "已截止"), "policy": ("新增", "修订", "补充", "已失效")}
CITIES = ["新宁市", "龙城市", "朗山市", "梧川市", "北湾市", "海港市", "临海市", "临港市", "玉川市", "百山市", "贺川市", "河川市", "来安市", "崇山市",
          "凭祥", "东兴", "浦北", "灵山", "横州", "平南", "平川", "都安", "岑溪"]
CARGO_MAP = [("砂石骨料", ("砂石", "石料", "骨料", "采石", "灰岩")), ("水泥", ("水泥",)), ("钢材", ("钢材", "钢结构", "钢厂")),
             ("道路沥青", ("沥青",)), ("粮食", ("粮",)), ("港口集疏运", ("泊位", "港口", "港区", "港域", "码头", "航道")),
             ("铁路专用线", ("专用线", "铁路")), ("矿产", ("矿",)), ("园区物流", ("物流", "园区"))]
LEAD_EXTRA_WORDS = ("港区", "港口", "港域", "港务", "码头", "物流", "运输", "专用线", "矿", "航道")
STAGES = [("已截止", ("中标结果", "成交结果", "成交公告", "结果公示", "结果公告", "出让结果")), ("候选人公示", ("候选人公示",)),
          ("补充", ("补遗", "答疑", "澄清", "更正", "恢复", "控制价", "最高投标限价", "变更")),
          ("挂牌中", ("拍卖", "挂牌出让", "出让文件", "出让公告")), ("招标中", ("招标", "采购公告", "磋商", "谈判", "询价"))]
LINK_TOKENS = ("星海运河", "临海市", "海港市", "南海湾", "砂石", "港口", "泊位", "专用线", "新能源", "物流园")


def _d(s: str):
    return datetime.strptime(s[:10], "%Y-%m-%d").date()


def asof(module: str) -> str:
    return db.kv_get("market_asof", {}).get(module) or C.today()


def window_text(module: str) -> str:
    n = WINDOW_DAYS[module]
    if module == "lead":
        m = re.search(r"\d+", db.kv_get("lead_scope", {}).get("scope", {}).get("cycle", ""))
        n = int(m.group()) if m else n
    end = _d(asof(module))
    return f"近 {n} 天（{(end - timedelta(days=n - 1)).strftime('%m-%d')} 至 {end.strftime('%m-%d')}）"


def last_run_text() -> str:
    r = db.one("SELECT * FROM collect_runs ORDER BY started_at DESC LIMIT 1")
    if not r:
        return "尚未执行过采集"
    srcs = json.loads(r["sources"] or "[]")
    bad = [s["name"] for s in srcs if not s["ok"]]
    return (f"最近一次采集 {r['started_at'][5:16]}（{r['trigger']}）：{sum(1 for s in srcs if s['ok'])} 个源正常"
            + (f"，{len(bad)} 个源失败（{'、'.join(bad)}）" if bad else ""))


def _shown(items: list, need: tuple, keep: int = 12) -> list:
    return [i for i in items if i["change"] in need] + [i for i in items if i["change"] not in need][:keep]


def _hidden_note(items: list, rows: list) -> str:
    return f"（另有 {len(items) - len(rows)} 条无变化未列出）" if len(items) > len(rows) else ""


def _stage(title: str) -> str:
    for st, words in STAGES:
        if any(w in title for w in words):
            return st
    return "招标中"


def _project(title: str) -> str:
    t = re.sub(r"（[^（）]*）|\([^()]*\)", "", title)
    t = re.sub(r"(施工|监理|设计|勘察|总承包)?(中标|成交|招标|候选人|补遗|补充公告|答疑|澄清|更正|恢复|招标控制价|最高投标限价|控制价|拍卖|挂牌|出让结果|出让文件|结果公示|结果公告).*$", "", t)
    return t.strip(" ，,、") or title


def _signal(url: str) -> str:
    for k, v in (("gcjs", "工程建设"), ("zfcg", "政府采购"), ("tdkq", "资源处置"), ("gycq", "产权交易")):
        if k in url:
            return v
    return "交易公告"


def _lead_words() -> list:
    s = db.kv_get("lead_scope", {}).get("scope", {})
    words = [w.strip() for k in ("cargos", "keywords") for w in re.split(r"[、，,；;]", s.get(k, "")) if w.strip()]
    extra, _ = _scope_extra(s)
    words += extra
    out = []
    for w in words:
        if w in ("其他大宗", "运输服务采购") or w in out:
            continue
        out.append(w)
    return out + list(LEAD_EXTRA_WORDS) + ["运输服务"]


def norm_leads(rows: list) -> list:
    words = _lead_words()
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(_project(r["title"]), []).append(r)
    out = []
    for proj, ns in groups.items():
        if not any(w in proj for w in words):
            continue
        ns.sort(key=lambda r: r["date"])
        main = [n for n in ns if _stage(n["title"]) != "补充"]
        status = _stage(main[-1]["title"]) if main else "招标中"
        last = ns[-1]
        cargo = next((c for c, ws in CARGO_MAP if any(w in proj for w in ws)), "其他大宗")
        region = next((c for c in CITIES if c in proj), "未识别（需开原文核）")
        direct = bool(re.search("运输服务|物流服务|运输采购|物流采购|承运|运输项目", proj))
        addenda = len(ns) - len(main)
        out.append({
            "id": "GX-" + hashlib.sha1(proj.encode()).hexdigest()[:6], "kind": "直接需求" if direct else "间接信号",
            "signal": _signal(last["url"]), "title": proj, "short": proj[:22] + ("…" if len(proj) > 22 else ""),
            "cargo": cargo, "region": region, "date": last["date"][5:], "pub": last["date"],
            "publisher": last["source_name"], "goods": f"{cargo}；量与单位需开原文核",
            "transport": "起讫点需开原文核", "timeInfo": f"{last['date']} {status}" + (f"；另有补遗/答疑 {addenda} 份" if addenda else ""),
            "firms": f"发布：{last['source_name']}（非货主）；招标人与中标方需开原文核",
            "analysis": ("运输服务直接招标，可评估投标。" if direct else
                         f"工程或资源交易会带来{cargo}运输需求；可在中标后接触施工方或买受人，问建材与土石方运输安排。"),
            "known": ["项目名称与发布平台", f"{last['date']} {status}（标题级）"],
            "toVerify": ["招标人与中标方", "运输量与起讫点", "工期"],
            "next": "开原文核投标条件与截止时间" if direct else "核招标人和中标方，问运输安排",
            "basis": [{"label": n["title"][-14:], "url": n["url"], "loc": f"列表标题 · {n['date']}", "level": "标题级"} for n in ns[-4:]],
            "policyIds": [], "changeNote": f"采集到 {len(ns)} 份公告，最新 {last['date']}", "status": status, "addenda": addenda,
        })
    return out


def _impact(biz: list, force: list) -> list:
    imp = []
    if {"大宗运输", "通道与枢纽"} & set(biz):
        imp.append("货源机会")
    if {"新能源车辆", "充电服务"} & set(biz):
        imp.append("车辆与补能")
    if "强制" in force:
        imp.append("合规要求")
    return imp or ["行业导向"]


ACTION_BY_IMPACT = {"货源机会": "核对条款涉及的项目与区域，转货源发现盯招标", "车辆与补能": "评估车队新能源替换与补能布局，转车辆管理",
                    "合规要求": "核对强制条款对运输作业的约束", "行业导向": "人工读原文，判断是否需要跟进"}


def norm_policies(rows: list) -> list:
    out = []
    for r in rows:
        d = r.get("detail")
        title = re.sub(r"（[^（）]*〔\d{4}〕[^（）]*）\s*$", "", r["title"]).strip()
        m = re.match(r"^(.+?)(关于|印发|转发)", title)
        cats, biz, force = (d["cats"], d["biz"], d["force"]) if d else P.classify(r["title"])
        impact = _impact(biz, force)
        clauses = d["clauses"] if d else []
        text = r["title"] + "".join(c["text"] for c in clauses)
        out.append({
            "id": "GP-" + hashlib.sha1(r["url"].encode()).hexdigest()[:8], "title": title,
            "agency": m.group(1) if m else r["source_name"],
            "docNo": (d and d["doc_no"]) or P.find_doc_no(r["title"]) or "正文未取",
            "date": r["date"], "pub": r["date"], "domain": cats[0], "impact": impact,
            "level": r["level"] if d else "标题级（正文未取）",
            "changeNote": "近期新发布；已从正文抽取条款" if d else f"近期新发布；正文本次未取到（{r.get('detail_error') or '超出单次详情上限'}），先给标题级",
            "excerpt": clauses[0]["text"] if clauses else title, "url": r["url"],
            "effects": [{"type": "条款摘录", "text": f"{c['loc']}：{c['text']}"} for c in clauses]
            or [{"type": "提示", "text": "正文未取，先看原文"}],
            "leadIds": [], "calc": any(w in text for w in ("电价", "通行费", "油价", "运价", "补贴")),
            "action": ACTION_BY_IMPACT[impact[0]], "valid_to": None, "attachments": 0, "_text": text,
        })
    return out


def _link(policies: list, leads: dict) -> None:
    for p in policies:
        toks = [t for t in LINK_TOKENS if t in p.pop("_text", "")]
        p["leadIds"] = [lid for lid, l in leads.items() if any(t in l["title"] for t in toks)][:5]


def _events_for(module: str, prev: dict, items: list) -> list:
    out = []
    for it in items:
        ch = it["change"]
        if ch not in EVENT_CHANGES[module]:
            continue
        if module == "lead" and ch == "已截止" and prev.get(it["id"], {}).get("status") == "已截止":
            continue
        if module == "policy" and ch == "已失效" and it["id"] in prev:
            continue
        out.append(it)
    return out


def ingest(res: dict, run_id: str, at: str) -> dict:
    """本次采集 → 快照滚动（本次变上次）→ 现算变化 → 追加事件。某模块所有源都失败时不滚动，避免误判「消失」。"""
    counts = {}
    today = _d(at)
    leads_new = norm_leads(res["lead"])
    pols_new = norm_policies(res["policy"])
    for module, new in (("lead", leads_new), ("policy", pols_new)):
        if not any(s["ok"] and not s.get("skipped") for s in res["sources"] if s["module"] == module):
            counts[module] = {"skipped": "全部源失败，快照不滚动"}
            continue
        table = TABLES[module]
        _, curr = _snaps(table)
        if module == "policy":
            cur_leads = {i["id"]: i for i in lead_items()}
            _link(new, cur_leads)
        since = (today - timedelta(days=WINDOW_DAYS[module] - 1)).isoformat()
        nxt = dict(curr)
        base = {}
        for it in new:
            if it["id"] not in curr and it["pub"] < since:
                base[it["id"]] = it
            old = curr.get(it["id"])
            if module == "policy" and old and old.get("leadIds"):
                it["leadIds"] = sorted(set(it["leadIds"]) | set(old["leadIds"]))
            nxt[it["id"]] = it
        prev_rows = dict(curr, **base)
        db.x(f"DELETE FROM {table}")
        db.many(f"INSERT INTO {table} VALUES(?,?,?)",
                [("prev", k, json.dumps(v, ensure_ascii=False)) for k, v in prev_rows.items()]
                + [("curr", k, json.dumps(v, ensure_ascii=False)) for k, v in nxt.items()])
        items = lead_items() if module == "lead" else policy_items()
        evs = _events_for(module, prev_rows, items)
        db.many("INSERT INTO market_events(run_id, module, item_id, change, title, sector, region, url, at) VALUES(?,?,?,?,?,?,?,?,?)",
                [(run_id, module, i["id"], i["change"], i["title"], i.get("cargo") or i.get("domain"),
                  i.get("region") or i.get("agency"), (i.get("basis") or [{}])[-1].get("url") if module == "lead" else i["url"], at)
                 for i in evs])
        asofs = db.kv_get("market_asof", {})
        asofs[module] = at[:10]
        db.kv_set("market_asof", asofs)
        counts[module] = {"collected": len(new), "baseline": len(base), "events": len(evs), "total": len(nxt)}
    return counts


def run_collect(trigger: str, collector=None, at: Optional[str] = None) -> dict:
    run_id = db.next_id("CR")
    started = at or db.now()
    known = set()
    for r in db.q("SELECT data FROM policy_snapshots WHERE run='curr'"):
        known.add(json.loads(r["data"]).get("url"))
    since = {m: (_d(started) - timedelta(days=WINDOW_DAYS[m] - 1)).isoformat() for m in WINDOW_DAYS}
    res = P.collect(since, known, collector, sources=active_sources(), policy_extra=_policy_extra())
    counts = ingest(res, run_id, started)
    attempted = [s for s in res["sources"] if not s.get("skipped")]
    ok = sum(1 for s in attempted if s["ok"])
    status = "成功" if ok == len(attempted) else ("部分失败" if ok else "失败")
    db.x("INSERT INTO collect_runs VALUES(?,?,?,?,?,?,?)",
         (run_id, trigger, started, db.now(), status, json.dumps(res["sources"], ensure_ascii=False),
          json.dumps(counts, ensure_ascii=False)))
    db.audit("system", "collect.run", run_id, "", {"trigger": trigger, "status": status, "counts": counts})
    return {"run_id": run_id, "status": status, "sources": res["sources"], "counts": counts}


def seed_events(at: str) -> None:
    """初始快照（上次 / 本次）里已有的变化记为一次事件，作为报告与推送的起点。"""
    run_id = "CR-初始快照"
    db.x("INSERT OR IGNORE INTO collect_runs VALUES(?,?,?,?,?,?,?)",
         (run_id, "初始快照", at, at, "成功", "[]", "{}"))
    for module in ("lead", "policy"):
        prev, _ = _snaps(TABLES[module])
        items = lead_items() if module == "lead" else policy_items()
        db.many("INSERT INTO market_events(run_id, module, item_id, change, title, sector, region, url, at) VALUES(?,?,?,?,?,?,?,?,?)",
                [(run_id, module, i["id"], i["change"], i["title"], i.get("cargo") or i.get("domain"),
                  i.get("region") or i.get("agency"), (i.get("basis") or [{}])[-1].get("url") if module == "lead" else i["url"], at)
                 for i in _events_for(module, prev if module == "lead" else {}, items)])


def _report_env(module: str, title: str, concl: str, evs: list, cnt: dict, runs: list) -> dict:
    items = {i["id"] for i in (lead_items() if module == "lead" else policy_items())}
    card = "lead.card" if module == "lead" else "policy.card"
    rows = [{"变化": e["change"], "标题": e["title"][:40], "品类或领域": e["sector"] or "—", "区域或机关": (e["region"] or "—")[:16],
             "时间": e["at"][5:16], "_act": {"name": card, "params": {"id": e["item_id"]}} if e["item_id"] in items else None,
             "_tone": "warn" if e["change"] in ("新增", "状态变化", "修订") else ""} for e in evs]
    for r in rows:
        if r["_act"] is None:
            r.pop("_act")
    bad = sorted({s["name"] for r in runs for s in json.loads(r["sources"] or "[]") if not s["ok"]})
    run_note = (f"窗口内采集 {len(runs)} 次" + (f"；失败源：{'、'.join(bad)}（单源失败不影响其他源）" if bad else "；各源正常")) if runs else "窗口内没有采集记录"
    kp = [C.kpi(k, v, "条" if module == "lead" else "份", "warn" if k == "新增" and v else "") for k, v in cnt.items()]
    blocks = [{"type": "kpis", "items": kp}, {"type": "note", "text": run_note}]
    if module == "lead" and "月报" in title:
        rej = db.q("SELECT reason, COUNT(*) AS n FROM lead_marks WHERE mark='退回' GROUP BY reason ORDER BY n DESC")
        blocks.append({"type": "note", "text": ("误报退回理由：" + "；".join(f"{r['reason']} {r['n']} 条" for r in rej)
                                                + "。按理由调整监测范围的关键词与区域（人工确认后次日生效）") if rej
                       else "本期没有退回误报；市场部在商机卡上点「退回误报」并选理由后，月报会汇总理由，用来调整筛选关键词"})
    if rows:
        blocks.append({"type": "table", "title": "本期变化（点行看卡片）", "columns": ["变化", "标题", "品类或领域", "区域或机关", "时间"], "rows": rows})
    blocks.append({"type": "chips", "items": [{"label": f"打开{MOD_NAMES[module]}全量", "ask": "近期有什么新货源" if module == "lead" else "最近政策有什么变化", "intent": module},
                                              {"label": "钉到看板", "pin": True}]})
    return envelope(module, concl, blocks, data={"table": {"columns": ["变化", "标题"], "rows": rows}},
                    basis={"source": ["公开原文采集快照", "采集运行记录"], "read_at": db.now()}, status={"changes": cnt, "report": title})


def make_report(module: str, period: str, at: Optional[str] = None) -> dict:
    at = at or db.now()
    name, days = PERIODS[period]
    end = _d(at)
    start = end - timedelta(days=days - 1)
    raw = db.q("SELECT * FROM market_events WHERE module=? AND substr(at,1,10) BETWEEN ? AND ? ORDER BY at DESC, id DESC",
               (module, start.isoformat(), end.isoformat()))
    seen, evs = set(), []
    for e in raw:
        if (e["item_id"], e["change"]) not in seen:
            seen.add((e["item_id"], e["change"]))
            evs.append(e)
    cnt = {k: sum(1 for e in evs if e["change"] == k) for k in EVENT_CHANGES[module]}
    fp = hashlib.sha256(json.dumps(sorted(seen), ensure_ascii=False).encode()).hexdigest()[:16]
    last = db.one("SELECT fingerprint FROM reports WHERE module=? AND period=? ORDER BY created_at DESC, rowid DESC LIMIT 1", (module, period))
    skipped = bool(last and last["fingerprint"] == fp)
    runs = db.q("SELECT * FROM collect_runs WHERE substr(started_at,1,10) BETWEEN ? AND ?", (start.isoformat(), end.isoformat()))
    title = f"{MOD_NAMES[module]}{name} · {start.strftime('%m-%d')}" + ("" if days == 1 else f" 至 {end.strftime('%m-%d')}")
    unit = "条" if module == "lead" else "份"
    if evs:
        concl = f"{title}：" + "、".join(f"{k} {v} {unit}" for k, v in cnt.items() if v)
    else:
        concl = f"{title}：本期没有新增或变化"
    if skipped:
        concl += "（与上一期相同，不重复推送）"
    env = _report_env(module, title, concl, evs, cnt, runs)
    rid = db.next_id("RP", end.strftime("%Y%m%d"))
    db.x("INSERT INTO reports VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
         (rid, module, period, start.isoformat(), end.isoformat(), title, concl, json.dumps(env, ensure_ascii=False),
          fp, int(skipped), json.dumps(cnt, ensure_ascii=False), at))
    sent = 0 if skipped else notify(rid, module, title, evs)
    db.audit("system", "report.create", rid, "", {"period": period, "skipped": skipped, "notices": sent})
    return {"report_id": rid, "title": title, "summary": concl, "skipped": skipped, "notices": sent}


def notify(rid: str, module: str, title: str, evs: list) -> int:
    """按关注词命中推送；同一人同一条同一种变化只推一次。"""
    by_user: dict[str, list] = {}
    for w in db.q("SELECT * FROM watches WHERE module=?", (module,)):
        by_user.setdefault(w["user_id"], []).append(w["word"])
    n = 0
    for uid, words in by_user.items():
        if not C.has_perm(uid, f"{module}.view"):
            continue
        done = set()
        for r in db.q("SELECT body FROM notices WHERE user_id=? AND module=?", (uid, module)):
            done |= {(i["item_id"], i["change"]) for i in json.loads(r["body"])["items"]}
        hits, hit_words = [], set()
        for e in evs:
            text = f"{e['title']} {e['sector'] or ''} {e['region'] or ''}"
            ws = [w for w in words if w in text]
            if ws and (e["item_id"], e["change"]) not in done:
                hits.append({"item_id": e["item_id"], "change": e["change"], "title": e["title"], "words": ws})
                hit_words |= set(ws)
        if hits:
            db.x("INSERT INTO notices(user_id, report_id, module, title, body, words, created_at) VALUES(?,?,?,?,?,?,?)",
                 (uid, rid, module, f"{title} · 命中关注词「{'、'.join(sorted(hit_words))}」{len(hits)} 条",
                  json.dumps({"items": hits}, ensure_ascii=False), "、".join(sorted(hit_words)), db.now()))
            n += 1
    return n


def _watch_module(params: dict) -> str:
    module = params.get("module") or "policy"
    if module not in ("policy", "lead"):
        raise writes.Denied("关注词只用于政策监测、货源发现")
    return module


def act_watch_list(ctx: dict, params: dict) -> dict:
    module = _watch_module(params)
    ws = db.q("SELECT * FROM watches WHERE user_id=? AND module=? ORDER BY id", (ctx["user"], module))
    chips = [{"label": f"取消「{w['word']}」", "act": {"name": "watch.remove", "params": {"id": w["id"], "module": module}}} for w in ws]
    return {"expand": [
        {"type": "note", "text": (f"你在{MOD_NAMES[module]}关注：{'、'.join(w['word'] for w in ws)}。" if ws else "还没有关注词。")
                                 + "每期固定报告生成后，标题或领域命中关注词的变化会推到看板「推送给我的」。"},
        {"type": "form", "title": "添加关注词", "submit": {"label": "添加", "act": "watch.add"}, "params": {"module": module},
         "fields": [{"key": "word", "label": "关注词（如 港口、砂石、新能源）", "value": ""}]},
        {"type": "chips", "items": chips}]}


def act_watch_add(ctx: dict, params: dict) -> dict:
    module = _watch_module(params)
    word = ((params.get("values") or {}).get("word") or params.get("word") or "").strip()
    if not word or len(word) > 12:
        raise writes.Denied("关注词要 1–12 个字")
    if not C.has_perm(ctx["user"], f"{module}.view"):
        raise writes.Denied("你没有这个模块的查看权限")
    if not db.one("SELECT 1 AS ok FROM watches WHERE user_id=? AND module=? AND word=?", (ctx["user"], module, word)):
        db.x("INSERT INTO watches(user_id, module, word, created_at) VALUES(?,?,?,?)", (ctx["user"], module, word, db.now()))
        db.audit(ctx["user"], "watch.add", word, ctx.get("task_id") or "", {"module": module})
    return act_watch_list(ctx, {"module": module})


def act_watch_remove(ctx: dict, params: dict) -> dict:
    w = db.one("SELECT * FROM watches WHERE id=? AND user_id=?", (params.get("id"), ctx["user"]))
    if not w:
        raise writes.Denied("只能取消自己的关注词")
    db.x("DELETE FROM watches WHERE id=?", (w["id"],))
    db.audit(ctx["user"], "watch.remove", w["word"], ctx.get("task_id") or "", {"module": w["module"]})
    return act_watch_list(ctx, {"module": w["module"]})



# —— v0.34 AI 接入助手：一句话 / 一个链接 → 自判接入方式 → 试抓 → 确认保存 ——
_CATALOG_ALIASES = {
    "交通厅": ["华南交通运输厅"], "星联交通": ["华南交通投资集团"], "北辰投资": ["华南南海湾投资集团"],
    "星投集团": ["华南投资集团"], "北湾港务": ["南海湾港集团"], "物流与采购": ["中国物流与采购"],
    "采购与招标": ["中国采购与招标"], "招标": ["采购与招标", "招采公告"], "公共资源": ["公共资源交易"],
    "水泥": ["中国水泥网"], "煤炭": ["中国煤炭市场网"], "钢材": ["我的钢铁网"], "砂石": ["中国砂石协会"],
    "航运": ["上海航运交易所"], "运价": ["上海航运交易所"], "交通运输协会": ["中国交通运输协会"],
    "政府网": ["中国政府网"], "政府采购": ["政府采购网"], "巨潮": ["巨潮资讯网"], "物流信息": ["中国物流信息中心"],
}
_BRIEF_STOP = ("帮我", "请", "新增", "添加", "加一个", "加个", "加", "关注", "监测", "我要", "这个", "一下",
               "链接", "网址", "网站", "页面", "栏目", "首页", "的", "吧", "吗", "呢", "公众号", "微信", "盯着", "盯一下")


def _extract_url(text: str) -> str:
    m = re.search(r"https?://[^\s，。；、）)\]】\"']+", text or "")
    return m.group(0).rstrip(".,;)。") if m else ""


def _brief_name(brief: str, url: str, probe: Optional[dict] = None) -> str:
    t = (brief or "").replace(url, " ")
    for w in _BRIEF_STOP:
        t = t.replace(w, " ")
    t = re.sub(r"[\s,，。；;、:：/\\()（）]+", " ", t).strip()
    if 2 <= len(t) <= 30:
        return t[:30]
    if probe and probe.get("title"):
        return probe["title"][:30]
    host = (urlparse(url).hostname or "").replace("www.", "")
    return host[:30] if host else "未命名信息源"


def _catalog_candidates(sc: dict, brief: str) -> list[dict]:
    want_wx = ("公众号" in brief) or ("微信" in brief)
    q = brief
    for w in _BRIEF_STOP + ("和", "及", "与"):
        q = q.replace(w, " ")
    tokens = [x for x in re.split(r"[\s,，。;；、]+", q) if len(x.strip()) >= 2]
    hit_alias = []
    for k, vals in _CATALOG_ALIASES.items():
        if k in brief:
            hit_alias += vals
    out = []
    for x in sc.get("sources") or []:
        name = x.get("name", "")
        if want_wx and "公众号" not in name:
            continue
        if any(t in name for t in tokens) or any(v in name for v in hit_alias):
            out.append(x)
    return out


def act_source_auto(ctx: dict, params: dict) -> dict:
    sc = db.kv_get("lead_scope")
    v = params.get("values") or {}
    brief = (v.get("brief") or params.get("brief") or "").strip()
    pick = (params.get("pick") or "").strip()
    if pick:
        x = _find_source(sc, pick)
        if not x:
            raise writes.Denied("找不到这个候选信息源，可能已被删除")
        return {"expand": [
            {"type": "note", "text": f"「{x['name']}」已经登记在监测范围里（{'启用' if x.get('on', True) else '停用'} · "
                                     f"{MODE_CN.get(x.get('mode', 'auto'), x.get('mode'))} · 归属 {MODULE_CN[_src_module(x)]}）。"
                                     "要改链接 / 名称 / 停用，点下面「改」；要新增另一个网站或公众号，直接把链接发我。"},
            {"type": "chips", "items": [{"label": f"改：{x['name']}",
                                         "act": {"name": "lead.source_edit", "params": {"id": x["id"]}}}]}]}
    if not brief:
        raise writes.Denied("请用一句话告诉我你想关注什么（例如「帮我加华南交通厅的公众号」），或直接贴一个网址")
    url = _extract_url(brief)
    if not url and _looks_focus(brief):
        return act_focus_auto(ctx, {"values": {"brief": brief}})
    if url:
        url = _norm_source_url(url)
        host = (urlparse(url).hostname or "").lower()
        if "mp.weixin.qq.com" in host or "weixin" in host:
            pr = P.probe_url(url)
        else:
            auth_domain = any(host == d or host.endswith("." + d) for d in sc.get("authDomains") or [])
            if auth_domain:
                pr = {"ok": True, "status": 0, "kind": "blocked", "mode": "auth", "auto": False,
                      "reason": "该域名在授权 / 禁抓名单里：按需授权只登记处理，零请求", "n": 0, "samples": [], "title": ""}
            else:
                try:
                    pr = P.probe_url(url)
                except P.FetchError as e:
                    raise writes.Denied(str(e))
        if pr["kind"] == "unreachable":
            return {"expand": [
                {"type": "note", "text": f"这个链接我没能打开（{pr['reason']}）。麻烦确认三件事中的任意一件再发我："
                                         "① 是不是完整的公开栏目 / 列表页链接（不是搜索结果页或需要登录的页面）；"
                                         "② 如果站方要登录 / 验证码，我可以先登记为「待核，不抓取」，回复「先登记待核」即可；"
                                         "③ 如果是微信公众号，给我公众号名称或任意一篇文章链接。"},
                {"type": "chips", "items": [
                    {"label": "先登记待核（不抓取）", "act": {"name": "lead.source_draft", "params": {"id": "", "values": {
                        "name": _brief_name(brief, url, pr), "url": url, "column": "待核",
                        "module": "政策监测" if "政策" in brief else "货源发现",
                        "mode": "需授权只登记", "on": "停用", "note": "链接探测未通过，人工要求先登记待核"}}}}]}]}
        name = _brief_name(brief, url, pr)
        module = "policy" if ("政策" in brief or "政策" in (v.get("module") or "")) else "lead"
        mode = "auth" if pr["mode"] == "auth" else "auto"
        on = mode == "auto" and bool(pr.get("ok"))
        note = f"AI 探测接入：{pr['reason']}"
        if pr.get("status"):
            note += f"（HTTP {pr['status']}，试抓样本 {pr.get('n', 0)} 条）"
        item = {"id": _next_source_id(sc), "name": name, "url": url, "column": "AI 识别接入" if mode == "auto" else "待核 / 需授权",
                "module": module, "mode": mode, "on": on, "note": note[:300], "kind": "AI 探测", "custom": True}
        rows = [["操作", f"新增 {item['name']}（AI 探测）"], ["链接", item["url"]],
                ["接入判断", "自动采集（RSS / 标题列表）" if mode == "auto" else "需授权 / 待核，只登记不抓取"],
                ["试抓测试", f"通过，HTTP {pr.get('status') or '—'}，解析 {pr.get('n', 0)} 条" if pr.get("ok") and mode == "auto"
                 else ("站点受限，按合规只登记" if pr.get("ok") else "未通过")],
                ["探测说明", pr["reason"]],
                ["样本标题", " / ".join(pr.get("samples") or [])[:120] or "—"],
                ["归属", MODULE_CN[module]], ["状态", "启用" if on else "停用"]]
        a = C.draft_action(ctx, "lead.source", "本岗确认", {"op": "upsert", "item": item},
                           label="保存信息源", title="AI 接入探测结果 · 确认保存",
                           question="确认后按上面判断的接入方式写入，下次采集起生效。",
                           rows=rows, ok_label="确认保存")
        return {"ask": C.ask_from_action(a)}
    # 没有链接：商业平台（天眼查 / 企查查）只作人工核实入口，提示回到官方原公告
    if any(w in brief for w in ("天眼查", "企查查", "爱企查")):
        return {"expand": [
            {"type": "note", "text": "天眼查 / 企查查是商业企业信息平台：登录 / 会员内容不抓取，只登记为人工核实入口（零请求）。"
                                     "你真正要的是盯住某家公司的中标 / 采购 / 扩产信号；请把公司名 + 货物品类告诉我"
                                     "（例：帮我盯着新宁市糖业的食糖运输招标），或贴天眼查公司页 / 中标页链接；"
                                     "我会同时建议到全国 / 华南公共资源交易平台找原始中标公告核实。"},
            {"type": "chips", "items": [
                {"label": "登记：天眼查入口（只登记零请求）", "act": {"name": "lead.source_draft", "params": {"id": "", "values": {
                    "name": "天眼查（人工核实入口）", "url": "https://www.tianyancha.com/", "column": "中标公告（商业平台）",
                    "module": "货源发现", "mode": "需授权只登记", "on": "停用",
                    "note": "商业平台登录 / 会员内容不抓取；须回公共资源交易平台 / 企业官网核实原始公告"}}}}]}]}
    # 没有链接：先从已登记 / 已知渠道里按名称匹配（含公众号）
    cands = _catalog_candidates(sc, brief)
    if len(cands) == 1:
        x = cands[0]
        return {"expand": [
            {"type": "note", "text": f"我理解你要关注的是「{x['name']}」（{MODE_CN.get(x.get('mode', 'auto'), x.get('mode'))}），"
                                     "它已经登记在监测范围里；要改链接 / 名称 / 停用点「改」。若不是这个，请把链接或完整名称发我。"},
            {"type": "chips", "items": [{"label": f"改：{x['name']}",
                                         "act": {"name": "lead.source_edit", "params": {"id": x["id"]}}}]}]}
    if len(cands) > 1:
        return {"expand": [
            {"type": "note", "text": f"「{brief}」能对上 {len(cands)} 个已登记渠道，请点选具体是哪一个（或直接贴链接给我）："},
            {"type": "chips", "items": [{"label": x["name"], "act": {"name": "lead.source_pick", "params": {"pick": x["id"]}}}
                                        for x in cands[:8]]}]}
    wx_hint = "公众号" if ("公众号" in brief or "微信" in brief) else "网站"
    return {"expand": [
        {"type": "note", "text": f"我需要你再补充一点才能接：我还没找到「{brief}」对应的{wx_hint}。请给我其中任意一项："
                                 "① 该网站 / 栏目的链接（在浏览器打开后复制地址栏）；"
                                 "② 如果是公众号，给我公众号的完整名称，或任意一篇文章链接（微信里点右上角「…」→ 复制链接）；"
                                 "③ 如果只知道大概名字，告诉我大概是哪类（政府厅局 / 国企 / 行业网站 / 协会），我再帮你缩小范围。"},
        {"type": "chips", "items": [
            {"label": "重新说一句 / 贴链接", "act": {"name": "lead.source_auto", "params": {}}}]}]}


def act_source_pick(ctx: dict, params: dict) -> dict:
    return act_source_auto(ctx, params)

ACTS = {"lead.card": act_lead_card, "lead.follow_draft": act_follow_draft, "lead.reject_draft": act_reject_draft,
        "lead.scope": act_scope, "lead.scope_draft": act_scope_draft,
        "lead.source_new": act_source_new, "lead.source_edit": act_source_edit,
        "lead.source_draft": act_source_draft, "lead.source_delete": act_source_delete,
        "lead.source_auto": act_source_auto, "lead.source_pick": act_source_pick,
        "lead.focus_auto": act_focus_auto, "lead.focus_draft": act_focus_draft,
        "lead.focus_edit": act_focus_edit, "lead.focus_delete": act_focus_delete,
        "policy.card": act_policy_card, "policy.to_lead": act_policy_to_lead,
        "policy.to_calc": act_to_calc, "watch.list": act_watch_list, "watch.add": act_watch_add,
        "watch.remove": act_watch_remove}
