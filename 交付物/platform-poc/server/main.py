"""启动：python3 -m server.main [--port 8790] [--reset] [--no-scheduler]"""
from __future__ import annotations

import argparse

from . import app, db, scheduler, seed


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--reset", action="store_true", help="归档旧库并重新灌入演练数据")
    ap.add_argument("--no-scheduler", action="store_true", help="不启动定时采集与固定报告")
    a = ap.parse_args()
    if a.reset:
        db.reset_all()
        seed.seed(force=True)
        seed.seed_board()
    if not a.no_scheduler:
        scheduler.start(catch_up=True)
    app.serve(port=a.port)


if __name__ == "__main__":
    main()
