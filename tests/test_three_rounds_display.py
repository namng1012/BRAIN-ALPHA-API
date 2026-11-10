"""Three rounds, and the reverse readable form shows up in round two.

The run the user asked to be verified:

- round 1 produces one alpha with a sharpe below -1.25;
- that alpha's reverse is put on the priority queue;
- round 2 starts, the reverse is taken first, and its readable form is
  printed.

The bar is the real one, so the assertion is on what a terminal would
show: the reverse form has to appear, after the original one, and inside
the bar's own stream.
"""
from Functions.display.display import display_lines
from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher

import contextlib
import io
import threading

import requests
from tqdm import tqdm

from conftest import FakeLogin, read_rows


class _SharedStream(io.StringIO):
    """One stream for stdout and stderr, so the order is what a terminal shows."""


def profile(index, readable, reverse_readable):
    """An alpha profile as the worker produces it."""
    return {
        "expression": f"add(field_{index}, b)",
        "operator_count": 3,
        "readable_expression": readable,
        "reverse_readable_expression": reverse_readable,
        "description": "description",
        "reverse_description": "reverse description",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
    }


def enqueue(dispatcher, item, reverse=False):
    dispatcher.enqueue(item, reverse=reverse)


def run_three_rounds(mock_brain, results_dir, rounds=3):
    """Three rounds of generation + simulation, with the bar alive.

    Round 1 hands the dispatcher an alpha whose sharpe is below -1.25, so
    its reverse lands on the priority queue. Round 2 and 3 hand over
    ordinary alphas. The bar stays open for the whole thing, exactly like
    main() does.
    """
    mock_brain.plan = {
        "simulate": "ok",
        "check": "pass",
        "submit": "ok",
        "sharpe": 1.8,
        # The first alpha comes out with the wrong sign.
        "sharpe_by_index": {1: -2.0},
    }

    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1)

    out = _SharedStream()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        with tqdm(total=rounds, desc="Generating", unit="alpha",
                  mininterval=0, maxinterval=0) as pbar:
            dispatcher.pbar = pbar

            stop_event = threading.Event()
            thread = threading.Thread(target=dispatcher.run,
                                      args=(stop_event,), daemon=True)
            thread.start()

            for round_no in range(1, rounds + 1):
                pbar.update(1)
                pbar.set_description(f"Generating [Round {round_no}/{rounds}]")

                p = profile(
                    round_no,
                    f"/* ORIGINAL round {round_no} */\nadd(a, b)",
                    f"/* REVERSE of round {round_no} */\nreverse(add(a, b))",
                )
                for line in display_lines(
                    round_no, 2, p, p["expression"], True, online=True
                ):
                    pbar.write(line)

                enqueue(dispatcher, {
                    "payload": {"type": "REGULAR", "settings": {},
                                "regular": {"code": f"add(field_{round_no}, b)"}},
                    "description": "description",
                    "expression": p["expression"],
                    "scope": p["scope"],
                    "source": "original",
                    "reverse": {
                        "payload": {"type": "REGULAR", "settings": {},
                                    "regular": {"code": f"reverse(add(field_{round_no}, b))"}},
                        "description": "reverse description",
                        "expression": f"reverse({p['expression']})",
                        "readable": p["reverse_readable_expression"],
                        "scope": p["scope"],
                        "source": "reverse",
                    },
                })

                # Let the slot work on this round before the next one starts.
                dispatcher.drain(timeout=30)

            dispatcher.drain(timeout=30)
            stop_event.set()
            thread.join(timeout=30)

    return out.getvalue()


# -- the display ------------------------------------------------------------


def test_round_one_shows_the_original_readable_form(mock_brain, results_dir):
    """Round 1 shows the readable form of the alpha it just generated."""
    text = run_three_rounds(mock_brain, results_dir)

    assert "readable: /* ORIGINAL round 1 */" in text


def test_round_one_does_not_show_the_reverse_yet(mock_brain, results_dir):
    """Round 1 does NOT show the reverse.

    The reverse of round 1 does not exist yet: it is only born when round
    1 comes out with the wrong sign, which happens during the simulation,
    not during the generation.
    """
    text = run_three_rounds(mock_brain, results_dir)

    # The reverse of round 1 is printed by the dispatcher, not by the
    # generation loop. What must not happen is the generation loop showing
    # it — so the readable form of round 1 is the one on screen.
    assert "readable: /* REVERSE of round 1 */" not in text


def test_the_reverse_is_shown_when_it_leaves_the_priority_queue(
    mock_brain, results_dir
):
    """The reverse of round 1 is printed, and it is printed by the bar."""
    text = run_three_rounds(mock_brain, results_dir)

    assert "[PRIORITY] reverse:" in text, (
        "the reverse never reached the terminal — the whole chain "
        "simulation → priority queue → display is broken"
    )
    assert "REVERSE of round 1" in text


def test_the_reverse_is_shown_after_the_original(mock_brain, results_dir):
    """The original form comes first, the reverse form second."""
    text = run_three_rounds(mock_brain, results_dir)

    original_at = text.index("readable: /* ORIGINAL round 1 */")
    reverse_at = text.index("[PRIORITY] reverse:")
    assert original_at < reverse_at


def test_the_reverse_is_shown_inside_the_bar_stream(mock_brain, results_dir):
    """The reverse line shares the stream with the bar, not stdout alone."""
    text = run_three_rounds(mock_brain, results_dir)

    # The bar is drawn in the same stream, so a chunk that holds the
    # reverse line also holds a bar drawing.
    chunks = [c for c in text.split("\n") if c.strip()]
    reverse_chunks = [c for c in chunks if "[PRIORITY] reverse:" in c]
    assert reverse_chunks
    for chunk in reverse_chunks:
        assert "Generating" in chunk, (
            f"the reverse line was not written through the bar: {chunk!r}"
        )


# -- the pipeline behind it -------------------------------------------------


def test_the_wrong_signed_alpha_is_written_off(mock_brain, results_dir):
    """Round 1's alpha is recorded as wrong-signed, not as submitted."""
    run_three_rounds(mock_brain, results_dir)

    rows = read_rows(results_dir / "failed_submit.csv")
    assert any(r["outcome"] == "sharpe_negative" for r in rows)


def test_the_reverse_is_simulated_too(mock_brain, results_dir):
    """The reverse of round 1 was simulated: it has its own row.

    The mock negates the sharpe of a `reverse(...)` payload, so the reverse
    of the -2.0 alpha comes out at +2.0 and is a candidate for submission.
    """
    run_three_rounds(mock_brain, results_dir)

    submitted = read_rows(results_dir / "success_submit.csv")
    assert len(submitted) >= 1
    # The reverse is submitted, the original is not.
    assert any("reverse" in r["expression"] for r in submitted)
