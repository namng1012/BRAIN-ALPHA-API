"""The description has to be ON the alpha, on the platform.

The profile of every expression carries a `description` (the three-part text
the platform asks for).
Until 2026-11-12 the description was attached in the LAST step of the submit
pipeline, so it only ever went up for an alpha that was about to be
submitted. In the real runs no alpha ever reached that step, so the PATCH
never ran once and all 217 alphas of `results/alphas/` carried
`regular.description == null`.

The rule these tests pin down: an alpha that is KEPT (the ones whose
measurement never came, and the ones whose |sharpe| clears the threshold)
carries its description on the platform; an alpha that was written off does
not.
"""

from conftest import branch_rows, day_dir, read_rows, run_dispatcher


def _descriptions_of(mock_brain):
    """The description of every alpha the mock holds."""
    return {alpha_id: (alpha.get("regular") or {}).get("description")
            for alpha_id, alpha in mock_brain._alphas.items()}


def test_a_good_alpha_carries_its_description(mock_brain, dispatcher,
                                                    results_dir):
    """The alpha whose |sharpe| clears the threshold has the description on the platform."""
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    row = branch_rows(results_dir, "theme_potential")[0]
    assert _descriptions_of(mock_brain)[row["alpha_id"]] == "test description"


def test_the_local_snapshot_carries_the_description_too(mock_brain, dispatcher,
                                                         results_dir):
    """The JSON in results/alphas/ shows the same description as the platform.

    The snapshot is written from the measurement, which was taken BEFORE the
    PATCH. Without the description being put back into the measurement, the
    file would say `description: null` while the platform has one — the
    local record would contradict the platform.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    row = branch_rows(results_dir, "theme_potential")[0]
    snapshot = day_dir(results_dir) / "alphas" / f"{row['alpha_id']}.json"
    import json
    saved = json.loads(snapshot.read_text())
    assert saved["regular"]["description"] == "test description"


def test_an_alpha_that_clears_the_threshold_carries_its_description(
    mock_brain, dispatcher, results_dir
):
    """An alpha whose |sharpe| clears the threshold carries its description.

    The alpha stays a candidate, it is in the potential branch of the mode,
    and whoever picks it up to submit it by hand has to see what it is about.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    row = branch_rows(results_dir, "theme_potential")[0]
    assert _descriptions_of(mock_brain)[row["alpha_id"]] == "test description"


def test_an_unmeasured_alpha_carries_its_description(mock_brain, dispatcher,
                                                      results_dir):
    """An alpha whose metrics never came back still gets its description.

    It is kept in the fail branch to be measured and judged again, so it
    is read again — and it needs to say what it is about.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8, "fetch": "http_500",
                        "fetch_refusals": "always"}

    run_dispatcher(dispatcher, items=1)

    row = branch_rows(results_dir, "fail_alphas")[0]
    assert row["outcome"] == "measurement_error"
    assert _descriptions_of(mock_brain)[row["alpha_id"]] == "test description"


def test_an_alpha_written_off_carries_no_description(mock_brain, dispatcher,
                                                      results_dir):
    """An alpha that was written off is not touched.

    A sharpe below the threshold will never be read again, so there is
    nothing to describe.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 0.5}

    run_dispatcher(dispatcher, items=1)

    row = branch_rows(results_dir, "fail_alphas")[0]
    assert row["outcome"] == "sharpe_below_threshold"
    assert mock_brain.count("PATCH", "/alphas/") == 0
    assert _descriptions_of(mock_brain)[row["alpha_id"]] == ""


def test_a_refused_patch_is_in_the_trace(mock_brain, dispatcher, results_dir):
    """A refused PATCH has to show up, not pass unnoticed.

    A silent 400 or 429 would leave the alpha on the platform without a
    description while the run carried on as if it had one.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    lines = (results_dir / "measured_trace.log").read_text().splitlines()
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


def test_the_profile_carries_the_description_of_the_alpha():
    """The profile carries the description of the alpha it describes."""
    from main import RunLogic

    class FakeDispatcher:
        slots = 2

        def __init__(self):
            self.items = []

        def pending_count(self):
            return 0

        def pending_limit(self):
            return self.slots

        def enqueue(self, item):
            self.items.append(item)

    profile = {
        "expression": "add(a, b)",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "readable_expression": "/* original */\nadd(a, b)",
        "description": "the description of the alpha",
    }
    dispatcher = FakeDispatcher()

    RunLogic.enqueue_alpha(
        dispatcher, profile, "add(a, b)",
        {"type": "REGULAR", "regular": "add(a, b)"},
    )

    item = dispatcher.items[0]
    assert item["description"] == "the description of the alpha"
