"""The multi-simulation path of the modes `theme` and `regular`.

A multi mode posts its alphas in BATCHES: one POST /simulations with a
LIST of payloads, which the platform runs as one simulation with a list of
children. The rules these tests pin are the ones that are easy to get
wrong:

- a batch LOCKS the region and the delay of its alphas — every alpha of a
  batch shares them, so a run over `REGION = USA, EUR` never mixes them;
- a 429 of the POST puts the WHOLE batch back on the queue;
- a child that dies does not take its siblings' rows with it;
- the alphas that wait in a partial buffer are not lost at the end of the
  run;
- `theme-regular` posts exactly like `theme` (same batch, same caps), and
  `regular` posts 4 x 4 with one batch per (region, delay) pair.
"""

import threading
import time

import requests
from conftest import FakeLogin, all_rows, branch_rows

from Functions import constants as const
from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher
from Functions.submit.result_store import ResultStore


def _dispatcher(mock_brain, results_dir, mode="theme", slots=3):
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    return SubmitDispatcher(
        guard,
        slots=slots,
        store=ResultStore(mode=mode, results_root=results_dir,
                          alpha_root=results_dir),
        trace_path=results_dir / "measured_trace.log",
        measured_log_path=results_dir / "measured_alphas.jsonl",
        mode=mode,
    )


def _item(index, region="USA", delay=1, universe="TOP3000"):
    return {
        "payload": {"type": "REGULAR",
                    "settings": {"region": region, "delay": delay,
                                 "universe": universe},
                    "regular": {"code": f"add(field_{index}, b)"}},
        "description": f"alpha {index}",
        "expression": f"add(field_{index}, b)",
        "scope": {"region": region, "delay": delay, "universe": universe},
        "source": "original",
    }


def _run(dispatcher, items, timeout=60):
    for item in items:
        dispatcher.enqueue(item)
    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    dispatcher.close_input()
    drained = dispatcher.drain(timeout=timeout)
    stop_event.set()
    thread.join(timeout=timeout)
    return drained


# -- 1. The grouping -------------------------------------------------------

