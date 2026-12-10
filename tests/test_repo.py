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


def test_checking_subtask_keeps_its_place(tmp_path: Path) -> None:
    db = tmp_path / "suborder.db"
    r = Repository(db)
    try:
        parent = r.add_task("اصلی")
        a = r.add_task("اول", parent_id=parent)
        b = r.add_task("دوم", parent_id=parent)
        before = [x["id"] for x in r.list_subtasks(parent)]
        assert before == [a, b]
        pos = r.get_task(a)["position"]
        assert r.update_task(a, status="done")
        assert r.get_task(a)["position"] == pos
        assert [x["id"] for x in r.list_subtasks(parent)] == [a, b]
    finally:
        r.close()


def test_parent_task_reports_subtask_count(tmp_path: Path) -> None:
    db = tmp_path / "subs.db"
    r = Repository(db)
    try:
        parent = r.add_task("اصلی")
        r.add_task("زیر", parent_id=parent)
        rows = r.list_tasks()
        assert len(rows) == 1
        assert rows[0]["subtask_count"] == 1
    finally:
        r.close()


def test_status_change_is_written_in_history(tmp_path: Path) -> None:
    db = tmp_path / "status-history.db"
    r = Repository(db)
    try:
        tid = r.add_task("گزارش")
        assert r.update_task(tid, status="done", actor_email="user@example.com")
        logged = [row for row in r.list_activity(tid) if row["action"] == "status"]
        assert logged[-1]["detail"] == "از «باید انجام شود» به «انجام شده»"
        assert str(logged[-1]["created_at"]).endswith("Z")
        r.apply_board({"todo": [], "doing": [tid], "done": []}, actor_email="user@example.com")
        again = [row for row in r.list_activity(tid) if row["action"] == "status"]
        assert again[-1]["detail"] == "از «انجام شده» به «در حال انجام»"
        before = len(again)
        r.apply_board({"todo": [], "doing": [tid], "done": []}, actor_email="user@example.com")
        assert len([row for row in r.list_activity(tid) if row["action"] == "status"]) == before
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


def test_new_task_and_status_change_go_to_top(tmp_path: Path) -> None:
    db = tmp_path / "top.db"
    r = Repository(db)
    try:
        first = r.add_task("قدیمی")
        second = r.add_task("جدید")
        todo = [x for x in r.list_tasks() if x["status"] == "todo"]
        todo.sort(key=lambda x: x["position"])
        assert [x["id"] for x in todo] == [second, first]
        r.update_task(first, status="doing")
        doing = [x for x in r.list_tasks() if x["status"] == "doing"]
        doing.sort(key=lambda x: x["position"])
        assert doing[0]["id"] == first
        older_doing = r.add_task("انجام‌قدیمی", status="doing")
        # wait prepend so older_doing added after first should be on top
        doing2 = [x for x in r.list_tasks() if x["status"] == "doing"]
        doing2.sort(key=lambda x: x["position"])
        assert doing2[0]["id"] == older_doing
        r.apply_board({"todo": [second], "doing": [first, older_doing], "done": []})
        doing3 = [x for x in r.list_tasks() if x["status"] == "doing"]
        doing3.sort(key=lambda x: x["position"])
        assert [x["id"] for x in doing3] == [first, older_doing]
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


def test_assigned_copy_keeps_status_apart(tmp_path: Path) -> None:
    db = tmp_path / "asg.db"
    owner = Repository(db, owner_email="09120000001")
    other = Repository(db, owner_email="09120000002")
    try:
        tid = owner.add_task("گزارش", assignee_email="09120000002")
        src = owner.get_task(tid)
        assert src and src["mirror_id"]
        copy_id = int(src["mirror_id"])
        copy = other.get_task(copy_id)
        assert copy and copy["status"] == "todo" and copy["assigned_by"] == "09120000001"
        assert other.update_task(copy_id, title="گزارش تازه")
        assert owner.get_task(tid)["title"] == "گزارش تازه"
        assert owner.update_task(tid, status="doing")
        assert other.get_task(copy_id)["status"] == "todo"
        assert owner.get_task(tid)["status"] == "doing"
        assert other.update_task(copy_id, status="done")
        assert owner.get_task(tid)["status"] == "done"
        mine_ids = [int(t["id"]) for t in other.list_mine()]
        assert copy_id in mine_ids
        assert tid not in mine_ids
        assert other.delete_task(copy_id)
        left = owner.get_task(tid)
        assert left and left.get("assignee_email") in (None, "") and not left.get("mirror_id")
        assert owner.update_task(tid, assignee_email="", clear_due=True, title="گزارش")
        cleared = owner.get_task(tid)
        assert cleared and cleared.get("due_at") in (None, "")
    finally:
        other.close()
        owner.close()


