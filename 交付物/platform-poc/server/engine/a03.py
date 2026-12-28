"""甲方测算原表引擎（A03-calc/assets）的共享入口：经营测算、经营问数、车货匹配都从这里取，共用一把锁。

覆盖原表参数只能在 LOCK 内进行并在 finally 恢复；不改引擎文件。
"""
from __future__ import annotations

import sys
import threading

from .. import db

ENGINE_DIR = db.ROOT.parent / "repo-skeleton" / "40-project" / "A03-calc" / "assets"
sys.path.insert(0, str(ENGINE_DIR))
import engine_breakeven as EB  # noqa: E402
import engine_keyan as EK  # noqa: E402

LOCK = threading.Lock()
LANE_WORDS = {"lane1": ("都安", "海港市码头"), "lane2": ("田东", "锦鑫")}
LANE_DEST = {"lane1": ("都安",), "lane2": ("田东", "锦鑫")}