def test_the_alphas_of_one_batch_share_the_region_and_the_delay(mock_brain,
                                                                   results_dir):
    """Every POSTed list carries one region and one delay.

    The platform locks those two settings of a batch, so a batch that mixed
    them would be refused. A run over two regions and two delays therefore
    makes FOUR batches, never one mixed one.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}
    dispatcher = _dispatcher(mock_brain, results_dir)

    items = []
    for region in ("USA", "EUR"):
        for delay in (0, 1):
            for i in range(4):
                items.append(_item(i, region=region, delay=delay))

    _run(dispatcher, items)

    lists = [r["body"] for r in mock_brain.requests
             if r["method"] == "POST" and r["path"] == "/simulations"]
    assert lists, "no batch was posted"
    for payload in lists:
        assert isinstance(payload, list), "the multi path posts a LIST"
        regions = {p["settings"]["region"] for p in payload}
        delays = {p["settings"]["delay"] for p in payload}
        assert len(regions) == 1, f"a batch mixed two regions: {regions}"
        assert len(delays) == 1, f"a batch mixed two delays: {delays}"


def test_the_batch_size_is_ten_outside_glb_and_four_in_glb(mock_brain, results_dir):
    """A batch of a normal region carries 10 alphas; a batch of GLB carries 4."""
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}

    dispatcher = _dispatcher(mock_brain, results_dir)
    _run(dispatcher, [_item(i, region="USA") for i in range(10)])
    lists = [r["body"] for r in mock_brain.requests
             if r["method"] == "POST" and r["path"] == "/simulations"]
    assert len(lists) == 1
    assert len(lists[0]) == 10

    mock_brain.requests.clear()
    dispatcher = _dispatcher(mock_brain, results_dir)
    _run(dispatcher, [_item(i, region="GLB") for i in range(4)])
    lists = [r["body"] for r in mock_brain.requests
             if r["method"] == "POST" and r["path"] == "/simulations"]
    assert len(lists) == 1
    assert len(lists[0]) == 4


def test_a_batch_never_carries_more_than_the_platform_allows(mock_brain, results_dir):
    """The batch of a region never holds more than its size."""
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}
    dispatcher = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(i, region="USA") for i in range(25)])

    lists = [r["body"] for r in mock_brain.requests
             if r["method"] == "POST" and r["path"] == "/simulations"]
    assert lists
    assert all(len(payload) <= const.multi_batch_size("USA") for payload in lists)


def test_every_alpha_of_the_run_gets_exactly_one_row(mock_brain, results_dir):
    """Twenty alphas over two regions: twenty rows, no alpha twice."""
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}
    dispatcher = _dispatcher(mock_brain, results_dir)

    items = ([_item(i, region="USA") for i in range(10)]
             + [_item(i + 100, region="EUR") for i in range(10)])
    _run(dispatcher, items)

    rows = all_rows(results_dir)
    assert len(rows) == 20
    expressions = [r["expression"] for r in rows]
    assert len(set(expressions)) == 20, "an alpha was written twice"
    assert all(r["outcome"] == "potential" for r in rows)


# -- 2. The 429 -------------------------------------------------------------

def test_a_throttled_batch_goes_back_to_the_queue_as_a_unit(mock_brain, results_dir):
    """The platform refuses the LIST, so the whole list goes back.

    The refusal is about the batch, not about one of its alphas: a batch
    that was posted again one alpha at a time would break the lock of the
    batch and create alphas outside it.
    """
    mock_brain.plan = {"simulate": "http_429_concurrent"}
    dispatcher = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(i, region="USA") for i in range(10)], timeout=30)

    # The batch was posted three times (the requeue limit) and then given up.
    lists = [r["body"] for r in mock_brain.requests
             if r["method"] == "POST" and r["path"] == "/simulations"]
    assert len(lists) == const.SUBMIT_THROTTLE_MAX_REQUEUE + 1
    # Every POST carried the WHOLE batch.
    assert all(len(payload) == 10 for payload in lists)
    # Every alpha of the batch got its row saying why.
    rows = all_rows(results_dir)
    assert len(rows) == 10
    assert all("429" in r["reason"] for r in rows)


def test_a_throttled_batch_is_posted_again_after_a_refusal(mock_brain, results_dir):
    """A platform that refuses once lets the batch through the second time."""
    calls = {"n": 0}
    original = mock_brain.plan.get

    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}

    def plan_refusal():
        # The first POST is refused, the rest go through.
        calls["n"] += 1
        return {"simulate": "http_429_concurrent"} if calls["n"] == 1 else {}

    mock_brain.plan = plan_refusal()

    # The mock reads `mock.plan.get(...)`, so the plan has to be a dict-like
    # object with a `get`. A tiny shim does it.
    class _Plan(dict):
        def get(self, key, default=None):
            if key == "simulate":
                calls["n"] += 1
                return "http_429_concurrent" if calls["n"] == 1 else "ok"
            return dict.get(self, key, default)

    mock_brain.plan = _Plan({"simulate": "ok", "sharpe": 1.8})
    dispatcher = _dispatcher(mock_brain, results_dir)
    _run(dispatcher, [_item(i, region="USA") for i in range(10)], timeout=30)

    rows = all_rows(results_dir)
    assert len(rows) == 10
    assert all(r["outcome"] == "potential" for r in rows)
    assert original is not None


# -- 3. The child that dies --------------------------------------------------

def test_a_child_that_dies_does_not_take_its_siblings_with_it(mock_brain, results_dir):
    """The platform cancels the other children of a batch when one dies.

    The client accepts that: the children are polled one by one, the ones
    that produced an alpha are measured, and the one that died gets its own
    row. The failed child is NOT posted again — a new POST of that payload
    would create an alpha outside the batch.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "multi_child_error": 2}
    dispatcher = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(i, region="USA") for i in range(4)])

    rows = all_rows(results_dir)
    # Four alphas, four rows: the dead one is a row of its own.
    assert len(rows) == 4
    failures = [r for r in rows if r["outcome"] != "potential"]
    assert len(failures) == 1
    assert failures[0]["alpha_id"] == ""
    # The batch was posted exactly once: the dead child was not rescued.
    lists = [r["body"] for r in mock_brain.requests
             if r["method"] == "POST" and r["path"] == "/simulations"]
    assert len(lists) == 1


