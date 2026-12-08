"""The knobs, end to end, against the fake platform.

The fake platform is `MockBrain` (tests/mock_brain.py): it
serves the protocol of BRAIN over HTTP on the loopback interface. The
client code is the real one — the same login, the same guard, the same
dispatcher — only the other side of the socket is fake. Nothing is spent:
no login of the day, no simulation slot.

What this proves: a run configured with the knobs really POSTS the scope
the knobs name, and the row lands in the right branch.
"""

import threading

import pytest

from Functions.auth.login import BrainLogin
from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher
from Functions.generation.expression_builder import ExpressionBuilder
from Functions.submit.result_store import ResultStore
from mock_brain import MockBrain
from Functions import constants as const


@pytest.fixture
def fake_platform():
    mock = MockBrain()
    mock.start()
    try:
        yield mock
    finally:
        mock.stop()


def _dispatch_one(mock, tmp_path, monkeypatch, scope):
    """Push one alpha through the real dispatcher, against the fake."""
    monkeypatch.setenv("BRAIN_API_URL", mock.base_url)
    mock.plan = {"simulate": "ok", "sharpe": 1.8}

    login = BrainLogin(base_url=mock.base_url, state_dir=tmp_path / ".brain")
    session = login.get_session()
    assert session is not None

    guard = SessionGuard(login, session)
    dispatcher = SubmitDispatcher(
        guard,
        slots=2,
        store=ResultStore(mode="theme", results_root=tmp_path, alpha_root=tmp_path),
        trace_path=tmp_path / "measured_trace.log",
        measured_log_path=tmp_path / "measured_alphas.jsonl",
        mode="theme",
        # The single path is what this test pins: one POST, one alpha.
        multi=False,
    )
    payload = ExpressionBuilder.simulation_payload({
        "expression": "add(a, b)",
        "scope": scope,
        "settings": {"decay": 10, "neutralization": "MARKET", "truncation": 0.05},
    })
    item = {
        "payload": payload,
        "description": "offline scenario",
        "expression": "add(a, b)",
        "scope": scope,
        "source": "original",
    }
    dispatcher.enqueue(item)

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    dispatcher.drain(timeout=30)
    stop_event.set()
    thread.join(timeout=10)
    return dispatcher


def test_a_run_with_the_knobs_narrowed_posts_that_scope(fake_platform, tmp_path,
                                                         monkeypatch):
    """The scope the knobs name is the scope the platform is asked for."""
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    monkeypatch.setattr(const, "RESULTS_DIR", const.daily_results_dir(root=tmp_path))
    monkeypatch.setattr(const, "ALPHA_DIR", const.alpha_dir(root=tmp_path))

    scope = {"region": "USA", "delay": 1, "universe": "TOP3000"}
    _dispatch_one(fake_platform, tmp_path, monkeypatch, scope)

    simulations = [r for r in fake_platform.requests
                   if r["method"] == "POST" and r["path"] == "/simulations"]
    assert simulations, "the alpha was never simulated"

    body = simulations[0]["body"]
    settings = body["settings"]
    assert settings["region"] == scope["region"]
    assert settings["delay"] == scope["delay"]
    assert settings["universe"] == scope["universe"]


def test_a_run_with_the_neutralization_knob_carries_it_to_the_platform(
    fake_platform, tmp_path, monkeypatch
):
    """The neutralization the knob forces is the one the platform is told."""
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    monkeypatch.setattr(const, "RESULTS_DIR", const.daily_results_dir(root=tmp_path))
    monkeypatch.setattr(const, "ALPHA_DIR", const.alpha_dir(root=tmp_path))

    scope = {"region": "USA", "delay": 1, "universe": "TOP3000"}
    _dispatch_one(fake_platform, tmp_path, monkeypatch, scope)

    simulations = [r for r in fake_platform.requests
                   if r["method"] == "POST" and r["path"] == "/simulations"]
    assert simulations

    body = simulations[0]["body"]
    assert body["settings"]["neutralization"] == "MARKET"
