"""定时任务（DD-POC-12 / DD-POC-61，v0.34 按白皮书定时观测加密度）：每日 06:30 采集 + 日报；周一 07:00 周报；
每月 1 日 07:30 月报；每日 07:10 与 19:10 两次自动回归评测（观测平台），启动时若今天还没跑过就补跑一次。
同一时刻只跑一个任务（锁）。"""
from __future__ import annotations

import threading
import time
import traceback
from datetime import datetime

from . import db
from .modules import market

JOBS = {
    "collect": ("采集 + 日报", "每日 06:30"),
    "weekly": ("周报", "每周一 07:00"),
    "monthly": ("月报", "每月 1 日 07:30"),
    "eval": ("回归评测", "每日 07:10 / 19:10"),
}
_lock = threading.Lock()
_state: dict = {"running": None, "last": {}, "started": False}


def run_job(job: str, trigger: str = "手动") -> dict:
    if job not in JOBS and job != "daily":
        raise ValueError("未知任务")
    if not _lock.acquire(blocking=False):
        return {"ok": False, "msg": f"「{_state['running']}」正在运行，稍后再试"}
    _state["running"] = JOBS.get(job, ("日报",))[0]
    t0 = time.time()
    try:
        out: dict = {}
        if job == "eval":
            from . import obs
            out["eval"] = obs.run_regress("system", trigger)
        elif job == "collect":
            out["collect"] = market.run_collect(trigger)
            out["reports"] = [market.make_report(m, "daily") for m in ("policy", "lead")]
        elif job == "daily":
            out["reports"] = [market.make_report(m, "daily") for m in ("policy", "lead")]
        else:
            out["reports"] = [market.make_report(m, job) for m in ("policy", "lead")]
        res = {"ok": True, "job": job, "trigger": trigger, "at": db.now(), "seconds": round(time.time() - t0, 1), **out}
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        res = {"ok": False, "job": job, "trigger": trigger, "at": db.now(), "msg": f"{type(e).__name__}: {e}"}
        db.audit("system", "job.fail", job, "", {"msg": res["msg"]})
    finally:
        _state["running"] = None
        _lock.release()
    _state["last"][job] = {k: res.get(k) for k in ("ok", "at", "seconds", "msg", "trigger")}
    return res


def status() -> dict:
    last_run = db.one("SELECT * FROM collect_runs ORDER BY started_at DESC LIMIT 1")
    reps = {f"{r['module']}.{r['period']}": r for r in db.q(
        "SELECT module, period, MAX(created_at) AS at FROM reports GROUP BY module, period")}
    period = {"collect": "daily", "weekly": "weekly", "monthly": "monthly"}

    def last(job: str):
        if job in _state["last"]:
            return _state["last"][job]
        if job == "eval":
            r = db.one("SELECT started_at, status, trigger FROM obs_runs WHERE kind='regress' ORDER BY started_at DESC, rowid DESC LIMIT 1")
            return {"ok": r["status"] == "完成", "at": r["started_at"], "trigger": r["trigger"]} if r else None
        r = db.one("SELECT MAX(created_at) AS at FROM reports WHERE period=?", (period[job],))
        return {"ok": True, "at": r["at"]} if r and r["at"] else None

    return {"running": _state["running"], "scheduler_on": _state["started"],
            "jobs": [{"job": k, "name": v[0], "when": v[1], "last": last(k)} for k, v in JOBS.items()],
            "last_collect": last_run, "last_reports": reps}


def _due(now: datetime, fired: set) -> list:
    day = now.strftime("%Y-%m-%d")
    out = []
    for job, hh, mm, cond in (("collect", 6, 30, True), ("weekly", 7, 0, now.weekday() == 0),
                              ("eval", 7, 10, True), ("eval", 19, 10, True),
                              ("monthly", 7, 30, now.day == 1)):
        slot = "am" if hh < 12 else "pm"
        key = f"{job}@{day}.{slot}" if job == "eval" else f"{job}@{day}"
        if cond and (now.hour, now.minute) >= (hh, mm) and key not in fired:
            out.append((job, key))
    return out


def _loop(catch_up: bool) -> None:
    fired: set = set()
    today = datetime.now().strftime("%Y-%m-%d")
    have_daily = db.one("SELECT 1 AS ok FROM collect_runs WHERE substr(started_at,1,10)=? AND trigger!='初始快照'", (today,))
    if catch_up and not have_daily:
        run_job("collect", "启动补跑")
    have_eval = db.one("SELECT 1 AS ok FROM obs_runs WHERE kind='regress' AND substr(started_at,1,10)=?", (today,))
    if catch_up and not have_eval:
        run_job("eval", "启动补跑")
    # 启动时已补跑过当天的评测，只把已经过去的时段标为已触发，不重复跑
    fired |= {key for _, key in _due(datetime.now(), set())}
    while True:
        time.sleep(30)
        for job, key in _due(datetime.now(), fired):
            fired.add(key)
            run_job(job, "定时")


def start(catch_up: bool = True) -> None:
    if _state["started"]:
        return
    _state["started"] = True
    threading.Thread(target=_loop, args=(catch_up,), daemon=True, name="scheduler").start()