def test_the_alive_children_of_a_dead_batch_are_still_measured(mock_brain, results_dir):
    """The siblings of a dead child keep their alpha ids and their numbers."""
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "multi_child_error": 2}
    dispatcher = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(i, region="USA") for i in range(4)])

    potential = branch_rows(results_dir, "theme_potential")
    assert len(potential) == 3
    assert all(r["alpha_id"] for r in potential)
    assert all(r["sharpe"] == "1.8" for r in potential)


# -- 4. The buffers ---------------------------------------------------------

def test_the_alphas_of_a_partial_buffer_are_not_lost(mock_brain, results_dir):
    """The run seals the buffers before it ends.

    A run of five alphas over one region leaves a buffer of five — never a
    full batch of ten. Without the seal those five alphas would never be
    simulated.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}
    dispatcher = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(i, region="USA") for i in range(5)])

    rows = all_rows(results_dir)
    assert len(rows) == 5
    assert all(r["outcome"] == "potential" for r in rows)


def test_a_lone_alpha_is_posted_as_a_single_simulation(mock_brain, results_dir):
    """The platform refuses a batch of one alpha, so it is posted alone."""
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}
    dispatcher = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(0, region="USA")])

    bodies = [r["body"] for r in mock_brain.requests
              if r["method"] == "POST" and r["path"] == "/simulations"]
    assert len(bodies) == 1
    assert not isinstance(bodies[0], list), "a batch of one alpha is refused"
    assert len(all_rows(results_dir)) == 1


# -- 4b. The concurrency of the batches --------------------------------------

def _peak_batches_by_pair(dispatcher, pairs):
    """The highest number of batches that ran at the same time, per pair.

    The dispatcher keeps the count of the batches that are running of each
    (region, delay) pair — that IS the cap of the pair. The test watches it
    and keeps the highest number it ever saw.
    """
    peak = {pair: 0 for pair in pairs}
    stop = threading.Event()

    def watch():
        while not stop.is_set():
            with dispatcher._lock:
                for pair in pairs:
                    running = dispatcher._running_by_pair.get(pair, 0)
                    if running > peak[pair]:
                        peak[pair] = running
            time.sleep(0.005)

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    return peak, stop


def test_a_region_never_runs_more_than_five_batches_at_once(mock_brain,
                                                              results_dir):
    """A normal region runs 5 batches at the same time — never a sixth."""
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "response_delay": {"0": 0.4, "1": 0.4, "2": 0.4}}
    dispatcher = _dispatcher(mock_brain, results_dir, slots=8)

    peak, stop = _peak_batches_by_pair(dispatcher, [("USA", 1)])
    items = [_item(i, region="USA") for i in range(60)]
    _run(dispatcher, items)
    stop.set()

    assert peak[("USA", 1)] > 1, "the batches did not run at the same time"
    assert peak[("USA", 1)] <= const.multi_concurrent_batches("USA") == 5


def test_glb_never_runs_more_than_four_batches_at_once(mock_brain, results_dir):
    """GLB runs 4 batches at the same time — never a fifth."""
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "response_delay": {"0": 0.4, "1": 0.4, "2": 0.4}}
    dispatcher = _dispatcher(mock_brain, results_dir, slots=8)

    peak, stop = _peak_batches_by_pair(dispatcher, [("GLB", 1)])
    items = [_item(i, region="GLB") for i in range(24)]
    _run(dispatcher, items)
    stop.set()

    assert peak[("GLB", 1)] > 1, "the batches did not run at the same time"
    assert peak[("GLB", 1)] <= const.multi_concurrent_batches("GLB") == 4


def test_the_run_never_holds_more_batches_than_the_platform_has_slots(mock_brain,
                                                                         results_dir):
    """The global ceiling holds: the batches running at one instant never
    go over the ceiling asked for (here 4 threads / 4 platform slots).
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "response_delay": {"0": 0.4, "1": 0.4, "2": 0.4}}
    dispatcher = _dispatcher(mock_brain, results_dir, slots=4)

    peak = [0]
    stop = threading.Event()

    def watch():
        while not stop.is_set():
            with dispatcher._lock:
                total = sum(dispatcher._running_by_pair.values())
                if total > peak[0]:
                    peak[0] = total
            time.sleep(0.005)

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    items = ([_item(i, region="USA") for i in range(60)]
             + [_item(i + 100, region="EUR") for i in range(60)])
    _run(dispatcher, items)
    stop.set()

    assert peak[0] > 1, "the batches did not run at the same time"
    assert peak[0] <= 4, "the run went over the ceiling"


