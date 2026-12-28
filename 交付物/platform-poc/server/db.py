"""数据层：SQLite 连接、建表、审计追加、编号生成。

工作台与管理中心读写同一个库（PLAT-005）。审计表由触发器禁止改删（PERM-004）。
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "xinggang_poc.db"

_lock = threading.RLock()
_conn: Optional[sqlite3.Connection] = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, name TEXT, role TEXT, org TEXT, perms TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
  task_id TEXT PRIMARY KEY, user_id TEXT, title TEXT, module TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS turns (
  turn_id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, seq INTEGER, user_id TEXT,
  question TEXT, quote TEXT, envelope TEXT, trace TEXT, ask TEXT, expansions TEXT,
  elapsed_ms INTEGER, usage_tok INTEGER, created_at TEXT
);
CREATE TABLE IF NOT EXISTS pins (
  pin_id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, turn_id INTEGER, module TEXT,
  title TEXT, conclusion TEXT, version INTEGER, rule_version TEXT, user_id TEXT, created_at TEXT, tag TEXT
);
CREATE TABLE IF NOT EXISTS drafts (
  draft_id TEXT PRIMARY KEY, task_id TEXT, turn_id INTEGER, kind TEXT, level TEXT,
  snapshot TEXT, fingerprint TEXT, status TEXT, created_by TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS approvals (
  ap_id TEXT PRIMARY KEY, draft_id TEXT, fingerprint TEXT, applicant TEXT, approver_role TEXT,
  approver TEXT, status TEXT, opinion TEXT, result TEXT, created_at TEXT, decided_at TEXT
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, user_id TEXT, action TEXT, target TEXT, task_id TEXT, detail TEXT
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
BEGIN SELECT RAISE(ABORT, '审计记录不可修改'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
BEGIN SELECT RAISE(ABORT, '审计记录不可删除'); END;
CREATE TABLE IF NOT EXISTS rule_versions (
  version TEXT PRIMARY KEY, confirm_line REAL, reason TEXT, created_by TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS calc_snapshots (
  snap_id TEXT PRIMARY KEY, engine TEXT, params TEXT, result TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS seq (name TEXT PRIMARY KEY, n INTEGER);

-- 模拟运输系统（适配层专用）
CREATE TABLE IF NOT EXISTS tms_orders (
  order_no TEXT PRIMARY KEY, project TEXT, cargo TEXT, issued_at TEXT, total_t REAL, assigned_t REAL,
  due_from TEXT, due_to TEXT, carrier TEXT
);
CREATE TABLE IF NOT EXISTS tms_waybills (
  waybill_no TEXT PRIMARY KEY, order_no TEXT, plate TEXT, driver TEXT, carrier TEXT, status TEXT,
  start_at TEXT, entrust_no TEXT, ship TEXT, created_by TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS tms_receipts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, waybill_no TEXT, gross_kg INTEGER, tare_kg INTEGER, net_kg INTEGER,
  load_net_kg INTEGER, weigh_no TEXT, images TEXT, written_by TEXT, written_at TEXT, draft_id TEXT
);
CREATE TABLE IF NOT EXISTS tms_payables (
  waybill_no TEXT PRIMARY KEY, rule_matched INTEGER, est_fee REAL, sign_kg INTEGER
);
CREATE TABLE IF NOT EXISTS tms_delegations (
  order_no TEXT PRIMARY KEY, draft_id TEXT, ap_id TEXT, lane TEXT, unit_price REAL, created_by TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS carriers (
  name TEXT PRIMARY KEY, kind TEXT, fleet_n INTEGER, region TEXT, source TEXT
);
CREATE TABLE IF NOT EXISTS fleet_roster (
  plate TEXT PRIMARY KEY, carrier TEXT, collected INTEGER, status TEXT, loc TEXT, note TEXT,
  model TEXT, driver TEXT, cap_t REAL, license_exp TEXT, transport_exp TEXT, source TEXT
);
CREATE TABLE IF NOT EXISTS tms_vehicle_sync (
  id INTEGER PRIMARY KEY AUTOINCREMENT, plate TEXT, fields TEXT, written_by TEXT, written_at TEXT, ap_id TEXT
);

-- 对账电子凭证与业财一体化（v0.27 · RECON-017–023）
CREATE TABLE IF NOT EXISTS recon_vouchers (
  scope TEXT, row_key TEXT, voucher_id TEXT, plate TEXT, ship_no TEXT, source TEXT, status TEXT,
  attachment TEXT, fingerprint TEXT, note TEXT, created_by TEXT, created_at TEXT, confirmed_by TEXT, confirmed_at TEXT,
  PRIMARY KEY (scope, row_key)
);
CREATE TABLE IF NOT EXISTS voucher_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, voucher_id TEXT, scope TEXT, action TEXT, detail TEXT, by_user TEXT, at TEXT
);
-- 车辆维保与绕车检查（v0.27 · VEH-009–VEH-013）
CREATE TABLE IF NOT EXISTS maint_data_items (
  id TEXT PRIMARY KEY, name TEXT, required INTEGER, status TEXT, owner TEXT, due TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS maint_records (
  record_id TEXT PRIMARY KEY, plate TEXT, record_date TEXT, mileage_km INTEGER, work_type TEXT, items TEXT,
  parts TEXT, cost REAL, shop TEXT, source TEXT, attachment TEXT, photo TEXT, created_by TEXT, created_at TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS walkaround_checks (
  check_id TEXT PRIMARY KEY, plate TEXT, driver TEXT, check_at TEXT, photos INTEGER, label TEXT, warning TEXT,
  status TEXT, confirmed_by TEXT, confirmed_at TEXT, note TEXT
);

-- 业务数据
CREATE TABLE IF NOT EXISTS vehicles (
  plate TEXT PRIMARY KEY, carrier TEXT, model TEXT, owner TEXT, driver TEXT, cap_t REAL, vin TEXT,
  license_exp TEXT, transport_exp TEXT, insure_exp TEXT, tare_hist_kg INTEGER, updated_by TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS recognized_docs (
  doc_id TEXT PRIMARY KEY, batch_id TEXT, image TEXT, hint_plate TEXT, kind TEXT, plate TEXT, cargo TEXT,
  gross_kg INTEGER, tare_kg INTEGER, net_kg INTEGER, weigh_at TEXT, no TEXT, print_count INTEGER,
  raw TEXT, fingerprint TEXT
);
CREATE TABLE IF NOT EXISTS trip_results (
  trip_id TEXT PRIMARY KEY, batch_id TEXT, plate TEXT, waybill_no TEXT, data TEXT, tier TEXT,
  record_score REAL, rules TEXT, status TEXT
);
CREATE TABLE IF NOT EXISTS confirmations (
  id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id TEXT, trip_id TEXT, waybill_no TEXT, plate TEXT, date TEXT,
  entrust_no TEXT, ship TEXT, load_gross_kg INTEGER, load_tare_kg INTEGER, load_net_kg INTEGER,
  unload_gross_kg INTEGER, unload_tare_kg INTEGER, unload_net_kg INTEGER, settle_kg INTEGER, settle_from TEXT,
  weigh_nos TEXT, tier TEXT, edits TEXT, reason TEXT, confirmer TEXT, confirmed_at TEXT, handle_min REAL,
  needs_review INTEGER DEFAULT 0, draft_id TEXT
);
CREATE TABLE IF NOT EXISTS rephotos (
  id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id TEXT, trip_id TEXT, plate TEXT, date TEXT, reason TEXT, notified_by TEXT, at TEXT
);
CREATE TABLE IF NOT EXISTS samples (
  id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id TEXT, trip_id TEXT, plate TEXT, result TEXT, note TEXT, by_user TEXT, at TEXT
);
CREATE TABLE IF NOT EXISTS carrier_statements (
  id INTEGER PRIMARY KEY AUTOINCREMENT, period TEXT, plate TEXT, date TEXT, waybill_no TEXT, settle_t REAL
);
CREATE TABLE IF NOT EXISTS recon_reviews (
  id INTEGER PRIMARY KEY AUTOINCREMENT, period TEXT, reviewer TEXT, note TEXT, at TEXT, draft_id TEXT
);
CREATE TABLE IF NOT EXISTS lead_snapshots (run TEXT, item_id TEXT, data TEXT, PRIMARY KEY (run, item_id));
CREATE TABLE IF NOT EXISTS policy_snapshots (run TEXT, item_id TEXT, data TEXT, PRIMARY KEY (run, item_id));
CREATE TABLE IF NOT EXISTS lead_marks (
  item_id TEXT PRIMARY KEY, mark TEXT, reason TEXT, by_user TEXT, at TEXT
);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);

-- 采集 · 报告 · 推送（US-P0-17）
CREATE TABLE IF NOT EXISTS collect_runs (
  run_id TEXT PRIMARY KEY, trigger TEXT, started_at TEXT, finished_at TEXT, status TEXT, sources TEXT, counts TEXT
);
CREATE TABLE IF NOT EXISTS market_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, module TEXT, item_id TEXT, change TEXT, title TEXT,
  sector TEXT, region TEXT, url TEXT, at TEXT
);
CREATE TABLE IF NOT EXISTS reports (
  report_id TEXT PRIMARY KEY, module TEXT, period TEXT, win_from TEXT, win_to TEXT, title TEXT, summary TEXT,
  envelope TEXT, fingerprint TEXT, skipped INTEGER, counts TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS watches (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, module TEXT, word TEXT, created_at TEXT
);
-- 真流程（US-P0-19）：收单批次、识别明细、磅单信息明细、运输系统核对、对账导入与应付账单
CREATE TABLE IF NOT EXISTS intake_batches (
  batch_id TEXT PRIMARY KEY, channel TEXT, source TEXT, carrier TEXT, created_by TEXT, created_at TEXT,
  files INTEGER, status TEXT
);
CREATE TABLE IF NOT EXISTS intake_files (
  id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id TEXT, name TEXT, path TEXT, sender TEXT, plate TEXT,
  docs INTEGER, at TEXT
);
CREATE TABLE IF NOT EXISTS doc_meta (doc_id TEXT PRIMARY KEY, batch_id TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS doc_fixes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id TEXT, batch_id TEXT, field TEXT, before TEXT, after TEXT, reason TEXT,
  plate_hint TEXT, by_user TEXT, at TEXT, draft_id TEXT
);
CREATE TABLE IF NOT EXISTS tms_weigh_details (
  id INTEGER PRIMARY KEY AUTOINCREMENT, waybill_no TEXT, site TEXT, scale_no TEXT, weigh_no TEXT, plate TEXT,
  photos TEXT, tare_t REAL, tare_at TEXT, gross_t REAL, gross_at TEXT, net_t REAL, operator TEXT, op_at TEXT,
  source TEXT, draft_id TEXT
);
CREATE TABLE IF NOT EXISTS tms_checks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, detail_id INTEGER, waybill_no TEXT, result TEXT, note TEXT, by_user TEXT, at TEXT
);
CREATE TABLE IF NOT EXISTS recon_runs (
  run_id TEXT PRIMARY KEY, period TEXT, carrier TEXT, project TEXT, files TEXT, result TEXT, created_by TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS recon_marks (
  run_id TEXT, row_key TEXT, action TEXT, value TEXT, note TEXT, by_user TEXT, at TEXT, PRIMARY KEY (run_id, row_key)
);
CREATE TABLE IF NOT EXISTS recon_locks (
  run_id TEXT PRIMARY KEY, reviewer TEXT, note TEXT, at TEXT, draft_id TEXT
);
CREATE TABLE IF NOT EXISTS tms_bills (
  bill_no TEXT PRIMARY KEY, run_id TEXT, period TEXT, carrier TEXT, project TEXT, rows INTEGER, tons REAL,
  amount REAL, import_file TEXT, status TEXT, imported_by TEXT, imported_at TEXT, generated_by TEXT, generated_at TEXT,
  sent_by TEXT, sent_at TEXT, decided_by TEXT, decided_at TEXT, opinion TEXT
);
CREATE TABLE IF NOT EXISTS notices (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, report_id TEXT, module TEXT, title TEXT, body TEXT,
  words TEXT, created_at TEXT, read_at TEXT
);
CREATE TABLE IF NOT EXISTS obs_runs (
  run_id TEXT PRIMARY KEY, kind TEXT, trigger TEXT, by_user TEXT, started_at TEXT, seconds REAL, status TEXT,
  summary TEXT, results TEXT
);
CREATE TABLE IF NOT EXISTS obs_marks (
  turn_id INTEGER PRIMARY KEY, agent TEXT, cause TEXT, expect TEXT, by_user TEXT, at TEXT
);
CREATE TABLE IF NOT EXISTS obs_proposals (
  pid TEXT PRIMARY KEY, agent TEXT, fkey TEXT, title TEXT, body TEXT, status TEXT, by_user TEXT, created_at TEXT,
  decided_by TEXT, decided_at TEXT, opinion TEXT, packet TEXT
);
-- 高德 / 开放路网泛化线路缓存（v0.31 · DD-POC-111）
CREATE TABLE IF NOT EXISTS map_routes (
  ok TEXT, dk TEXT, km TEXT, toll TEXT, duration_min INTEGER, source TEXT, note TEXT,
  expires_at TEXT, created_at TEXT, PRIMARY KEY (ok, dk, source)
);
-- 经营问数全量拟真台账：55 台车 2026-12-01 至 2026-12-24（v0.31 · DD-POC-114）
CREATE TABLE IF NOT EXISTS sim_vehicle_month (
  plate TEXT, carrier TEXT, project TEXT, lane TEXT, model TEXT, cap_t REAL, work_days INTEGER,
  trips INTEGER, loaded_t REAL, loaded_km REAL, empty_km REAL, revenue REAL, energy_cost REAL,
  maint_cost REAL, wage_cost REAL, toll_cost REAL, fixed_cost REAL, mgmt_cost REAL, total_cost REAL,
  gross_profit REAL, receivable REAL, settled REAL
);
-- 三个会议场景示意（v0.37 · DD-POC-148）：车货快抢 / 司机确认 / 群巡检
CREATE TABLE IF NOT EXISTS spot_orders (
  spot_id TEXT PRIMARY KEY, mode TEXT, origin TEXT, dest TEXT, cargo TEXT, tons REAL, load_at TEXT,
  price_cap REAL, reason TEXT, note TEXT, status TEXT, created_by TEXT, created_at TEXT,
  driver_plate TEXT, driver_name TEXT, deal_price REAL, deal_at TEXT, draft_id TEXT
);
CREATE TABLE IF NOT EXISTS spot_offers (
  offer_id TEXT PRIMARY KEY, spot_id TEXT, plate TEXT, driver TEXT, carrier TEXT, kind TEXT, price REAL,
  eta_min INTEGER, status TEXT, at TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS driver_confirms (
  confirm_id TEXT PRIMARY KEY, row_key TEXT, period TEXT, carrier TEXT, ship_no TEXT, plate TEXT, driver TEXT,
  waybill_no TEXT, tons REAL, amount REAL, status TEXT, channel TEXT, sent_by TEXT, sent_at TEXT,
  replied_at TEXT, reason TEXT, evidence TEXT, draft_id TEXT
);
CREATE TABLE IF NOT EXISTS patrol_photos (
  photo_id TEXT PRIMARY KEY, msg_id TEXT, plate TEXT, driver TEXT, sender TEXT, plate_in_msg TEXT, msg_at TEXT,
  drive_date TEXT, slot TEXT, file TEXT, clarity TEXT, label TEXT, issues TEXT, box TEXT, status TEXT,
  warning TEXT, confirmed_by TEXT, confirmed_at TEXT, note TEXT
);
"""


