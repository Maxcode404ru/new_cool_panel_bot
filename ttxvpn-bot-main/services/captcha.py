import random
import time
from collections import deque
from dataclasses import dataclass

from cachetools import TTLCache


@dataclass
class _CaptchaState:
    answer: int
    attempts_left: int
    expires_at: float


@dataclass
class _BlockState:
    until: float


_CAPTCHA_ANSWER_TTL = 60

# Per-user state. Bounded so an unbounded stream of distinct users (or of
# distinct callback_data per user, for the sliding windows) cannot grow the
# process heap for the lifetime of the bot. Each store keeps its own explicit
# deadline check as well, so eviction never shortens a block.
_captcha_states: TTLCache = TTLCache(maxsize=50_000, ttl=_CAPTCHA_ANSWER_TTL * 2)
_block_states: TTLCache = TTLCache(maxsize=50_000, ttl=86_400)
# uid → {cb_data → deque of timestamps}
_event_windows: TTLCache = TTLCache(maxsize=50_000, ttl=600)


def is_blocked(uid: int) -> bool:
    state = _block_states.get(uid)
    if not state:
        return False
    if time.monotonic() > state.until:
        _block_states.pop(uid, None)
        return False
    return True


def block_remaining_minutes(uid: int) -> int:
    state = _block_states.get(uid)
    if not state:
        return 0
    remaining = state.until - time.monotonic()
    return max(1, int(remaining / 60))


def is_awaiting_captcha(uid: int) -> bool:
    state = _captcha_states.get(uid)
    if not state:
        return False
    if time.monotonic() > state.expires_at:
        _captcha_states.pop(uid, None)
        return False
    return True


def record_event(uid: int, cb_data: str, threshold: int, window_seconds: int) -> bool:
    """Records an event. Returns True if the spam threshold was exceeded."""
    now = time.monotonic()
    windows = _event_windows.get(uid)
    if windows is None:
        windows = {}
        _event_windows[uid] = windows

    dq = windows.get(cb_data)
    if dq is None:
        dq = deque()
        windows[cb_data] = dq
    while dq and now - dq[0] > window_seconds:
        dq.popleft()

    dq.append(now)
    return len(dq) >= threshold


def generate_captcha(uid: int, attempts: int) -> tuple[str, list[int]]:
    """Generates a new challenge. Returns (question text, answer options [4 total])."""
    a = random.randint(1, 9)
    b = random.randint(1, 9)
    op = random.choice(["+", "-"])
    if op == "-" and b > a:
        a, b = b, a
    answer = a + b if op == "+" else a - b

    wrong: set[int] = set()
    attempts_generate = 0
    while len(wrong) < 3 and attempts_generate < 30:
        delta = random.randint(-4, 4)
        if delta == 0:
            delta = random.choice([-1, 1])
        fake = answer + delta
        if 0 <= fake <= 18:
            wrong.add(fake)
        attempts_generate += 1

    # Add fallback options if we didn't reach 3
    for fallback in range(0, 19):
        if len(wrong) >= 3:
            break
        if fallback != answer:
            wrong.add(fallback)

    options = [answer] + list(wrong)[:3]
    random.shuffle(options)

    _captcha_states[uid] = _CaptchaState(
        answer=answer,
        attempts_left=attempts,
        expires_at=time.monotonic() + _CAPTCHA_ANSWER_TTL,
    )

    return f"{a} {op} {b}", options


def verify_answer(uid: int, given: int, block_minutes: int) -> tuple[bool, int]:
    """Checks the answer. Returns (correct?, attempts left).
    Blocks the user once attempts are exhausted."""
    state = _captcha_states.get(uid)
    if not state:
        return False, 0

    if given == state.answer:
        _captcha_states.pop(uid, None)
        # Reset the event windows for the user
        _event_windows.pop(uid, None)
        return True, state.attempts_left

    state.attempts_left -= 1
    if state.attempts_left <= 0:
        _captcha_states.pop(uid, None)
        _block_states[uid] = _BlockState(until=time.monotonic() + block_minutes * 60)
        return False, 0

    return False, state.attempts_left