# -- 5. The modes that do not change ----------------------------------------

def test_regular_posts_its_alphas_in_batches_of_four(mock_brain, results_dir):
    """`regular` posts 4 alphas per batch, whatever the region.

    The bucket is sealed into batches of `multi_batch_size`: a full buffer of
    8 makes two batches of 4, for USA as for GLB.
    """
    dispatcher = _dispatcher(mock_brain, results_dir, mode="regular")
    for region in ("USA", "GLB"):
        dispatcher._buckets = {
            (region, 1): [_item(i, region=region) for i in range(8)]}
        dispatcher._ready_batches = []
        dispatcher._seal_full_buckets()
        sizes = [len(batch["items"]) for batch in dispatcher._ready_batches]
        assert sizes == [4, 4], (region, sizes)


def test_regular_never_posts_a_batch_of_more_than_four(mock_brain, results_dir):
    """In a whole run, every list body carries at most 4 alphas."""
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}
    dispatcher = _dispatcher(mock_brain, results_dir, mode="regular")

    _run(dispatcher, [_item(i, region="USA") for i in range(40)])

    bodies = [r["body"] for r in mock_brain.requests
              if r["method"] == "POST" and r["path"] == "/simulations"]
    assert all(len(body) <= 4 for body in bodies if isinstance(body, list))
    assert len(all_rows(results_dir)) == 40


def test_regular_picks_a_free_pair_before_a_busy_one(mock_brain, results_dir):
    """The picker takes a batch of a pair that runs nothing, when one exists."""
    dispatcher = _dispatcher(mock_brain, results_dir, slots=8, mode="regular")
    dispatcher._ready_batches = [
        dispatcher._make_batch(("USA", 1), [_item(0, region="USA")]),
        dispatcher._make_batch(("EUR", 1), [_item(1, region="EUR")]),
    ]
    dispatcher._running_by_pair = {("USA", 1): 1}

    for _ in range(5):
        dispatcher._ready_batches = [
            dispatcher._make_batch(("USA", 1), [_item(0, region="USA")]),
            dispatcher._make_batch(("EUR", 1), [_item(1, region="EUR")]),
        ]
        batch = dispatcher._pick_batch()
        assert dispatcher._batch_key(batch) == ("EUR", 1)


def test_regular_waits_when_every_pair_is_busy(mock_brain, results_dir):
    """Every pair at its cap: the picker returns None, never a duplicate."""
    dispatcher = _dispatcher(mock_brain, results_dir, slots=8, mode="regular")
    dispatcher._ready_batches = [
        dispatcher._make_batch(("USA", 1), [_item(0, region="USA")]),
        dispatcher._make_batch(("EUR", 1), [_item(1, region="EUR")]),
    ]
    dispatcher._running_by_pair = {("USA", 1): 1, ("EUR", 1): 1}

    assert dispatcher._pick_batch() is None
    assert len(dispatcher._ready_batches) == 2


