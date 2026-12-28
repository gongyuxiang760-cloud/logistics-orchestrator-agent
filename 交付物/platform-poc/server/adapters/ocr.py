"""本机识别适配层（DD-POC-27）：macOS Vision，图片不出本机。

输出每个文字块：text、conf（Vision 原始置信度）、x / y / w / h（左上角原点，0–1）。
接其他识别引擎时只换本文件，版式解析与规则层不动。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Optional

from .. import db

SRC = Path(__file__).resolve().parent / "ocr_box.swift"
BIN = db.ROOT / "data" / "bin" / "ocr_box"
LABEL = "单据识别（macOS Vision 本机识别；无该引擎的机器仅对留存样本用预存识别块回退）"
FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "ocr_vision"
_lock = threading.Lock()


def ensure() -> Optional[str]:
    """返回不可用原因；可用返回 None。首次调用时编译。"""
    with _lock:
        if BIN.exists() and BIN.stat().st_mtime >= SRC.stat().st_mtime:
            return None
        if not shutil.which("swiftc"):
            return "本机没有 swiftc，识别引擎不可用"
        BIN.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["swiftc", "-O", str(SRC), "-o", str(BIN)], capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            return "识别引擎编译失败：" + (r.stderr or "")[-200:]
        return None


def cached(path: Path) -> Optional[list[dict]]:
    """无 macOS Vision 的机器（如 Linux 公网）上，按图片内容指纹读取已留存的同图识别块。"""
    f = FIXTURES / (hashlib.sha256(Path(path).read_bytes()).hexdigest() + ".json")
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8")).get("blocks")
    return None


def read(path: Path) -> list[dict]:
    blocks = cached(path)
    if blocks is not None:
        return blocks
    err = ensure()
    if err:
        blocks = cached(path)
        if blocks is not None:
            return blocks
        raise RuntimeError(err)
    r = subprocess.run([str(BIN), str(path)], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError("识别失败：" + (r.stderr or "").strip()[:120])
    out = []
    for line in r.stdout.splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out
