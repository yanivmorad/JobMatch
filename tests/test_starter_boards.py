"""רשימת החברות ההתחלתית תקינה. בלי רשת: שהלוחות עצמם עונים נבדק חי כשהרשימה נבנתה."""
from services.job_boards import parse_board_url
from services.starter_boards import STARTER_BOARDS


def test_every_starter_board_is_supported_and_unique():
    refs = {b["name"]: parse_board_url(b["url"]) for b in STARTER_BOARDS}
    assert [name for name, ref in refs.items() if ref is None] == []
    assert len({ref.key for ref in refs.values()}) == len(STARTER_BOARDS)


def test_starter_boards_have_a_name_a_note_and_a_plain_board_link():
    for board in STARTER_BOARDS:
        assert set(board) == {"name", "url", "note"}
        assert board["name"].strip() and board["note"].strip()
        assert board["url"].startswith("https://") and "?" not in board["url"]


def test_starter_boards_are_sorted_by_name():
    names = [b["name"].casefold() for b in STARTER_BOARDS]
    assert names == sorted(names)
    assert 25 <= len(names) <= 40
