from inotion.web.ir_phone import normalize_ir_mobile, normalize_otp_code


def test_normalize_ir_mobile() -> None:
    assert normalize_ir_mobile("09123456789") == "09123456789"
    assert normalize_ir_mobile("9123456789") == "09123456789"
    assert normalize_ir_mobile("+989123456789") == "09123456789"
    assert normalize_ir_mobile("00989123456789") == "09123456789"
    assert normalize_ir_mobile("98123456789") is None
    assert normalize_ir_mobile("") is None


def test_normalize_otp_code_persian_digits() -> None:
    assert normalize_otp_code("۱۲۳۴۵۶") == "123456"
    assert normalize_otp_code("١٢٣٤٥٦") == "123456"
    assert normalize_otp_code(" ۱۲۳ ۴۵۶ ") == "123456"
    assert normalize_otp_code("123456") == "123456"


def test_normalize_ir_mobile_persian_and_arabic_digits() -> None:
    assert normalize_ir_mobile("۰۹۱۲۵۰۸۰۰۱۴") == "09125080014"
    assert normalize_ir_mobile("٩١٢٥٠٨٠٠١٤") == "09125080014"
    assert normalize_ir_mobile("٠٩١٢٥٠٨٠٠١٤") == "09125080014"
    assert normalize_ir_mobile("+۹۸ ۹۱۲ ۵۰۸ ۰۰۱۴") == "09125080014"
