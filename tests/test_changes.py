"""What an edit changes, shown before saving (core/changes.py)."""

from dibekho.core.changes import Change, Item, compare
from dibekho.i18n import t
from dibekho.ui.common import changes_text


def _line(key, qty, price=""):
    return Item(key, f"Hàng {key}", [("SL", qty), ("Giá", price)])


def test_nothing_changed():
    head = [("Ngày", "01/11/2026")]
    assert compare(head, list(head), [_line(1, "2")], [_line(1, "2")]) == []
    assert changes_text([]) == t("changes.none")


def test_head_lines_added_removed_and_changed():
    found = compare([("Ngày", "01/11"), ("Ghi chú", "")], [("Ngày", "02/11"), ("Ghi chú", "gấp")],
                    [_line(1, "2", "100"), _line(2, "5")], [_line(1, "3", "100"), _line(3, "1")])
    assert found == [
        Change("head", "", [("Ngày", "01/11", "02/11"), ("Ghi chú", "", "gấp")]),
        Change("changed", "Hàng 1", [("SL", "2", "3")]),
        Change("added", "Hàng 3", [("SL", "", "1")]),
        Change("removed", "Hàng 2", [("SL", "5", "")]),
    ]
    text = changes_text(found)
    assert "Ngày: 01/11 → 02/11" in text and "Ghi chú: (trống) → gấp" in text
    assert "• Hàng 1: SL: 2 → 3" in text and "＋ Thêm Hàng 3 — SL: 1" in text and "－ Bỏ Hàng 2 — SL: 5" in text


def test_a_product_on_several_lines_keeps_its_unchanged_lines():
    old = [_line(1, "2", "100"), _line(1, "5", "90")]
    assert compare([], [], old, [_line(1, "5", "90")]) == [Change("removed", "Hàng 1", [("SL", "2", ""), ("Giá", "100", "")])]
    assert compare([], [], old, [_line(1, "5", "90"), _line(1, "3", "100")]) == [
        Change("changed", "Hàng 1", [("SL", "2", "3")])]
    assert compare([], [], old, list(reversed(old))) == []  # only the order
