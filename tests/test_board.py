from inotion.board_html import render_board


def test_render_board_contains_structure() -> None:
    html = render_board([], variant="dark")
    assert "<!DOCTYPE html>" in html
    assert "Vazirmatn" in html
    assert "در انتظار" in html


def test_render_board_light_variant() -> None:
    html = render_board([], variant="light")
    assert "--bg: #f6f5f2" in html
