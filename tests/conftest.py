import pytest

from pb_core import state


@pytest.fixture(autouse=True)
def fresh_warned(monkeypatch):
    # Section 52 step D: "once per session" console warnings must not leak from one test into another.
    monkeypatch.setattr(state, "warned", set())
