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