def test_regular_does_not_post_past_its_cap_of_four(mock_brain, results_dir):
    """Four batches already running: the picker returns None."""
    dispatcher = _dispatcher(mock_brain, results_dir, slots=8, mode="regular")
    dispatcher._running_by_pair = {("USA", 1): 1, ("EUR", 1): 1,
                                   ("ASI", 1): 1, ("CHN", 1): 1}
    dispatcher._ready_batches = [
        dispatcher._make_batch(("AMR", 1), [_item(0, region="AMR")])]

    assert dispatcher._pick_batch() is None
    assert len(dispatcher._ready_batches) == 1


def test_regular_runs_at_most_four_batches_at_once(mock_brain, results_dir):
    """`regular` holds at most 4 batches of the platform."""
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "response_delay": {"0": 0.4, "1": 0.4, "2": 0.4}}
    dispatcher = _dispatcher(mock_brain, results_dir, slots=8, mode="regular")

    pairs = [("USA", 1), ("EUR", 1), ("ASI", 1), ("CHN", 1)]
    peak, stop = _peak_batches_by_pair(dispatcher, pairs)
    items = []
    for index, (region, _) in enumerate(pairs):
        items.extend(_item(index * 100 + i, region=region) for i in range(8))
    _run(dispatcher, items)
    stop.set()

    total_peak = sum(peak.values())
    assert total_peak > 1, "the batches did not run at the same time"
    assert total_peak <= const.REGULAR_CONCURRENT_BATCHES == 4


def test_regular_spreads_batches_over_distinct_pairs(mock_brain, results_dir):
    """With more pairs than the cap, every running batch is on its own pair.

    The duplicate of a pair is the fallback for a run whose every pair is
    busy (see `_pick_batch`); a run with plenty of pairs never needs it.
    """
    dispatcher = _dispatcher(mock_brain, results_dir, slots=8, mode="regular")
    pairs = [("USA", 1), ("EUR", 1), ("ASI", 1), ("CHN", 1),
             ("AMR", 1), ("JPN", 1), ("KOR", 1), ("TWN", 1)]
    dispatcher._ready_batches = [
        dispatcher._make_batch(pair, [_item(index, region=pair[0])])
        for index, pair in enumerate(pairs)]

    for _ in range(4):
        batch = dispatcher._pick_batch()
        key = dispatcher._batch_key(batch)
        dispatcher._running_by_pair[key] = (
            dispatcher._running_by_pair.get(key, 0) + 1)

    assert sorted(dispatcher._running_by_pair.values()) == [1, 1, 1, 1]


def test_the_theme_regular_mode_posts_the_same_way_as_theme(mock_brain,
                                                            results_dir):
    """`theme-regular` posts its alphas in batches, exactly like `theme`.

    The two modes differ in how an alpha is judged, not in how it is sent.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}

    bodies = {}
    for mode in ("theme", "theme-regular"):
        mock_brain.requests.clear()
        dispatcher = _dispatcher(mock_brain, results_dir, mode=mode)
        _run(dispatcher, [_item(i, region="USA") for i in range(10)])
        bodies[mode] = [len(r["body"]) for r in mock_brain.requests
                        if r["method"] == "POST" and r["path"] == "/simulations"
                        and isinstance(r["body"], list)]

    assert bodies["theme"] == [10]
    assert bodies["theme-regular"] == bodies["theme"]


def test_the_theme_regular_mode_keeps_its_own_branch(mock_brain, results_dir):
    """The batch is shared, the branch of the row is not.

    A candidate of `theme-regular` goes to `theme_regular_potential_D{delay}`,
    a candidate of `theme` to `theme_potential`.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8, "check": "pass"}

    dispatcher = _dispatcher(mock_brain, results_dir, mode="theme-regular")
    _run(dispatcher, [_item(i, region="USA") for i in range(4)])

    assert branch_rows(results_dir, "theme_potential") == []
    assert len(branch_rows(results_dir, "theme_regular_potential_D1")) == 4


# -- 6. The alignment of the total ------------------------------------------

