"""Append-only record of every action Deskhand ran or was asked to run."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path


class ActionLog:
    def __init__(self, path: Path) -> None:
        self.path = path

    def record(self, action: str, args: dict, tier: str, confirmed: bool, result: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        row = {
            "time": dt.datetime.now().isoformat(timespec="seconds"),
            "action": action,
            "args": args,
            "tier": tier,
            "confirmed": confirmed,
            "result": result,
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
