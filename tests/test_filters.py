import pytest

from tg_job_monitor.config import DEFAULT_JUNK
from tg_job_monitor.filters import is_junk, keyword_match


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("We need a PYTHON developer", True),
        ("We need a Java developer", False),
        ("Python Team Lead", False),
    ],
)
def test_keyword_match(text, expected):
    assert keyword_match(text, ["python"], ["team lead"]) is expected


def test_no_include_words_means_everything_passes_except_excluded():
    assert keyword_match("anything", [], ["spam"])
    assert not keyword_match("SPAM offer", [], ["spam"])


def test_short_post_is_junk():
    assert is_junk("Python job", [])
    assert not is_junk("x" * 80, [])


def test_default_junk_words_match_any_case():
    text = "ВЕБИНАР для разработчиков. " + "x" * 80
    assert is_junk(text, DEFAULT_JUNK)
    assert not is_junk(text, [])
