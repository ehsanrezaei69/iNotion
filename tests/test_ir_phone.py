from inotion.web.ir_phone import normalize_ir_mobile


def test_normalize_ir_mobile() -> None:
    assert normalize_ir_mobile("09123456789") == "09123456789"
    assert normalize_ir_mobile("9123456789") == "09123456789"
    assert normalize_ir_mobile("+989123456789") == "09123456789"
    assert normalize_ir_mobile("00989123456789") == "09123456789"
    assert normalize_ir_mobile("98123456789") is None
    assert normalize_ir_mobile("") is None