def conn() -> sqlite3.Connection:
    global _conn
    with _lock:
        if _conn is None:
            DB_PATH.parent.mkdir(parents=True, exist_ok=True)
            _conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, isolation_level=None)
            _conn.row_factory = sqlite3.Row
            _conn.execute("PRAGMA journal_mode=WAL")
            _conn.executescript(SCHEMA)
            _migrate(_conn)
        return _conn


def _migrate(c: sqlite3.Connection) -> None:
    """已有库补列（v3.1 车队台账明细字段）；新库直接由 SCHEMA 建好。"""
    have = {r[1] for r in c.execute("PRAGMA table_info(fleet_roster)").fetchall()}
    for col, ddl in (("model", "TEXT"), ("driver", "TEXT"), ("cap_t", "REAL"), ("license_exp", "TEXT"),
                     ("transport_exp", "TEXT"), ("source", "TEXT")):
        if col not in have:
            c.execute(f"ALTER TABLE fleet_roster ADD COLUMN {col} {ddl}")


def use_path(path: Path) -> None:
    """测试用：切换到独立库文件。"""
    global _conn, DB_PATH
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn = None
        DB_PATH = path


def q(sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    with _lock:
        return [dict(r) for r in conn().execute(sql, args).fetchall()]


def one(sql: str, args: tuple = ()) -> Optional[dict[str, Any]]:
    rows = q(sql, args)
    return rows[0] if rows else None


def x(sql: str, args: tuple = ()) -> int:
    with _lock:
        cur = conn().execute(sql, args)
        return cur.lastrowid


def many(sql: str, rows: list[tuple]) -> None:
    with _lock:
        c = conn()
        c.execute("BEGIN")
        try:
            c.executemany(sql, rows)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def next_id(prefix: str, day: Optional[str] = None, width: int = 4) -> str:
    """编号：前缀-日期-流水（SRS 2.3.2）。"""
    day = day or datetime.now().strftime("%Y%m%d")
    name = f"{prefix}-{day}"
    with _lock:
        row = conn().execute("SELECT n FROM seq WHERE name=?", (name,)).fetchone()
        n = (row["n"] if row else 0) + 1
        conn().execute("INSERT OR REPLACE INTO seq(name, n) VALUES(?, ?)", (name, n))
    return f"{name}-{n:0{width}d}"


def audit(user_id: str, action: str, target: str = "", task_id: str = "", detail: Any = None) -> None:
    x("INSERT INTO audit(at, user_id, action, target, task_id, detail) VALUES(?,?,?,?,?,?)",
      (now(), user_id, action, target, task_id, json.dumps(detail, ensure_ascii=False, default=str)))


def kv_get(k: str, default: Any = None) -> Any:
    row = one("SELECT v FROM kv WHERE k=?", (k,))
    return json.loads(row["v"]) if row else default


def kv_set(k: str, v: Any) -> None:
    x("INSERT OR REPLACE INTO kv(k, v) VALUES(?, ?)", (k, json.dumps(v, ensure_ascii=False, default=str)))


def reset_all() -> None:
    """清空并重建（审计表也重建：仅用于恢复演练数据，重建前把旧审计归档到文件）。"""
    global _conn
    with _lock:
        if _conn is not None:
            _conn.close()
            _conn = None
        if DB_PATH.exists():
            archive = DB_PATH.with_name(f"xinggang_poc.{datetime.now().strftime('%Y%m%d%H%M%S')}.bak.db")
            DB_PATH.rename(archive)
        for suffix in ("-wal", "-shm"):
            p = Path(str(DB_PATH) + suffix)
            if p.exists():
                p.unlink()
        conn()
