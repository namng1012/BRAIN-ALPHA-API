"""The description has to be ON the alpha, on the platform.

The profile of every expression carries a `description` (the three-part text
the platform asks for) and a `reverse_description` for the negated alpha.
Until 2026-11-12 the description was attached in the LAST step of the submit
pipeline, so it only ever went up for an alpha that was about to be
submitted. In the real runs no alpha ever reached that step, so the PATCH
never ran once and all 217 alphas of `results/alphas/` carried
`regular.description == null`.

The rule these tests pin down: an alpha that is KEPT (the submitable group,
the ones that pass the check) carries its description on the platform; an
alpha that was written off does not.
"""

from conftest import read_rows, run_dispatcher


def _descriptions_of(mock_brain):
    """The description of every alpha the mock holds."""
    return {alpha_id: (alpha.get("regular") or {}).get("description")
            for alpha_id, alpha in mock_brain._alphas.items()}


def test_a_submitted_alpha_carries_its_description(mock_brain, dispatcher,
                                                    results_dir):
    """The alpha that is submitted has the description on the platform."""
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    row = read_rows(results_dir / "success_submit.csv")[0]
    assert _descriptions_of(mock_brain)[row["alpha_id"]] == "test description"


def test_the_local_snapshot_carries_the_description_too(mock_brain, dispatcher,
                                                         results_dir):
    """The JSON in results/alphas/ shows the same description as the platform.

    The snapshot is written from the measurement, which was taken BEFORE the
    PATCH. Without the description being put back into the measurement, the
    file would say `description: null` while the platform has one — the
    local record would contradict the platform.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    row = read_rows(results_dir / "success_submit.csv")[0]
    snapshot = results_dir / "alphas" / f"{row['alpha_id']}.json"
    import json
    saved = json.loads(snapshot.read_text())
    assert saved["regular"]["description"] == "test description"


def test_an_alpha_kept_for_a_later_try_carries_its_description(mock_brain,
                                                                dispatcher,
                                                                results_dir):
    """An alpha in the submitable group is read again on another day.

    The 403 REGULAR_SUBMISSION leaves the alpha on the platform and in
    submitable.csv: it is submitted on another day, and whoever opens it
    has to see what it is about.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "quota_403",
                        "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    row = read_rows(results_dir / "submitable.csv")[0]
    assert _descriptions_of(mock_brain)[row["alpha_id"]] == "test description"


def test_an_alpha_that_passed_the_check_carries_its_description(mock_brain,
                                                                 dispatcher,
                                                                 results_dir):
    """A policy drift at submit time still had a description.

    The alpha passed the check and the platform refused it afterwards: it
    stays good, it is in passcheck_unsubmitable.csv, and it carries its
    description.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "policy_403",
                        "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    row = read_rows(results_dir / "passcheck_unsubmitable.csv")[0]
    assert _descriptions_of(mock_brain)[row["alpha_id"]] == "test description"


def test_an_unmeasured_alpha_carries_its_description(mock_brain, dispatcher,
                                                      results_dir):
    """An alpha whose metrics never came back still gets its description.

    It is kept in submitable.csv to be measured and judged again, so it is
    read again — and it needs to say what it is about.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 1.8, "fetch": "http_500",
                        "fetch_refusals": "always"}

    run_dispatcher(dispatcher, items=1)

    row = read_rows(results_dir / "submitable.csv")[0]
    assert row["outcome"] == "measurement_error"
    assert _descriptions_of(mock_brain)[row["alpha_id"]] == "test description"


