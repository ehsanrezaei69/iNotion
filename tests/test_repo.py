from pathlib import Path

from inotion.repository import Repository


def test_add_list_filter_tags(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    r = Repository(db)
    try:
        a = r.add_task("Alpha", tags=["work", "urgent"])
        b = r.add_task("Beta", tags=["home"])
        assert a != b
        all_rows = r.list_tasks()
        assert len(all_rows) == 2
        w = r.list_tasks(tag_names=["work"])
        assert len(w) == 1 and w[0]["title"] == "Alpha"
        both = r.list_tasks(tag_names=["work", "urgent"])
        assert len(both) == 1
        r.add_tags(b, ["work"])
        w2 = r.list_tasks(tag_names=["work"])
        assert len(w2) == 2
    finally:
        r.close()


def test_apply_board_reorders(tmp_path: Path) -> None:
    db = tmp_path / "board.db"
    r = Repository(db)
    try:
        a = r.add_task("A")
        b = r.add_task("B")
        r.apply_board({"todo": [b, a], "doing": [], "done": []})
        rows = r.list_tasks()
        assert [x["id"] for x in rows if x["status"] == "todo"] == [b, a]
    finally:
        r.close()


def test_clear_due(tmp_path: Path) -> None:
    db = tmp_path / "c.db"
    r = Repository(db)
    try:
        tid = r.add_task("Due task", due_at="2026-05-01T10:00:00Z")
        ok = r.update_task(tid, clear_due=True, title="Due task")
        assert ok
        row = r.get_task(tid)
        assert row is not None
        assert row["due_at"] is None
    finally:
        r.close()


def test_task_time_logs_and_summary(tmp_path: Path) -> None:
    db = tmp_path / "time.db"
    r = Repository(db, owner_email="owner@example.com")
    try:
        tid = r.add_task("Track me", actor_email="owner@example.com")
        r.add_time_log(tid, "ali@example.com", 30, "initial work")
        r.add_time_log(tid, "ali@example.com", 45)
        r.add_time_log(tid, "sara@example.com", 20, "review")
        logs = r.list_time_logs(tid)
        assert len(logs) == 3
        summary = r.time_summary(tid)
        assert summary["total_minutes"] == 95
        by_user = {x["actor_email"]: x["total_minutes"] for x in summary["by_user"]}
        assert by_user["ali@example.com"] == 75
        assert by_user["sara@example.com"] == 20
    finally:
        r.close()
