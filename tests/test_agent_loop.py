"""The agent loop acts only on a reply the model finished.

Fake model replies and a fake browser: no network, no API key, no Playwright.
"""

from types import SimpleNamespace

import pytest

from veil import agent


class FakeBrowser:
    url = "http://portal.example/"

    def __init__(self):
        self.ran = []

    def screenshot(self):
        return b"png"

    def execute(self, actions):
        self.ran += [a["type"] for a in actions]


def _reply(status="completed", reason=None, click=False, text=""):
    call = SimpleNamespace(type="computer_call", call_id="c1", pending_safety_checks=[],
                           actions=[{"type": "click", "x": 640, "y": 400}])
    return SimpleNamespace(
        id="resp_1", status=status, usage=None, output=[call] if click else [], output_text=text,
        incomplete_details=SimpleNamespace(reason=reason) if reason else None)


@pytest.fixture
def run(monkeypatch):
    """Run the real loop over a list of replies. Returns (result, browser, replies left)."""
    monkeypatch.setenv("MODEL_API_KEY", "not-a-key")

    def _run(*replies):
        queue = list(replies)

        def create(**kw):
            r = queue.pop(0)
            return SimpleNamespace(headers={}, parse=lambda: r)
        client = SimpleNamespace(responses=SimpleNamespace(
            with_raw_response=SimpleNamespace(create=create)))
        monkeypatch.setattr(agent, "OpenAI", lambda **kw: client)
        browser = FakeBrowser()
        return agent.run_agent("task", browser.url, driver=browser), browser, queue
    return _run


def test_a_finished_reply_runs_its_actions(run):
    res, browser, _ = run(_reply(click=True), _reply(text="Paid, $120."))
    assert browser.ran == ["click"]
    assert (res.final, res.stopped, res.steps) == ("Paid, $120.", "", 1)


@pytest.mark.parametrize("status, reason, stopped", [
    ("incomplete", "max_output_tokens", "reply not finished: incomplete (max_output_tokens)"),
    ("incomplete", "content_filter", "reply not finished: incomplete (content_filter)"),
    ("failed", None, "reply not finished: failed"),
    (None, None, "reply not finished: None"),
])
def test_an_unfinished_reply_never_reaches_the_browser(run, status, reason, stopped):
    res, browser, left = run(_reply(status, reason, click=True), _reply(text="Done."))
    assert browser.ran == []
    assert (res.final, res.stopped, res.steps) == (None, stopped, 0)
    assert len(left) == 1  # the run ended: no second model call


def test_a_cut_off_answer_is_not_reported_as_the_answer(run):
    res, _, _ = run(_reply("incomplete", "max_output_tokens", text="The claim was den"))
    assert res.final is None
    assert res.stopped == "reply not finished: incomplete (max_output_tokens)"


def test_an_unfinished_reply_later_in_the_run_keeps_the_steps_so_far(run):
    res, browser, _ = run(_reply(click=True), _reply("incomplete", "content_filter", click=True))
    assert browser.ran == ["click"]
    assert res.steps == 1
    assert res.stopped == "reply not finished: incomplete (content_filter)"