def test_the_total_is_raised_to_a_whole_number_of_batches():
    """A total that does not fill whole batches is raised to the next one."""
    # 10 alphas per batch: 45 becomes 50.
    assert const.align_alpha_total(45, ["USA"], 1) == (50, 50)
    # GLB: 4 alphas per batch — 45 becomes 48.
    assert const.align_alpha_total(45, ["GLB"], 1) == (48, 48)
    # USA and GLB together: the total has to work for both — LCM(10, 4) = 20.
    assert const.align_alpha_total(45, ["USA", "GLB"], 1) == (60, 60)
    # Two entries of FIELD_COUNTS: the count per entry has to stay an integer.
    assert const.align_alpha_total(45, ["USA"], 2) == (50, 25)
    # `regular` carries 4 whatever the region: 45 becomes 48, even for USA.
    assert const.align_alpha_total(45, ["USA"], 1, mode="regular") == (48, 48)


def test_the_divisor_is_the_least_common_multiple_of_the_batch_sizes():
    """The number the total has to be divisible by."""
    assert const.multi_batch_divisor(["USA"]) == 10
    assert const.multi_batch_divisor(["GLB"]) == 4
    assert const.multi_batch_divisor(["USA", "EUR", "GLB"]) == 20


def test_the_alignment_leaves_an_aligned_total_alone():
    """A total that already fills whole batches is not touched."""
    assert const.align_alpha_total(40, ["USA"], 1) == (40, 40)
    assert const.align_alpha_total(40, ["GLB"], 1) == (40, 40)


def test_the_run_of_the_theme_mode_aligns_its_total():
    """The run raises the total of the mode `theme` to a whole number of batches."""
    from Functions.trigger.knobs import apply_mode

    config = {"MODE": "theme", "REGION": ["USA"], "FIELD_COUNTS": (2, 3),
              "ALPHA_COUNT": 45}
    apply_mode(config)
    # 2 * 45 = 90 alphas: 90 is a multiple of 10, so it is left alone.
    assert config["ALPHA_COUNT"] == 45

    config = {"MODE": "theme", "REGION": ["USA"], "FIELD_COUNTS": (2, 3),
              "ALPHA_COUNT": 23}
    apply_mode(config)
    # 2 * 23 = 46 alphas: the next multiple of 10 is 50, and 50 / 2 = 25.
    assert config["ALPHA_COUNT"] == 25

    config = {"MODE": "theme", "REGION": ["GLB"], "FIELD_COUNTS": (2, 3),
              "ALPHA_COUNT": 45}
    apply_mode(config)
    # 2 * 45 = 90: the next multiple of 4 that is a multiple of 2 as well
    # is 92, and 92 / 2 = 46.
    assert config["ALPHA_COUNT"] == 46


def test_regular_is_aligned_when_its_total_does_not_fill_a_batch_of_four():
    """`regular` posts 4 alphas per batch: a partial total is raised too.

    The batch size of `regular` does not depend on the region, but a
    partial batch at the end of the run is the same problem as in `theme`:
    the total is raised to the next multiple of 4, and the raise is
    announced through ALPHA_TOTAL_ALIGNED.
    """
    from Functions.trigger.knobs import apply_mode

    # 2 * 45 = 90, and the next multiple of 4 is 92: 92 / 2 = 46.
    config = {"MODE": "regular", "REGION": ["USA"], "FIELD_COUNTS": (2, 3),
              "ALPHA_COUNT": 45}
    apply_mode(config)
    assert config["ALPHA_COUNT"] == 46
    assert config["ALPHA_TOTAL_ALIGNED"] == {
        "requested_total": 90, "aligned_total": 92, "batch_divisor": 4}

    # 2 * 46 = 92 is a multiple of 4: it is left alone.
    config = {"MODE": "regular", "REGION": ["USA"], "FIELD_COUNTS": (2, 3),
              "ALPHA_COUNT": 46}
    apply_mode(config)
    assert config["ALPHA_COUNT"] == 46
    assert "ALPHA_TOTAL_ALIGNED" not in config


