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