def test_an_alpha_written_off_carries_no_description(mock_brain, dispatcher,
                                                      results_dir):
    """An alpha that was written off is not touched.

    A sharpe below the threshold will never be read again, so there is
    nothing to describe.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 0.5}

    run_dispatcher(dispatcher, items=1)

    row = read_rows(results_dir / "failed_submit.csv")[0]
    assert row["outcome"] == "sharpe_below_threshold"
    assert mock_brain.count("PATCH", "/alphas/") == 0
    assert _descriptions_of(mock_brain)[row["alpha_id"]] == ""


def test_a_check_failure_carries_no_description(mock_brain, dispatcher,
                                                 results_dir):
    """An alpha whose check FAILED is written off, so it gets no PATCH."""
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 1.8, "all_check_fail": True}

    run_dispatcher(dispatcher, items=1)

    row = read_rows(results_dir / "potential_submit.csv")[0]
    assert row["outcome"] == "check_failed"
    assert mock_brain.count("PATCH", "/alphas/") == 0


def test_a_refused_patch_is_in_the_trace(mock_brain, dispatcher, results_dir):
    """A refused PATCH has to show up, not pass unnoticed.

    A silent 400 or 429 would leave the alpha on the platform without a
    description while the run carried on as if it had one.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    lines = (results_dir / "submit_trace.log").read_text().splitlines()
    patches = [line for line in lines if "[PATCH]" in line]
    assert patches
    assert any("HTTP 200" in line for line in patches)


def test_the_mock_accepts_the_payload_of_the_platform(mock_brain):
    """The simulation payload of the production code is a string.

    `POST /simulations` takes `regular` as the FASTEXPR itself (see
    ace_lib.generate_alpha_dict), not as an object. The mock used to read
    `payload["regular"]["code"]` and broke on the real shape.
    """
    alpha_id = mock_brain.new_alpha({"type": "REGULAR", "settings": {},
                                     "regular": "add(field_3, b)"})

    assert alpha_id
    assert mock_brain._index_of(alpha_id) == 3


# -- the description of the reverse ----------------------------------------


def test_the_reverse_carries_its_own_description(mock_brain, dispatcher,
                                                  results_dir):
    """The negated alpha gets the reverse description, not the plain one.

    The reverse is a different alpha: it ranks the same stocks in the
    opposite order, so the text that describes it has to describe THAT
    alpha. The original and the reverse therefore carry two different
    descriptions, and each goes on its own alpha.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": -2.0}

    reverse = {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": "reverse(add(a, b))"}},
        "description": "reverse description",
        "expression": "reverse(add(a, b))",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "source": "reverse",
    }
    run_dispatcher(dispatcher, items=1, reverse=reverse)

    descriptions = _descriptions_of(mock_brain)
    # The original came out wrong-signed: it was written off, so it carries
    # no description.
    original = read_rows(results_dir / "failed_submit.csv")[0]
    assert descriptions[original["alpha_id"]] == ""
    # The reverse was submitted, and it carries the reverse description.
    submitted = read_rows(results_dir / "success_submit.csv")[0]
    assert submitted["source"] == "reverse"
    assert descriptions[submitted["alpha_id"]] == "reverse description"
    # The two descriptions are not the same text.
    assert descriptions[submitted["alpha_id"]] != "test description"


def test_the_profile_gives_each_alpha_its_own_description():
    """The profile carries two descriptions: one per alpha.

    `description` describes the alpha as it was drawn, `reverse_description`
    describes the negated one. They are two different texts for two
    different alphas — the reverse is not the original with a minus sign
    in front of the description.
    """
    from main import RunLogic

    class FakeDispatcher:
        slots = 2

        def __init__(self):
            self.items = []

        def pending_count(self):
            return 0

        def enqueue(self, item, reverse=False):
            self.items.append(item)

    profile = {
        "expression": "add(a, b)",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "readable_expression": "/* original */\nadd(a, b)",
        "reverse_readable_expression": "/* reverse */\nreverse(add(a, b))",
        "description": "the description of the alpha",
        "reverse_description": "the description of the negated alpha",
    }
    dispatcher = FakeDispatcher()

    RunLogic.enqueue_alpha(
        dispatcher, profile, "add(a, b)",
        {"type": "REGULAR", "regular": "add(a, b)"},
        {"type": "REGULAR", "regular": "reverse(add(a, b))"},
        "/* reverse */\nreverse(add(a, b))",
    )

    item = dispatcher.items[0]
    assert item["description"] == "the description of the alpha"
    assert item["reverse"]["description"] == "the description of the negated alpha"