def test_board_columns_are_per_board_and_keep_tasks(tmp_path: Path) -> None:
    db = tmp_path / "cols.db"
    r = Repository(db)
    try:
        first = r.create_kanban_board("الف")
        second = r.create_kanban_board("ب")
        r.rename_board_column(first, "todo", "صف بررسی")
        added = r.add_board_column(first, "منتظر")
        assert added["key"].startswith("c")
        assert [c["title"] for c in r.list_board_columns(first)] == [
            "صف بررسی", "در حال انجام", "منتظر", "انجام شده",
        ]
        assert [c["title"] for c in r.list_board_columns(second)] == [
            "باید انجام شود", "در حال انجام", "انجام شده",
        ]
        tid = r.add_task("نمونه", status="todo", board_id=first)
        assert r.get_task(tid)["status"] == "todo"
        try:
            r.delete_board_column(first, "todo")
            raise AssertionError("column with tasks should stay")
        except ValueError as exc:
            assert "تسک" in str(exc)
        r.delete_board_column(first, added["key"])
        assert added["key"] not in {c["key"] for c in r.list_board_columns(first)}
        moved = r.add_task("دوم", status=added["key"], board_id=first)
        assert r.get_task(moved)["status"] == "todo"
        assert r.update_task(tid, status="doing")
        assert r.update_task(moved, status="doing")
        sub = r.add_task("زیر", status="todo", board_id=first, parent_id=tid)
        assert sub
        todo = next(c for c in r.list_board_columns(first) if c["key"] == "todo")
        assert todo["task_count"] == 0
        r.delete_board_column(first, "todo")
        assert "todo" not in {c["key"] for c in r.list_board_columns(first)}
        saved = r.save_board_columns(first, [
            {"key": "done", "title": "در حال انجام"},
            {"key": "doing", "title": "تمام"},
        ])
        assert [c["key"] for c in saved] == ["done", "doing"]
        assert [c["title"] for c in saved] == ["در حال انجام", "تمام"]
        assert all(str(c["color"]).startswith("#") and len(c["color"]) == 7 for c in saved)
        painted = r.save_board_columns(first, [
            {"key": c["key"], "title": c["title"], "color": "#ec4899" if c["key"] == "doing" else c["color"]}
            for c in saved
        ])
        assert next(c["color"] for c in painted if c["key"] == "doing") == "#ec4899"
        r.delete_board_column(second, "done")
        assert "done" not in {c["key"] for c in r.list_board_columns(second)}
        try:
            r.delete_board_column(first, "doing")
            raise AssertionError("column with tasks should stay")
        except ValueError as exc:
            assert "تسک" in str(exc)
    finally:
        r.close()


def test_saved_tags_are_personal_and_kept(tmp_path: Path) -> None:
    db = tmp_path / "saved-tags.db"
    sara = Repository(db, owner_email="sara")
    reza = Repository(db, owner_email="reza")
    try:
        tid = sara.add_task("کار سارا", tags=["فوری", "مالی"])
        names = {row["name"] for row in sara.list_saved_tags()}
        assert names == {"فوری", "مالی"}
        assert [row["name"] for row in sara.list_saved_tags("فو")] == ["فوری"]
        assert reza.list_saved_tags() == []
        sara._conn.execute("DELETE FROM person_tags")
        sara._conn.commit()
        assert {row["name"] for row in sara.list_saved_tags()} == {"فوری", "مالی"}
        sara.set_task_tags(tid, [])
        assert {row["name"] for row in sara.list_saved_tags()} == {"فوری", "مالی"}
    finally:
        sara.close()
        reza.close()
