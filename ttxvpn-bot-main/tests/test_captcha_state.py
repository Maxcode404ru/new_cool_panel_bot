import pytest

from services import captcha


@pytest.fixture(autouse=True)
def _clear_captcha_state():
    for store in (captcha._captcha_states, captcha._block_states, captcha._event_windows):
        store.clear()
    yield
    for store in (captcha._captcha_states, captcha._block_states, captcha._event_windows):
        store.clear()


def test_captcha_state_stores_are_bounded():
    for store in (captcha._captcha_states, captcha._block_states, captcha._event_windows):
        assert store.maxsize == 50_000


def test_record_event_reaches_threshold_for_one_action():
    uid = 424_242
    assert captcha.record_event(uid, "menu:topup", threshold=3, window_seconds=5) is False
    assert captcha.record_event(uid, "menu:topup", threshold=3, window_seconds=5) is False
    assert captcha.record_event(uid, "menu:topup", threshold=3, window_seconds=5) is True


def test_record_event_keeps_action_windows_separate():
    uid = 424_243
    captcha.record_event(uid, "menu:topup", threshold=2, window_seconds=5)
    assert captcha.record_event(uid, "menu:promo", threshold=2, window_seconds=5) is False


def test_correct_captcha_answer_clears_challenge_and_event_window():
    uid = 424_244
    question, _ = captcha.generate_captcha(uid, attempts=3)
    assert captcha.is_awaiting_captcha(uid) is True
    answer = eval(question.replace(" ", ""))

    correct, _ = captcha.verify_answer(uid, answer, block_minutes=10)

    assert correct is True
    assert captcha.is_awaiting_captcha(uid) is False
    assert uid not in captcha._event_windows


def test_exhausted_captcha_attempts_block_user():
    uid = 424_245
    question, _ = captcha.generate_captcha(uid, attempts=1)
    answer = eval(question.replace(" ", ""))

    correct, left = captcha.verify_answer(uid, answer + 1, block_minutes=10)

    assert (correct, left) == (False, 0)
    assert captcha.is_blocked(uid) is True
    assert captcha.block_remaining_minutes(uid) >= 1