def test_theme_regular_is_aligned_exactly_like_theme():
    """Same config, same batch, same aligned total in the two modes."""
    from Functions.trigger.knobs import apply_mode

    cases = [
        {"REGION": ["USA"], "FIELD_COUNTS": (2, 3), "ALPHA_COUNT": 23},
        {"REGION": ["GLB"], "FIELD_COUNTS": (2, 3), "ALPHA_COUNT": 45},
        {"REGION": ["USA", "GLB"], "FIELD_COUNTS": (3, 4, 5), "ALPHA_COUNT": 7},
        {"REGION": [], "FIELD_COUNTS": (2, 3), "ALPHA_COUNT": 45},
    ]
    for case in cases:
        theme = apply_mode({"MODE": "theme", **case})
        theme_regular = apply_mode({"MODE": "theme-regular", **case})
        assert theme_regular["ALPHA_COUNT"] == theme["ALPHA_COUNT"], case
        assert (theme_regular.get("ALPHA_TOTAL_ALIGNED")
                == theme.get("ALPHA_TOTAL_ALIGNED")), case


# -- NUM_BATCH: the concurrency the operator asks for ----------------------

def test_num_batch_is_clamped_to_the_ceiling_of_the_region():
    """A value above the ceiling is lowered, never refused."""
    from Functions.trigger.knobs import apply_mode

    config = apply_mode({"MODE": "theme", "REGION": ["USA"], "SIM_MODE": "multi",
                         "NUM_BATCH": 12})
    assert config["NUM_BATCH"] == 8
    assert config["NUM_BATCH_CLAMPED"] == {"requested": 12, "used": 8}

    config = apply_mode({"MODE": "theme", "REGION": ["GLB"], "SIM_MODE": "multi",
                         "NUM_BATCH": 12})
    assert config["NUM_BATCH"] == 4

    config = apply_mode({"MODE": "theme-regular", "REGION": ["GLB"],
                         "SIM_MODE": "multi", "NUM_BATCH": 6})
    assert config["NUM_BATCH"] == 4
    assert config["NUM_BATCH_CLAMPED"] == {"requested": 6, "used": 4}


def test_num_batch_below_the_ceiling_is_kept():
    from Functions.trigger.knobs import apply_mode

    config = apply_mode({"MODE": const.SPA_MODE, "REGION": ["USA"],
                         "SIM_MODE": "multi", "NUM_BATCH": 3})
    assert config["NUM_BATCH"] == 3
    assert "NUM_BATCH_CLAMPED" not in config


def test_num_batch_is_ignored_by_regular():
    """`regular` keeps its 4 x 4: the knob changes nothing there."""
    from Functions.trigger.knobs import apply_mode

    config = apply_mode({"MODE": "regular", "SIM_MODE": "multi", "NUM_BATCH": 9})
    assert "NUM_BATCH" not in config


def test_num_batch_is_ignored_in_single_mode():
    from Functions.trigger.knobs import apply_mode

    config = apply_mode({"MODE": "theme", "REGION": ["USA"],
                         "SIM_MODE": "single", "NUM_BATCH": 3})
    assert "NUM_BATCH" not in config


def test_num_batch_reaches_the_batch_caps_of_the_dispatcher(mock_brain, results_dir):
    """The knob is what the pair and the group caps read, per region."""
    dispatcher = _dispatcher(mock_brain, results_dir, slots=8)
    dispatcher.num_batch = 2

    assert dispatcher.concurrent_batches_cap("USA") == 2
    assert dispatcher.concurrent_batches_cap("GLB") == 2

    dispatcher.num_batch = 7

    assert dispatcher.concurrent_batches_cap("USA") == 7
    # GLB keeps its own ceiling whatever the knob says.
    assert dispatcher.concurrent_batches_cap("GLB") == 4


def test_a_partial_num_batch_still_runs_the_pair(mock_brain, results_dir):
    """The pair cap follows the knob too, not only the group cap."""
    dispatcher = _dispatcher(mock_brain, results_dir, slots=8)
    dispatcher.num_batch = 1

    assert const.multi_concurrent_batches("USA", "theme", 1) == 1
    assert const.multi_concurrent_batches("GLB", "theme", 9) == 4
