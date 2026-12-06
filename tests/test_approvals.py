import json

from app.actionlog import ActionLog
from app.approvals import PendingStore


def test_take_once():
    s = PendingStore()
    rid = s.propose("shutdown", {}, 42)
    assert s.take(rid, 42).action == "shutdown"
    assert s.take(rid, 42) is None  # Review Focus 4: second tap


def test_expired():
    t = [0.0]
    s = PendingStore(ttl_s=120, clock=lambda: t[0])
    rid = s.propose("sleep", {}, 42)
    t[0] = 121
    assert s.take(rid, 42) is None


def test_not_yet_expired():
    t = [0.0]
    s = PendingStore(ttl_s=120, clock=lambda: t[0])
    rid = s.propose("sleep", {}, 42)
    t[0] = 119
    assert s.take(rid, 42).action == "sleep"


def test_wrong_user_keeps_request():
    s = PendingStore()
    rid = s.propose("sleep", {}, 42)
    assert s.take(rid, 7) is None
    assert s.take(rid, 42) is not None


def test_unknown_id():
    assert PendingStore().take("nope", 42) is None


def test_log_line(tmp_path):
    ActionLog(tmp_path / "logs" / "a.jsonl").record("lock", {}, "safe", False, "ok")
    row = json.loads((tmp_path / "logs" / "a.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert row["action"] == "lock" and row["confirmed"] is False and row["result"] == "ok"
    assert "time" in row and row["tier"] == "safe" and row["args"] == {}
