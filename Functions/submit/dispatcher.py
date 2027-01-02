"""Simulation slots running in parallel; a new payload fills a free slot.

The dispatcher owns the queues, the slots and the decision branches. The
calls to the platform live in `BrainAPI`, the writing of the results in
`ResultStore`, and the session in `SessionGuard` — this module is only
about the order of things.

The dispatcher does NOT submit. It simulates an alpha, measures it, and
writes the verdict down: an alpha whose |sharpe| clears the threshold is a
candidate, every other one is not. The operator submits the candidates by
hand on the web.
"""

import json
import sys
import threading
import time
from collections import deque
from datetime import datetime
from typing import Any

from Functions import constants as const
from Functions.evolve.ledger import (
    append_ledger_row,
    append_operators_ledger_row,
    ensure_operators_ledger,
)
from Functions.evolve.scoring import (
    NO_REWARD,
    reward_of,
    threshold_of,
)
from Functions.evolve.weight_cache import WeightCache
from Functions.submit.brain_api import (
    BrainAPI,
    MeasurementError,
    is_broken_metrics,
    is_concurrent_limit,
    simulation_id,
)
from Functions.submit.result_store import ResultStore
from Functions.submit.simulation_registry import SimulationRegistry
from Functions.submit.spa_store import SpaStore


class SubmitDispatcher:
    """Simulation slots running in parallel; a new payload fills a free slot.

    Two queues:
    - `queue_normal`: payloads that have not been posted.
    - `poll_queue`: the progress_url of simulations that HAVE been posted —
      they only need polling again, not a new POST. This queue serves the
      recovery after a dead session: the simulation keeps running on the
      server, all that is left is to take its result.

    The dispatcher holds one `SessionGuard` — every request goes through it,
    so a session that dies during the run is re-logged in exactly once and
    the request is tried again.

    `registry` tracks the simulations that have been posted but are not
    finished, so they can be scanned again after a re-login.
    """

    def __init__(self, guard, slots=None, progress_tracker=None, api=None,
                 store=None, trace_path=None, measured_log_path=None,
                 mode="theme", multi=None, spa_store=None, num_batch=None,
                 transition_cache=None):
        self.guard = guard
        self.slots = const.SUBMIT_SLOTS if slots is None else slots
        self.queue_normal = deque()
        self.poll_queue = deque()      # already posted, only poll again
        self.registry = SimulationRegistry()
        self.progress_tracker = progress_tracker
        # The mode of the run: it decides the threshold of |sharpe| an alpha
        # has to clear, and the branch its row is written into.
        self.mode = mode
        # How the run posts its simulations, from the `SIM_MODE` knob:
        # `multi` (the default) posts them as MULTI-SIMULATIONS — one POST
        # /simulations carrying a LIST of payloads, which the platform runs
        # as ONE batch; `single` posts one simulation per alpha.
        #
        # In the multi path the alphas are buffered per (region, delay) pair,
        # because the platform LOCKS those two settings of a batch: every
        # alpha of a batch shares them, everything else may differ.
        #
        # `multi` is the knob's value ("multi" or "single"), or None for the
        # default. True or False are accepted too: the tests of the single
        # path (the mechanics of the 429 wave, of the anti-hang deadline) ask
        # for it explicitly.
        if multi is None:
            multi = const.SIM_MODE_DEFAULT
        if isinstance(multi, str):
            multi = multi == "multi"
        self.multi = multi
        # How many batches of a region group run at once, from the
        # `NUM_BATCH` knob. None is the default of the region group; a value
        # is still clamped per region group where it is read, so a run that
        # draws regions it did not name cannot exceed a GLB ceiling.
        #
        # `regular` ignores it: its figure is `REGULAR_CONCURRENT_BATCHES`.
        self.num_batch = None if self.mode == "regular" else num_batch
        if slots is None and self.multi:
            # Threads for the multi path, counted in BATCHES: the whole-run
            # caps of the two region groups (`theme`/`theme-regular`), or
            # the `regular` cap. `SUBMIT_SLOTS` belongs only to the single
            # path, where one thread is one simulation.
            if self.mode == "regular":
                self.slots = const.REGULAR_CONCURRENT_BATCHES
            elif self.num_batch is not None:
                # One figure for both region groups, each clamped to its own
                # ceiling: the GLB group never gets more than its 4.
                self.slots = (const.multi_submit_batches("GLB", self.mode, self.num_batch)
                              + const.multi_submit_batches(None, self.mode, self.num_batch))
            else:
                self.slots = (const.MULTI_SUBMIT_BATCHES_DEFAULT
                              + const.MULTI_SUBMIT_BATCHES_BY_REGION["GLB"])
        elif slots is None:
            self.slots = const.SUBMIT_SLOTS

        # The buffers of the multi path: (region, delay) -> the alphas that
        # wait for their batch.
        self._buckets = {}
        # Every (region, delay) pair an alpha has ever arrived on, even
        # after its bucket was sealed empty: `pending_limit` is sized from
        # it, and a sealed pair must not shrink the limit back down.
        self._seen_pairs = set()
        # The batches that are full and wait for a free slot of the platform.
        self._ready_batches = []
        # The batches of every (region, delay) pair that are on the platform
        # right now: the cap of a pair is on the BATCHES, not on the alphas.
        self._running_by_pair = {}
        # No more alphas will come, so the partial buffers are flushed.
        self._input_closed = False
        # The progress bar of the run, set by main() once it exists. The
        # dispatcher writes its lines THROUGH it: a plain print() from the
        # slot thread would tear the bar that main() is still drawing.
        self.pbar: Any = None
        # Where the results are written, and the calls to the platform.
        self.store = (ResultStore(mode=mode) if store is None else store)
        self.spa_store = (SpaStore() if spa_store is None else spa_store)
        self.api = BrainAPI(guard, trace=self._trace_line) if api is None else api
        self.trace_path = trace_path if trace_path is not None else const.MEASURED_TRACE_LOG_PATH
        self.measured_log_path = (measured_log_path if measured_log_path is not None
                                  else const.MEASURED_LOG_PATH)
        # Set when the guard can no longer get a session: the re-login was
        # already used, or the persona could not be verified. The slots stop
        # and the run ends.
        self.session_dead = False
        # Set when the run was told to stop but the simulations that are
        # already on the platform may still be finished. The dispatcher
        # stops taking NEW payloads and keeps the ones it is working on.
        self._draining = False
        self._lock = threading.Lock()  # protects the state of the slots
        self._trace_lock = threading.Lock()  # protects the trace file only
        self._cache_lock = threading.Lock()  # protects the cache of the draw
        self._cache_dirty = False  # the cache has rows that the file lacks
        self._cache_written_at = 0.0  # when the file was last written
        self._active = 0               # slots currently working on something
        self._recovered = False        # the in-flight recovery ran already
        # The cache of the draw: six levels of probabilities, one row each.
        # It is updated after every alpha and rewritten in full, so the
        # workers of the next batch read the state the last batch produced.
        #
        # What goes into the cache is the RAW reward of the alpha — the
        # distance between its sharpe and the threshold `r` of its mode,
        # delay and region, plus the bonus of its fitness and of its
        # turnover. No baseline is subtracted, so an alpha teaches the
        # cache as soon as it is measured: a baseline would need more
        # than one sample of a cell, and the first alpha of a cell would
        # then teach nothing.
        self.cache = WeightCache().load()
        # The transition cache of the operator chain, shared with the builder.
        # Only `regular` teaches it and writes its file; `theme` and
        # `theme-regular` hold a read-only cache rebuilt in RAM from the ledger.
        self.transition_cache = transition_cache
        self._transition_dirty = False
        # The number of slots of the PLATFORM that this run is holding.
        # It counts two things, because both of them take a slot of the
        # platform: a simulation that is POSTed and not finished, and a
        # payload whose POST is in flight right now.
        #
        # This is NOT the number of busy slots. A slot that polled a running
        # simulation gives the slot back and can take a new payload, so the
        # two numbers drift apart — and the platform counts THIS one: a
        # simulation left in its queue holds one of its eight concurrency
        # slots, and every new simulation pays for it with a 429. So the
        # client counts it too, and never POSTs while the count is at the
        # limit.
        self._sim_alive = 0            # POSTed, not finished, not cancelled
        self._posting = 0              # POST in flight right now
        # The concurrency limit the PLATFORM turned out to hold.
        #
        # `SUBMIT_SLOTS` is the ceiling the run asks for; this is the number
        # the platform actually accepted. A 429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED
        # says the platform is full, so the run lowers its ceiling to what
        # the platform was holding at that moment and never posts beyond it
        # again. The limit is learned ONCE (it only ever goes down) and lives
        # in RAM for the run: a new run starts from the ceiling again, because
        # the platform may have room again by then.
        self._platform_limit = self.slots
        self._initial_limit = self.slots
        # The bookkeeping of the WAVE — the group of POSTs the run had in
        # flight at the same time.
        #
        # A wave is the group of POSTs that are in flight together. It opens
        # when the first POST of the group goes out and closes when the last
        # one has been answered. The number of simulations the platform
        # ACCEPTED of that wave does not move while the wave is running — so
        # it is the only figure that says what the platform's limit really
        # is.
        #
        # The client's own `_sim_alive` does NOT: it counts the simulations
        # the client knows about, and it moves every time one finishes. A
        # ceiling learned from a moving counter is a ceiling that walks down
        # one step per refusal (measured 2026-12-06 on the fake platform:
        # the run held 7 slots of an 8-slot platform, the 429 pushed the
        # ceiling to 7, then to 6, then to 5 — five rounds of 429 for a
        # limit that was 3 all along).
        #
        # Each POST of the wave carries its OWN record — WHEN it went out,
        # whether it has answered, and whether the platform took it. The
        # answers come back in whatever order the platform finishes them, so
        # a record matched by position would say that the POST the platform
        # refused was one it accepted.
        #
        # A REFUSAL closes the wave: it is the platform saying it is full.
        # The occupancy of the platform at that moment is what the ceiling
        # has to be — and it is read off the wave itself: the simulations the
        # platform ACCEPTED of the wave, plus the base it held when the wave
        # opened, minus the ones that had already finished when it refused.
        #
        # The obvious reading — "the run was holding N slots when it sent the
        # refused POST, so the platform holds N" — is WRONG, and measurably
        # so. The client sends its POSTs before it has heard anything, so
        # every POST of the burst is on the wire at once; the platform
        # processes them in its own order, and the one it refuses is the one
        # that arrives when IT is full — which is not the last one the
        # client sent, and not the first one either (measured 2026-12-06 on
        # the fake platform: the client sent 8 POSTs, the platform took 3
        # and refused 5, and the refusal the client heard about FIRST was
        # the third POST it sent — so reading the held count off it gave 3
        # where the truth was 3, while the refusal it heard about LAST was
        # the eighth POST and gave 8).
        #
        # So the count is made at the moment the refusal ANSWER arrives, and
        # it counts the POSTs of the wave the platform ACCEPTED — those are
        # the simulations it was holding, minus the ones that had already
        # finished when the refusal came.
        #
        # The finishes are counted by TIME as well. The platform decided to
        # refuse when it received the POST; the client learns of the refusal
        # later, and a simulation may have finished in between. Counting the
        # finishes that happened before the refused POST went out — and not
        # the ones the client happened to see first — is what makes the
        # ceiling the number the platform was actually holding.
        #
        # While the wave is open and the platform has already refused, the
        # run does NOT POST again: the ceiling is not known yet, and asking
        # a platform that just said it is full is what turns one refusal
        # into a storm of them.
        self._wave_generation = 0     # which wave the records below belong to
        self._wave_base = 0           # the occupancy when the wave opened
        self._wave_finishes = []      # when the simulations of the wave finished
        self._wave_refused = 0        # the POSTs the platform refused
        self._wave_refusal_sent_at = None    # when the refused POST went out
        self._wave_records = []       # [generation, sent_at, answered?, accepted?]
        self._wave_inflight = 0       # the POSTs of the wave not yet answered
        # The guard tells the dispatcher when a re-login happened, so the
        # event lands in the trace next to the verdicts it affects.
        if hasattr(guard, "refresh_listener"):
            guard.refresh_listener = self._event

    # -- 1. The queues -------------------------------------------------------

    def holds_count(self):
        """The number of slots of the platform this run is holding right now.

        A simulation that is POSTed and not finished holds one, and a POST
        that is in flight holds one. The platform counts exactly these, so
        this is the number the client has to keep below the platform's own
        limit.
        """
        with self._lock:
            return self._sim_alive + self._posting

    def alive_count(self):
        """The number of simulations that are really running on the platform.

        A POST that was REFUSED starts nothing, so it holds no slot of the
        platform — but it is a concurrent request the platform saw, and it
        is the one that counts against the limit. That is why the two
        numbers are kept apart: `holds_count` is what the run must keep
        below, `alive_count` is what the platform actually holds.
        """
        with self._lock:
            return self._sim_alive

    def _learn_limit(self, held):
        """Lower the ceiling of the run to what the platform accepted.

        A 429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED is the platform saying it
        is full. The refused POST is the one that did not fit, so the
        platform holds fewer simulations than the run asked for, and the
        ceiling of the run drops to what was really running at that moment.

        `held` counts the simulations that are really on the platform — the
        ones that hold a slot of the platform — and NOT the POSTs that were
        refused: a refused POST starts nothing, so it holds no slot, and
        counting it would make the ceiling stay too high. The wave counts
        them and hands the number over.

        The limit only ever goes DOWN: a run that lowered it never raises
        it again, so the platform is never pushed past what it accepted.

        The learned limit is reported once, in the trace, so the reader sees
        why the run slowed down.

        The caller holds the lock of the dispatcher: the ceiling has to be
        lowered AT THE MOMENT the wave settles, under the same lock that
        decides whether the next POST goes out. If it were lowered a moment
        later, a slot that woke up in between would POST against the
        ceiling the run has not learned yet — and get refused again.
        """
        if held >= self._platform_limit:
            return
        self._platform_limit = held
        limit = self._platform_limit
        self._trace_line(f"       [429] platform concurrency limit lower than "
                         f"expected: the run lowers to {limit} parallel simulations "
                         f"(from {self._initial_limit})")

    # -- the wave ------------------------------------------------------------

    def _wave_open(self, sent_at):
        """A POST of a new wave goes out.

        The wave opens when the first POST of a group goes out: its base is
        the occupancy the client knows about, which is exact — every POST of
        the earlier waves has been answered by then, so none of them is in
        flight.

        `sent_at` is when this POST went out. It is the identity of the
        POST inside the wave: the answers come back in whatever order the
        platform finishes them, so the wave cannot tell which answer belongs
        to which POST by the order they arrived.

        INLINE: the lock of the dispatcher is already held by the caller.
        """
        if self._wave_inflight == 0:
            self._wave_generation += 1
            self._wave_base = self._sim_alive
            self._wave_finishes = []
            self._wave_refused = 0
            self._wave_refusal_sent_at = None
            self._wave_records = []
        self._wave_inflight += 1
        self._wave_records.append([self._wave_generation, sent_at,
                                   False, None])

    def _wave_post_answered(self, accepted, sent_at):
        """A POST of the wave has been answered.

        `accepted` says whether the platform took it (True), refused it
        (False), or the POST failed without an answer (None — the session
        died, the network broke). A failed POST is NOT a refusal: it says
        nothing about the occupancy of the platform, so it must not close
        the wave and it must not stop the run from POSTing again.

        `sent_at` is when THIS POST went out. It is what the answer is
        matched on: the answers come back in whatever order the platform
        finishes them, so the wave cannot tell which POST is which by the
        order the answers arrived. The POST itself knows when it was sent.

        Returns the limit the wave shows, or None when the wave has not
        settled yet.

        The wave is settled by its REFUSAL: the refusal is the platform
        saying it is full. The occupancy of the platform at that moment is
        what the ceiling has to be, and it is read off the wave itself: the
        simulations the platform ACCEPTED of this wave, plus the base it
        held when the wave opened, minus the ones that had already finished
        when it refused.

        The wave settles once EVERY POST of it has answered: a POST that is
        still in flight may still be accepted, and the count of the taken
        ones would be short. So the ceiling is learned by the POST that
        settles the wave.
        """
        with self._lock:
            for record in reversed(self._wave_records):
                if (record[0] == self._wave_generation
                        and not record[2] and record[1] == sent_at):
                    record[2] = True
                    record[3] = accepted
                    break
            else:
                self._wave_records.append([self._wave_generation, sent_at,
                                           True, accepted])
            if accepted is False:
                self._wave_refused += 1
                if (self._wave_refusal_sent_at is None
                        or sent_at < self._wave_refusal_sent_at):
                    # The refusal is the moment the platform ran out of room.
                    # The EARLIEST refusal by send time is the frontier: it
                    # is the one the platform was most likely to have
                    # processed first, and it is the one that decides how
                    # many simulations the platform was holding.
                    self._wave_refusal_sent_at = sent_at
            self._wave_inflight -= 1
            if self._wave_inflight < 0:
                self._wave_inflight = 0
            if self._wave_refused == 0 or self._wave_inflight > 0:
                return None
            # The wave has settled: the platform refused one of its POSTs and
            # every other one has answered.
            #
            # The occupancy of the platform at the refusal: the base it held
            # when the wave opened, plus the simulations it took of this
            # wave, minus the ones that had already finished when it
            # refused.
            #
            # The finishes are counted by TIME: the platform decided to
            # refuse when it received the refused POST, and a simulation
            # that finished before that POST went out was already gone then.
            # Counting the finishes the client happened to see first is
            # wrong — the client learns of the refusal late, and a simulation
            # may have finished in between.
            taken = sum(1 for record in self._wave_records
                        if record[3] is True)
            ended_before = sum(1 for finished_at in self._wave_finishes
                               if finished_at < self._wave_refusal_sent_at)
            limit = max(1, self._wave_base + taken - ended_before)
            # The wave is over: the run may POST again. What it may not do
            # is POST more than the ceiling it has just learned — so the
            # ceiling is lowered HERE, under the same lock that decides
            # whether the next POST goes out. A slot that woke up a moment
            # later would otherwise POST against a ceiling the run has not
            # learned yet, and be refused again.
            self._wave_refused = 0
            self._learn_limit(limit)
            return limit

    def _release_post(self):
        """Give the slot of a POST back.

        Called when the POST did not start a simulation: the platform refused
        it (429, or an error of the payload), so nothing of it is running on
        the platform.
        """
        with self._lock:
            if self._posting > 0:
                self._posting -= 1

    def _simulation_started(self):
        """Count a simulation that the platform has accepted.

        From now on it holds one of the slots of the platform, until it is
        finished or cancelled. The reservation of the POST becomes the
        simulation: the slot of the platform is not given back and taken
        again, it simply changes its name.
        """
        with self._lock:
            if self._posting > 0:
                self._posting -= 1
            self._sim_alive += 1

    def _simulation_ended(self):
        """Give the slot of a finished (or cancelled) simulation back.

        Called exactly once per simulation: whoever takes the simulation out
        of the registry owns it, and only that one gives the slot back. The
        registry is the claim that makes this single — the same claim that
        makes sure the alpha is processed once.
        """
        with self._lock:
            if self._sim_alive > 0:
                self._sim_alive -= 1
            # The simulation that finished is one less on the platform, so
            # the wave's count of the platform's occupancy drops with it.
            # The TIME of the finish is what matters: the platform decided to
            # refuse at the moment it received a POST, and a simulation that
            # finished before that POST went out was already gone.
            # Inline: the lock of the dispatcher is already held here.
            self._wave_finishes.append(time.monotonic())

    def pending_count(self):
        """Return the total number of payloads pending (not yet taken by a slot).

        Thread-safe: checks the volatile length without lock, since deque
        operations are atomic at the Python level. Used by main() to backpressure
        alpha generation when pending >= SUBMIT_SLOTS.

        In the multi path the count is EVERY alpha that has not been posted
        yet: the ones that wait in a buffer, the ones that wait in a full
        batch and the ones that wait for a free slot. The backpressure of
        the generator has to see all of them — an alpha that waits in a
        buffer is an alpha the platform has not started yet.
        """
        if self.multi:
            with self._lock:
                return (len(self.queue_normal)
                        + sum(len(b) for b in self._buckets.values())
                        + sum(len(b["items"]) for b in self._ready_batches))
        return len(self.queue_normal)

    def pending_limit(self):
        """How many alphas may wait before the generator is asked to wait.

        The single path waits for the slots: the limit is the number of
        slots. The multi path sizes the wait buffer from the (region,
        delay) pairs seen so far: every bucket may hold one alpha short of
        a full batch and the generator still has to fit the alpha that
        fills the first bucket, so the limit is
        `sum(batch_size(pair) - 1) + 1` over the seen pairs. Below that
        limit a full bucket always forms before the generator stops; at
        the limit a full batch is already waiting, so the run makes
        progress and the generator resumes — no partial bucket is sealed
        early to break the wait.
        """
        if not self.multi:
            return self.slots
        with self._lock:
            pairs = set(self._seen_pairs)
            pairs.update(self._buckets)
            pairs.update(self._running_by_pair)
            for batch in self._ready_batches:
                pairs.add(self._batch_key(batch))
        if not pairs:
            return 1
        return sum(const.multi_batch_size(region, self.mode) - 1
                   for region, _delay in pairs) + 1

    def enqueue(self, item):
        """Put a payload on the queue.

        A payload that arrives after the run was told to stop is refused:
        the simulation it would start is a new simulation, and the
        operator asked for no more of them.

        In the multi path the payload goes into the buffer of its
        (region, delay) pair instead of the queue: the platform LOCKS those
        two settings of a batch, so alphas of different pairs never share
        one.
        """
        with self._lock:
            if self._draining:
                return
            if self.multi:
                key = self._bucket_key(item)
                self._seen_pairs.add(key)
                self._buckets.setdefault(key, []).append(item)
                self._seal_full_buckets()
                return
            self.queue_normal.append(item)

    # -- the buffers of the multi path ---------------------------------------

    @staticmethod
    def _bucket_key(item):
        """The (region, delay) pair of an alpha — the key of its batch.

        The platform locks the region and the delay of a batch, so this
        pair is what decides which alphas may share one. A run over
        `REGION = USA, EUR` and two delays therefore makes four buffers,
        and no batch ever mixes two of them.
        """
        scope = item.get("scope") or {}
        settings = (item.get("payload") or {}).get("settings") or {}
        region = scope.get("region") or settings.get("region")
        delay = scope.get("delay")
        if delay is None:
            delay = settings.get("delay")
        return (region, delay)

    def _seal_full_buckets(self):
        """Turn every full buffer into a batch that waits for a free slot.

        A buffer becomes a batch when it holds as many alphas as the mode and
        region allow. The batch is put on the ready list — it is not posted
        yet: a batch needs a slot of the platform.

        INLINE: the lock of the dispatcher is already held by the caller.
        """
        for key, items in list(self._buckets.items()):
            region = key[0]
            size = const.multi_batch_size(region, self.mode)
            while len(items) >= size:
                self._ready_batches.append(self._make_batch(key, items[:size]))
                items = items[size:]
            if items:
                self._buckets[key] = items
            else:
                self._buckets.pop(key, None)

    def _make_batch(self, key, items):
        """The record of one batch: its alphas, its region and its delay."""
        region, delay = key
        return {
            "items": items,
            "region": region,
            "delay": delay,
            "progress_url": None,
            "posted_at": None,
            "simulated_at": None,
            "throttle_count": 0,
        }

    def _seal_one_partial_bucket(self):
        """Seal the biggest buffer that is not full yet.

        The buffers have to be sealed before the generator is stopped, or
        the alphas that wait in them would never be simulated: a run of
        45 alphas over four (region, delay) pairs leaves four buffers of
        about ten alphas each, and none of them is ever full.

        A buffer of one alpha cannot become a batch — the platform refuses
        a multi-simulation of one alpha with HTTP 400 — so its alphas go
        back to the single path.

        INLINE: the lock of the dispatcher is already held by the caller.
        """
        if not self._buckets:
            return False
        key = max(self._buckets, key=lambda k: len(self._buckets[k]))
        items = self._buckets.pop(key)
        region = key[0]
        size = const.multi_batch_size(region, self.mode)
        groups = [items[i:i + size] for i in range(0, len(items), size)]
        for group in groups:
            if len(group) >= const.MULTI_SIM_MIN_BATCH:
                self._ready_batches.append(self._make_batch(key, group))
            else:
                self.queue_normal.extend(group)
        return True

    def close_input(self):
        """No more alphas will come: seal every buffer that is left.

        The alphas that wait in a partial buffer are NOT thrown away: they
        are posted as a batch when the buffer holds at least two of them,
        and as single simulations when it holds one.
        """
        with self._lock:
            if self._input_closed:
                return
            self._input_closed = True
            while self._buckets:
                self._seal_one_partial_bucket()

    def _group_running(self, region):
        """Batches of one region group running now: GLB alone, the rest together."""
        if region == "GLB":
            return sum(n for (r, _d), n in self._running_by_pair.items() if r == "GLB")
        return sum(n for (r, _d), n in self._running_by_pair.items() if r != "GLB")

    def _pair_has_room(self, key):
        """May a new batch of this (region, delay) pair start?

        Two caps hold. The pair holds at most
        `multi_concurrent_batches(region, mode)` batches (1 for `regular`,
        5 of a normal region and 4 of GLB for the others). And its region
        group holds at most `concurrent_batches_cap(region)` batches
        (5 for non-GLB, 4 for GLB in `theme`/`theme-regular`; 4 in total
        for `regular`, four different pairs).

        INLINE: the lock of the dispatcher is already held by the caller.
        """
        region = key[0]
        if self._running_by_pair.get(key, 0) >= const.multi_concurrent_batches(
                region, self.mode, self.num_batch):
            return False
        return self._group_running(region) < self.concurrent_batches_cap(region)

    def concurrent_batches_cap(self, region=None):
        """The most batches one region group holds at the same time.

        `regular` is capped at `REGULAR_CONCURRENT_BATCHES` in total.
        `theme`/`theme-regular`/`spa-regular` are capped per group by
        `multi_submit_batches`: 5 non-GLB batches and 4 GLB batches, or
        the `NUM_BATCH` of the run clamped to those ceilings.
        With no region given, the cap of the whole run (the platform
        ceiling learned from a 429, at most the initial batch caps).
        """
        if self.mode == "regular":
            return const.REGULAR_CONCURRENT_BATCHES
        if region is None:
            return self._platform_limit
        return min(const.multi_submit_batches(region, self.mode, self.num_batch),
                   self._platform_limit)

    def _pick_batch(self):
        """The batch to post next, or None when every pair is busy.

        A batch is a (region, delay) pair, and the candidates are the
        batches whose pair AND region group have room (see
        `_pair_has_room`). They are shuffled with the project's sampler
        and the first one is taken: a pair that is picked by order would
        starve the ones behind it.

        When NO pair has room, None is returned and the ready batches
        wait for one of the running ones to end. Posting a duplicate of
        a busy pair instead would break the per-pair cap, so the run
        idles a thread rather than exceed it.

        INLINE: the lock of the dispatcher is already held by the caller.
        """
        if not self._ready_batches:
            return None
        order = self._shuffled(range(len(self._ready_batches)))
        for position in order:
            if self._pair_has_room(self._batch_key(self._ready_batches[position])):
                return self._ready_batches.pop(position)
        return None

    def _shuffled(self, positions):
        """The positions in a random order, from the project's sampler.

        `IntegerSampler` with fresh entropy is the source of randomness the
        rest of the draw uses. One integer per position is drawn from its
        stream and the positions are sorted by it: a shuffle without a new
        dependency, and every position equally likely to come first.
        """
        from Functions.utils.random import IntegerSampler

        return sorted(
            positions,
            key=lambda position: IntegerSampler.sample(
                (0, 2 ** 31 - 1), None, stream=position))

    @staticmethod
    def _batch_key(batch):
        """The (region, delay) pair of a batch."""
        return (batch["region"], batch["delay"])

    def _requeue_throttled(self, item):
        """Put a throttled payload back on the queue, or give it up.

        A 429 of the platform is not an error of the alpha: the platform is
        full and it refuses to start one more simulation. The alpha is fine,
        so it goes back on the queue and is simulated when the platform has
        room again. Without this the alpha is lost — it gets a row of a
        system error and is never simulated again.

        The payload goes to the END of the queue, so the alphas that are
        already waiting are simulated first: the queue is a fair one.

        It is given up after `SUBMIT_THROTTLE_MAX_REQUEUE` refusals: a
        platform that stays full for that long is not going to take this
        alpha, and a payload that waits for ever is a run that never ends.
        The cost of a requeue is the wait of `post_simulation` (two minutes
        of retries inside it), so three requeues cost about six minutes
        before the alpha is given up.

        Returns True when the payload was put back on the queue, False when
        it was given up (the caller then writes its row).
        """
        count = item.get("throttle_count", 0) + 1
        item["throttle_count"] = count
        if count > const.SUBMIT_THROTTLE_MAX_REQUEUE:
            return False
        with self._lock:
            if self._draining:
                # The run was told to stop: a new simulation is not wanted.
                return False
            self.queue_normal.append(item)
        self._trace_line(f"       [429] alpha requeued "
                         f"(attempt {count}/{const.SUBMIT_THROTTLE_MAX_REQUEUE}) — "
                         f"platform is full, not simulated yet")
        return True

    def begin_drain(self):
        """Stop taking new payloads, keep the simulations that are running.

        The stop of a run is not a reason to throw away the alphas that
        are already on the platform: the simulation keeps running there
        and its result is what the operator asked for. So the payloads
        that were never posted are dropped — posting them now would be a
        new simulation the operator did not ask for — and the ones that
        are being polled are left to finish.
        """
        with self._lock:
            self._draining = True
            self.queue_normal.clear()
            if self.multi:
                # The buffers of the multi path are dropped too: a new
                # simulation is not wanted any more.
                self._buckets.clear()
                # The batches that were sealed but not posted yet are
                # dropped as well. They are NEVER posted while the run is
                # draining, so leaving them on the ready list would keep the
                # drain from ever going idle: it waits for a batch that
                # nothing is going to take, until the drain timeout.
                self._ready_batches.clear()

    def _enqueue_poll(self, progress_url):
        """Put a progress_url back on the poll queue, once.

        The same simulation can be put back twice: the recovery sweep and
        the slot that polls it both notice that it is still running. A
        second copy would make two slots poll the same simulation, and the
        registry claim would only let one of them process the alpha — the
        other would waste a slot. The queue is checked under the lock.
        """
        with self._lock:
            if progress_url not in self.poll_queue:
                self.poll_queue.append(progress_url)

    def _take(self):
        """Take the next job: a payload first, then a poll.

        The order is what the run owes the operator: a payload that has not
        been simulated yet is work nobody has seen the result of, while a
        simulation that has run finishes on its own — all that is left is to
        take its result.

        A payload is only taken when the run is holding FEWER slots of the
        platform than the limit. A simulation that is still running holds one
        of them, and the platform refuses every new simulation with a 429
        once its own count is full. So the client counts the same thing and
        waits: the payload stays in the queue until one of the running
        simulations is over.

        Returns ("payload", item, sent_at) for a payload, ("poll",
        progress_url, None) for a progress URL, or None when there is no
        work left or the session is dead. `sent_at` is when the POST of the
        payload went out: it is the identity of the POST inside the wave of
        the run, because the answers come back in whatever order the
        platform finishes them.
        """
        if self.session_dead:
            return None
        with self._lock:
            if self._draining:
                # The run was told to stop: no new simulation is posted,
                # but the ones that are already on the platform are still
                # polled to the end.
                if not self.poll_queue:
                    return None
                job = ("poll", self.poll_queue.popleft(), None)
                self._active += 1
                return job
            # The platform holds a slot for every simulation that is running
            # on its side — and the run holds one for every simulation it
            # posted that has not finished. The two counts are the same
            # thing seen from the two ends, so the run never POSTs while its
            # count is at the limit.
            #
            # The reservation of the slot happens HERE, under the same lock
            # as the pop: two slots that wake up at the same moment must not
            # both decide that there is room. The reservation is given back
            # when the POST did not start a simulation, and becomes a live
            # simulation when it did.
            at_limit = (self._sim_alive + self._posting) >= self._platform_limit
            # A refusal is PENDING: the platform has already said it is
            # full, and the wave that says by how much has not settled yet.
            # Posting again into a platform that just refused is what turns
            # ONE refusal into a storm of them: every POST of the wave is
            # refused, and every refusal costs a requeue of its payload.
            # So the run waits for the wave to settle first.
            refusal_pending = self._wave_refused > 0
            if self.multi:
                # The multi path: the job is a BATCH, and a batch holds one
                # slot of the platform — however many alphas it carries.
                #
                # The cap of the region is checked here too: a region may
                # run 5 batches (3 for GLB) at the same time, and a batch
                # of a region that is at its cap waits.
                if self.queue_normal and not at_limit and not refusal_pending:
                    # An alpha that could not be filled into a batch of two
                    # is posted as a single simulation.
                    item = self.queue_normal.popleft()
                    self._posting += 1
                    sent_at = time.monotonic()
                    self._wave_open(sent_at)
                    job = ("payload", item, sent_at)
                elif self._ready_batches and not at_limit and not refusal_pending:
                    batch = self._pick_batch()
                    if batch is not None:
                        self._posting += 1
                        key = self._batch_key(batch)
                        self._running_by_pair[key] = (
                            self._running_by_pair.get(key, 0) + 1)
                        sent_at = time.monotonic()
                        self._wave_open(sent_at)
                        job = ("batch", batch, sent_at)
                    else:
                        job = None
                elif self.poll_queue:
                    job = ("poll", self.poll_queue.popleft(), None)
                else:
                    job = None
            elif self.queue_normal and not at_limit and not refusal_pending:
                job = ("payload", self.queue_normal.popleft())
                self._posting += 1
                # The POST of this job joins the WAVE — the group of POSTs
                # that are in flight at the same time. The wave is what says
                # how many simulations the platform really holds. The
                # send time travels with the job: it is what the answer of
                # the POST is matched on, because the answers come back in
                # whatever order the platform finishes them.
                sent_at = time.monotonic()
                self._wave_open(sent_at)
                job = ("payload", job[1], sent_at)
            elif self.poll_queue:
                job = ("poll", self.poll_queue.popleft(), None)
            elif self.queue_normal:
                # Every slot of the platform is held by a simulation that is
                # still running — or the wave is still settling. The payload
                # waits for one of them to be over. Returning None (instead
                # of the payload) is what stops the slot from posting a
                # simulation the platform would refuse with a 429.
                return None
            else:
                return None
            if job is None:
                return None
            self._active += 1
            return job

    def _write(self, line):
        """Print one line of the dispatcher.

        Through the progress bar when there is one, so the bar that main()
        is drawing is not torn by a line from a slot thread. A plain print()
        would write over the bar and leave it half-drawn.
        """
        pbar = self.pbar
        if pbar is not None:
            pbar.write(line)
        else:
            print(line)

    def _progress(self, line):
        """Print one line of the simulation progress, on a terminal only.

        A run started by the mail server writes its output to
        `triggered_run.log` and the operator reads it by mail: the progress
        of a simulation is for the operator watching `uv run main.py`.
        """
        if sys.stdout.isatty():
            self._write(line)

    # -- 2. One slot ---------------------------------------------------------

    def _run_batch(self, batch, sent_at):
        """Run one MULTI-SIMULATION batch: POST list → poll parent → children.

        The batch is ONE slot of the platform, however many alphas it
        carries. The lifecycle is the one of a single simulation, with the
        children in the middle:

        1. POST the LIST of payloads. The Location header is the progress
           url of the PARENT — the simulation of the batch.
        2. Poll the parent until it is done. Its body carries `children`:
           the simulation ids of the alphas of the batch.
        3. Poll every child to learn the alpha id it produced.
        4. Measure every child that produced an alpha and write its row.

        The error handling follows the single path exactly, so the wave
        that learns the ceiling of the platform works the same way:

        - A 429 of the POST puts the WHOLE batch back on the queue, up to
          `SUBMIT_THROTTLE_MAX_REQUEUE` times. A batch is refused as a
          unit — the platform refuses the list, not one of its alphas.
        - A child that produced no alpha gets its OWN row: the platform
          cancels the other children of the batch when one of them dies,
          so the siblings are polled anyway and the ones that survived are
          measured. The failed child is NOT rescued and NOT posted again:
          a new POST of that payload would create an alpha outside the
          batch, outside the (region, delay) lock of the batch, and the
          platform would run it while its siblings were cancelled.
        """
        simulated_at = self._now()
        posted = False
        try:
            payloads = [item["payload"] for item in batch["items"]]
            response = self.api.post_multi_simulation(payloads)
            location = response.headers.get("Location")
            self._trace_line(f"       [POST] multi batch region={batch['region']} "
                             f"delay={batch['delay']} n={len(payloads)} -> HTTP "
                             f"{response.status_code} "
                             f"location={'yes' if location else 'no'} "
                             f"sim={simulation_id(location)}")
            if self.guard.dead:
                self.session_dead = True
                self._wave_post_answered(None, sent_at)
                self._release_post()
                self._batch_ended(batch)
                for item in batch["items"]:
                    self._log({"alpha_id": None, "source": item["source"],
                               "error": self._session_dead_reason("session lost — run stopped")})
                return
            if response.status_code == 401:
                self.session_dead = True
                self._wave_post_answered(None, sent_at)
                self._release_post()
                self._batch_ended(batch)
                for item in batch["items"]:
                    self._log({"alpha_id": None, "source": item["source"],
                               "error": self._session_dead_reason(
                                   "session expired (401) — run stopped")})
                return
            if response.status_code == 429 and is_concurrent_limit(response):
                # The platform is full. Nothing was started, so the slot of
                # the platform comes back at once, and the WHOLE batch goes
                # back on the queue: the refusal was about the list, not
                # about one of its alphas.
                self._wave_post_answered(False, sent_at)
                self._release_post()
                self._batch_ended(batch)
                if self._requeue_throttled_batch(batch):
                    return
                reason = (f"POST /simulations (multi, {len(batch['items'])} alpha) refused "
                          f"because the platform is full (HTTP 429 "
                          f"CONCURRENT_SIMULATION_LIMIT_EXCEEDED) "
                          f"{batch.get('throttle_count', 0)} times in a row — "
                          f"these alphas were not simulated.")
                for item in batch["items"]:
                    self._log({"alpha_id": None, "source": item["source"], "error": reason})
                    with self._lock:
                        self.store.save_failure(item, simulated_at, reason)
                return
            if response.status_code // 100 != 2:
                self._wave_post_answered(None, sent_at)
                self._release_post()
                self._batch_ended(batch)
                reason = (f"POST /simulations (multi) failed with HTTP "
                          f"{response.status_code}: {response.text[:300]}")
                for item in batch["items"]:
                    self._log({"alpha_id": None, "source": item["source"], "error": reason})
                    with self._lock:
                        self.store.save_failure(item, simulated_at, reason)
                return
            progress_url = response.headers.get("Location")
            if progress_url is None:
                self._wave_post_answered(True, sent_at)
                self._release_post()
                self._batch_ended(batch)
                reason = ("POST /simulations (multi) returned HTTP 2xx but is missing the "
                          "Location header — the batch cannot be tracked or cancelled.")
                for item in batch["items"]:
                    self._log({"alpha_id": None, "source": item["source"], "error": reason})
                    with self._lock:
                        self.store.save_failure(item, simulated_at, reason)
                return
            # The platform has taken the batch: from now on it holds ONE slot
            # of the platform until it is finished or cancelled.
            posted = True
            self._wave_post_answered(True, sent_at)
            self._simulation_started()
            batch["progress_url"] = progress_url
            batch["simulated_at"] = simulated_at
            batch["posted_at"] = time.monotonic()
            self.registry.track(progress_url, batch)
            self._progress(f"       [SIM] batch posted region={batch['region']} "
                        f"delay={batch['delay']} n={len(batch['items'])} "
                        f"sim={simulation_id(progress_url)} -> polling")
            if self.progress_tracker:
                self.progress_tracker.update_simulated(len(batch["items"]))
            remaining = (batch["posted_at"]
                         + const.SUBMIT_SIMULATION_DEADLINE_SECONDS
                         - time.monotonic())
            expired_by = ("its own deadline"
                          if remaining < const.SUBMIT_POLL_BUDGET_SECONDS
                          else "the poll budget")
            result = self.api.poll_multi_simulation(
                progress_url,
                timeout=const.SUBMIT_POLL_TIMEOUT_SECONDS,
                budget=min(const.SUBMIT_POLL_BUDGET_SECONDS, max(remaining, 0.01)))
            if self.guard.dead:
                self.session_dead = True
                self._abandon_batch(progress_url, batch,
                                    "session lost during polling")
                for item in batch["items"]:
                    self._log({"alpha_id": None, "source": item["source"],
                               "error": self._session_dead_reason(
                                   "session lost during polling — run stopped")})
                return
            if not result.get("children"):
                # The batch produced no child at all: the platform refused
                # the whole list. Every alpha of the batch gets its row.
                if not self.registry.complete(progress_url):
                    self._batch_ended(batch)
                    return
                self._simulation_ended()
                self._batch_ended(batch)
                if result.get("alive"):
                    status = self.api.cancel_simulation(progress_url)
                    reason = (f"Platform returned no result for the batch ({result.get('error')}) "
                              f"— the batch was cancelled on the platform (HTTP {status}) so it does not "
                              "hold a platform slot. No alpha was created.")
                    outcome = "simulation_cancelled"
                elif result.get("error") == "poll budget exceeded":
                    status = self.api.cancel_simulation(progress_url)
                    reason = const.BATCH_EXPIRED_REASON.format(
                        expired_by=expired_by,
                        deadline=const.SUBMIT_SIMULATION_DEADLINE_SECONDS,
                        status=status)
                    outcome = "simulation_cancelled"
                else:
                    reason = f"Batch produced no alpha: {result.get('error')}"
                    outcome = "simulation_error"
                for item in batch["items"]:
                    self._log({"alpha_id": None, "source": item["source"], "error": reason})
                    with self._lock:
                        self.store.save_failure(item, simulated_at, reason, outcome=outcome)
                return
            # The batch is over: the claim of the registry is taken, so the
            # recovery sweep cannot process the same batch a second time.
            if not self.registry.complete(progress_url):
                self._batch_ended(batch)
                return
            self._simulation_ended()
            self._batch_ended(batch)
            self._process_batch_children(batch, result["children"], simulated_at)
            self._maybe_recover()
        except Exception as exc:
            if not posted:
                self._wave_post_answered(None, sent_at)
                self._release_post()
            self._batch_ended(batch)
            progress_url = batch.get("progress_url")
            if progress_url is not None and not self.registry.complete(progress_url):
                return
            if progress_url is not None:
                self._simulation_ended()
                self.api.cancel_simulation(progress_url)
            reason = f"Unexpected exception while processing the batch: {exc}"
            for item in batch["items"]:
                self._log({"alpha_id": None, "source": item["source"], "error": reason})
                with self._lock:
                    self.store.save_failure(item, simulated_at, reason)

    def _batch_ended(self, batch):
        """Give the slot of the (region, delay) pair back.

        The cap of a pair counts the BATCHES that are running, so a batch
        that is over has to give its place back — otherwise the pair would
        stop posting batches while the platform is free.
        """
        with self._lock:
            key = self._batch_key(batch)
            running = self._running_by_pair.get(key, 0)
            if running > 0:
                self._running_by_pair[key] = running - 1

    def _process_batch_children(self, batch, children, simulated_at):
        """Measure every child of a batch that produced an alpha.

        The children are the simulations of the alphas of the batch. The
        platform cancels the OTHER children when one of them dies, so a
        child can be CANCELLED — that child gets its own row, and the ones
        that produced an alpha are measured as usual.

        The number of children and the number of alphas of the batch may
        differ: the platform starts one child per payload, but a child
        that died before it started leaves a hole. The children are matched
        to the alphas BY POSITION, which is the order the platform keeps
        them in — the order of the payloads of the list.
        """
        items = batch["items"]
        for position, child_id in enumerate(children):
            if position >= len(items):
                break
            item = items[position]
            child = self.api.fetch_child_alpha(child_id)
            if not child.get("alpha_id"):
                reason = (f"Child simulation of the batch produced no alpha "
                          f"(status={child.get('status')}): {child.get('error')} — "
                          "the platform cancels the other children of the batch when one child "
                          "fails, so the remaining alphas of the batch were recorded "
                          "individually. This alpha will not be simulated again.")
                self._log({"alpha_id": None, "source": item["source"], "error": reason})
                with self._lock:
                    self.store.save_failure(item, simulated_at, reason,
                                            outcome="simulation_error")
                continue
            self._process_completed(item, child["alpha_id"], simulated_at)

    def _requeue_throttled_batch(self, batch):
        """Put a throttled batch back on the queue, or give it up.

        The WHOLE batch goes back: the platform refused the list, so none
        of its alphas was simulated. A batch is refused as a unit, so it is
        retried as a unit.

        It is given up after `SUBMIT_THROTTLE_MAX_REQUEUE` refusals, exactly
        like a single payload.

        Returns True when the batch was put back, False when it was given
        up (the caller then writes the rows of its alphas).
        """
        count = batch.get("throttle_count", 0) + 1
        batch["throttle_count"] = count
        if count > const.SUBMIT_THROTTLE_MAX_REQUEUE:
            return False
        with self._lock:
            if self._draining:
                return False
            self._ready_batches.append(batch)
        self._trace_line(f"       [429] batch requeued "
                         f"(attempt {count}/{const.SUBMIT_THROTTLE_MAX_REQUEUE}) — "
                         f"platform is full, not simulated yet")
        return True

    def _abandon_batch(self, progress_url, batch, why):
        """Give up a batch that is still running on the platform.

        The run is over and nobody will ever poll this batch again. The
        batch is DELETED on the platform, so it does not hold one of its
        concurrency slots for the rest of the day — every new simulation
        of the next run would pay for it with a 429.

        Every alpha of the batch gets its row: none of them produced an
        alpha, so there is nothing to submit tomorrow.
        """
        if not self.registry.complete(progress_url):
            return
        self._simulation_ended()
        self._batch_ended(batch)
        status = self.api.cancel_simulation(progress_url)
        reason = (f"Batch abandoned ({why}) — cancelled on the platform (HTTP {status}) "
                  "so it does not hold a platform slot. No alpha was created.")
        for item in batch["items"]:
            self._log({"alpha_id": None, "source": item.get("source"), "error": reason})
            with self._lock:
                self.store.save_failure(item, item.get("simulated_at"), reason,
                                        outcome="simulation_cancelled")

    def _run_slot(self, item, sent_at):
        """Run one slot through: POST → poll → measure → PATCH → save.

        item = {"payload", "description", "expression", "scope", "source"}.
        Every error branch writes a record with alpha_id=None and carries on,
        the way the reference (ace_lib.simulate_alpha_list) does: one broken
        alpha must not spoil the whole batch.

        A dead session stops everything: the guard has already tried one
        re-login, and if that did not work `guard.dead` is set and the run
        ends.

        `item["progress_url"]` marks a payload the platform has taken. It
        separates the two cases of a dead session: dead before the POST, the
        payload can be simulated again; dead after the POST, the progress URL
        has to be polled again instead of posting a second time.

        `sent_at` is when the POST of this job went out. It is the identity
        of the POST inside the wave of the run: the answers come back in
        whatever order the platform finishes them, so the wave can only tell
        which answer belongs to which POST by the time the POST went out.
        """
        # The moment we POST /simulations — written down so the CSV has the
        # real simulate time, even when the alpha dies later while polling.
        simulated_at = self._now()
        alpha_id = None
        # The slot of the platform was reserved by `_take`, under the same
        # lock as the pop of the payload: from here on the POST is in flight,
        # so the platform may already be counting it. It becomes a live
        # simulation when the POST is accepted, and it is given back when
        # the POST did not start anything.
        posted = False
        try:
            response = self.api.post_simulation(item["payload"])
            # What the platform answered to the POST. It is the one line
            # that tells a stalled run apart from a slow one: a 2xx with a
            # Location means the simulation is running on the server and
            # the client is waiting for it, anything else means the
            # simulation never started.
            # The simulation id is on the line because three slots write to
            # this file at the same time: without the id, the POST of one
            # alpha and the POLL of another cannot be told apart.
            location = response.headers.get("Location")
            self._trace_line(f"       [POST] {item['source']} -> HTTP "
                             f"{response.status_code} "
                             f"location={'yes' if location else 'no'} "
                             f"sim={simulation_id(location)}")
            if self.guard.dead:
                self.session_dead = True
                self._wave_post_answered(None, sent_at)
                self._release_post()
                self._log({"alpha_id": None, "source": item["source"],
                           "error": self._session_dead_reason("session lost — run stopped")})
                return
            if response.status_code == 401:
                # The guard used its re-login and still got a 401: the token
                # was revoked, which cannot be recovered in this run. Stop.
                self.session_dead = True
                self._wave_post_answered(None, sent_at)
                self._release_post()
                self._log({"alpha_id": None, "source": item["source"],
                           "error": self._session_dead_reason(
                               "session expired (401) — run stopped")})
                return
            if response.status_code == 429 and is_concurrent_limit(response):
                # The platform is full: it holds as many simulations as it
                # can, and this one was refused. Nothing was started, so
                # the slot of the platform is given back right away, and
                # the payload goes back to the queue: it is not a broken
                # alpha, it is an alpha that arrived too early. It is
                # given up only after too many refusals.
                #
                # The ceiling is learned from the WAVE, not from the client's
                # own counter: the wave counted the simulations the platform
                # ACCEPTED while this group of POSTs was in flight, and that
                # is the number of simulations the platform was holding when
                # it ran out of room. The client's counter says how many
                # simulations IT knows about, and the two differ: the client
                # does not know about a simulation until its POST is
                # answered, so at the moment of the refusal its count is
                # short by every POST that is still in flight (measured
                # 2026-12-06: the gap reached 7 slots on an 8-slot
                # platform, and the ceiling walked down 8→7→6→5→4→3 over
                # five refusals for a limit that was 3 all along).
                #
                # The count is only final once the wave has settled: a POST
                # that was still in flight when the refusal came may still
                # be accepted afterwards. So the ceiling is learned by the
                # POST that settles the wave — which is why the answer of
                # `_wave_post_answered` may be None here. The wave lowers
                # the ceiling itself, under the lock that guards the next
                # POST, so no slot can slip a POST in before the ceiling
                # has been lowered.
                self._wave_post_answered(False, sent_at)
                self._release_post()
                if self._requeue_throttled(item):
                    return
                reason = (f"POST /simulations refused because the platform is full "
                          f"(HTTP 429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED) "
                          f"{item.get('throttle_count', 0)} times in a row — "
                          f"this alpha was not simulated.")
                self._log({"alpha_id": None, "source": item["source"], "error": reason})
                with self._lock:
                    self.store.save_failure(item, simulated_at, reason)
                return
            if response.status_code // 100 != 2:
                # Not a concurrency refusal: a 400 is the platform refusing
                # the payload, a 500 is the platform being unwell. Neither
                # says anything about the occupancy, so the wave is NOT
                # closed and no ceiling is learned from it.
                self._wave_post_answered(None, sent_at)
                self._release_post()
                reason = (f"POST /simulations failed with HTTP {response.status_code}: "
                          f"{response.text[:300]}")
                self._log({"alpha_id": None, "source": item["source"], "error": reason})
                with self._lock:
                    self.store.save_failure(item, simulated_at, reason)
                return
            progress_url = response.headers.get("Location")
            if progress_url is None:
                # A 2xx WITHOUT a Location: the platform accepted the
                # payload but did not say which simulation it started. There
                # is no url to poll and no id to cancel, so the simulation
                # cannot be followed nor given back — it may hold a slot of
                # the platform for the rest of the day. Nothing can be done
                # about it, but the row has to say it: reading the missing
                # header as a plain failure would hide it.
                #
                # The platform DID take the payload, so the wave counts it as
                # accepted: it holds a slot of the platform.
                self._wave_post_answered(True, sent_at)
                self._release_post()
                reason = ("POST /simulations returned HTTP 2xx but is missing the Location header — "
                          "the simulation cannot be tracked or cancelled.")
                self._log({"alpha_id": None, "source": item["source"], "error": reason})
                with self._lock:
                    self.store.save_failure(item, simulated_at, reason)
                return
            # The platform has accepted the simulation: from now on it holds
            # one of the slots of the platform until it is finished or
            # cancelled. The reservation of the POST becomes that slot.
            posted = True
            self._wave_post_answered(True, sent_at)
            self._simulation_started()
            # Written into the registry BEFORE the poll, so that a session
            # that dies during the poll still leaves this progress URL
            # behind for the recovery.
            item["progress_url"] = progress_url
            # The simulate time travels with the item: when the recovery
            # sweep takes the simulation over, the row it writes carries the
            # time of the POST, not the time of the recovery.
            item["simulated_at"] = simulated_at
            # The moment of the POST on the monotonic clock: the deadline of
            # THIS simulation is counted from here, not from the moment the
            # drain started. A deadline shared by the whole drain is a
            # deadline relative to the drain, so a simulation posted late is
            # cut early (measured 2026-11-19: two healthy alphas of 9.5 and
            # 6.6 min were cancelled by a 900 s budget that belonged to
            # nobody in particular).
            item["posted_at"] = time.monotonic()
            self.registry.track(progress_url, item)
            self._progress(f"       [SIM] {item['source']} posted "
                        f"sim={simulation_id(progress_url)} -> polling")
            # Count the alpha as simulated ONLY after POST succeeds (HTTP 2xx),
            # not when generate produces the expression.
            if self.progress_tracker:
                self.progress_tracker.update_simulated(1)
            # Poll THIS progress URL again. If the session dies while
            # polling, the guard re-logins once and polls the same URL, so
            # the alpha_id of the interrupted simulation is still recovered
            # instead of simulating it again.
            #
            # The budget of the poll is the REST of the life of THIS
            # simulation, counted from its own POST — not a budget shared by
            # the whole run. A shared budget is a budget relative to whoever
            # started the poll, so a simulation posted late is cut early
            # (measured 2026-11-19: two healthy alphas of 9.5 and 6.6 min
            # were cancelled by a deadline that belonged to the drain and not
            # to them). `SUBMIT_POLL_BUDGET_SECONDS` stays as the absolute
            # backstop of the loop itself.
            remaining = (item["posted_at"]
                         + const.SUBMIT_SIMULATION_DEADLINE_SECONDS
                         - time.monotonic())
            # Which deadline ended the poll: the life of this simulation, or
            # the backstop of the loop. The reason has to say it, or the
            # reader cannot tell a simulation that ran out of time from one
            # that the platform stopped answering.
            expired_by = ("its own deadline"
                          if remaining < const.SUBMIT_POLL_BUDGET_SECONDS
                          else "the poll budget")
            result = self.api.poll_simulation(
                progress_url,
                timeout=const.SUBMIT_POLL_TIMEOUT_SECONDS,
                budget=min(const.SUBMIT_POLL_BUDGET_SECONDS, max(remaining, 0.01)))
            if self.guard.dead:
                self.session_dead = True
                # The simulation is still running on the platform and the run
                # is over: nobody will ever poll it again. It is cancelled
                # here, so it does not hold one of the slots of the platform
                # for the rest of the day.
                self._abandon_simulation(progress_url, item,
                                        "session lost during polling")
                self._log({"alpha_id": None, "source": item["source"],
                           "error": self._session_dead_reason(
                               "session lost during polling — run stopped")})
                return
            if result["alpha_id"] is None:
                # The simulation ran on the server and produced no alpha. It
                # is NOT simulated again: that would create an extra alpha
                # and take another slot of the platform.
                #
                # The claim: whoever takes the simulation out of the registry
                # owns it and writes its row. Without this check the row
                # would be written twice — by this slot and by the run that
                # cancelled the simulation when the drain gave up.
                if not self.registry.complete(progress_url):
                    return
                # The simulation is over from the point of view of the
                # platform — either it is cancelled below, or it never held
                # a slot any more. The slot of the platform comes back.
                self._simulation_ended()
                if result.get("error") == "poll budget exceeded":
                    # The platform had the whole budget and the simulation is
                    # still not done — it is one of the ones the platform
                    # parks at `progress: 0.1` (measured 2026-11-17). The
                    # slot is taken back, and the simulation is cancelled on
                    # the platform: a simulation left in the platform's queue
                    # occupies one of its concurrency slots (the limit is 8)
                    # and makes every new simulation of the run pay for it
                    # with a 429. This is a SYSTEM error, not a verdict on
                    # the alpha — the expression is not what is wrong. But the
                    # simulation is GONE: it was deleted, it never produced
                    # an alpha, and tomorrow the run draws a NEW expression
                    # instead of retrying this one. So the row goes to
                    # the fail branch, like every row without an alpha_id.
                    status = self.api.cancel_simulation(progress_url)
                    reason = (f"Simulation expired by {expired_by} "
                              f"({const.SUBMIT_SIMULATION_DEADLINE_SECONDS}s since "
                              f"POST) — the platform did not finish in time, "
                              f"the simulation was cancelled (HTTP {status}). No alpha "
                              "was created; tomorrow a different expression will be generated "
                              "instead of retrying this alpha.")
                    outcome = "simulation_cancelled"
                elif result.get("error") == "timeout":
                    # The platform stopped answering the poll. The
                    # simulation keeps running on its side, so the alpha
                    # may still be born — it is a SYSTEM error, not a
                    # verdict on the alpha. But it holds a slot of the
                    # platform, and the run must not take a new payload while
                    # it does: the platform counts the simulations that are
                    # still in its queue, so a simulation left behind makes
                    # every new simulation of the run pay for it with a 429.
                    # So it is CANCELLED here: it never produced an alpha,
                    # and the row says so.
                    status = self.api.cancel_simulation(progress_url)
                    reason = ("Poll simulation timeout — the platform returned no result "
                              "in time. The simulation was cancelled on the platform "
                              f"(HTTP {status}) so it does not hold a platform slot: it "
                              "is still running there and will block new simulations of "
                              "the run with HTTP 429. No alpha was created; "
                              "this is a system error, not an alpha error.")
                    outcome = "simulation_cancelled"
                elif result.get("error") == "simulation gone (HTTP 404)":
                    # The simulation is gone from the platform: it was
                    # deleted (by the run that cancelled it, or by the
                    # platform itself). It never produced an alpha, so
                    # there is nothing to submit tomorrow — the row goes to
                    # the fail branch, like every other row without an
                    # alpha_id.
                    reason = ("Simulation is gone from the platform (HTTP 404) — it was "
                              "cancelled or cleaned up by the platform. No alpha was "
                              "created; tomorrow a different expression will be generated instead of "
                              "retrying this alpha.")
                    outcome = "simulation_cancelled"
                elif result.get("alive"):
                    # The platform did not answer the poll, and the
                    # simulation is still running there: it holds a slot of
                    # the platform. It is cancelled here for the same reason
                    # as the timeout above — a simulation left behind makes
                    # every new simulation of the run pay for it with a 429.
                    status = self.api.cancel_simulation(progress_url)
                    reason = (f"Platform returned no result for the simulation "
                              f"({result.get('error')}) — the simulation was cancelled on "
                              f"the platform (HTTP {status}) so it does not hold a platform "
                              "slot. No alpha was created; this is a system "
                              "error, not an alpha error.")
                    outcome = "simulation_cancelled"
                else:
                    reason = f"Simulation produced no alpha: {result.get('error')}"
                    outcome = "simulation_error"
                self._log({"alpha_id": None, "source": item["source"], "error": reason})
                with self._lock:
                    self.store.save_failure(item, simulated_at, reason, outcome=outcome)
                return
            # The claim: this slot owns the alpha it polled itself. When the
            # session died and the recovery sweep took the simulation over,
            # the sweep already owns it — the slot must not process it a
            # second time.
            if not self.registry.complete(progress_url):
                return
            # The simulation is over: the platform does not hold a slot for
            # it any more, so the slot of the platform comes back.
            self._simulation_ended()
            alpha_id = result["alpha_id"]
            self._process_completed(item, alpha_id, simulated_at)
            # If the session has just been refreshed successfully (guard.
            # refresh() returned True inside poll_simulation), this is the
            # moment to recover the running simulations.
            self._maybe_recover()
        except MeasurementError as exc:
            # The alpha exists but its measurement never came back: the
            # platform refused the GET or answered a body that is not the
            # alpha. It is a SYSTEM error, not a verdict on the alpha. Its
            # own outcome says so, so that the reader knows the alpha still
            # has to be measured tomorrow.
            self._log({"alpha_id": alpha_id, "source": item["source"], "error": str(exc)})
            with self._lock:
                self.store.save_failure(
                    item, simulated_at,
                    const.MEASUREMENT_ERROR_REASON.format(error=exc),
                    outcome="measurement_error", alpha_id=alpha_id)
        except Exception as exc:
            # The POST itself may have failed — the network, the session. The
            # reservation of the slot of the platform goes back, because
            # nothing was started.
            if not posted:
                # The POST failed without an answer: the network or the
                # session. It is not a refusal of the platform, so the wave
                # stays open.
                self._wave_post_answered(None, sent_at)
                self._release_post()
            # The alpha must not disappear: it gets a row of its own, with
            # the reason, so that "one row per alpha" holds even when the
            # platform or the network fails in an unexpected place.
            self._log({"alpha_id": alpha_id, "source": item["source"], "error": str(exc)})
            # A simulation that is still running on the platform is not
            # abandoned: it would hold one of its slots for the rest of the
            # day and every new simulation of the next run would pay for it
            # with a 429. It is deleted here.
            progress_url = item.get("progress_url")
            if progress_url is not None and alpha_id is None:
                if self._abandon_simulation(progress_url, item,
                                            f"unexpected exception: {exc}"):
                    # The row of the cancellation is the row of this alpha:
                    # it says why it is gone and that it never produced an
                    # alpha. Writing a second row would break "one row per
                    # alpha".
                    return
            # The measurement, when there is one: the alpha was measured and
            # the failure came later. The numbers are real, so the row
            # carries them.
            metrics = item.get("metrics")
            with self._lock:
                if alpha_id is None:
                    self.store.save_failure(item, simulated_at,
                                             f"Unexpected exception while processing the alpha: {exc}")
                else:
                    # The alpha exists on the platform, so this is a system
                    # error, not a verdict on the alpha: keep its id and put
                    # it in the fail branch with its own outcome (it has no
                    # verdict yet).
                    self.store.save_failure(item, simulated_at,
                                             f"Alpha was created but processing failed (system error): {exc}",
                                             outcome="measurement_error", alpha_id=alpha_id,
                                             metrics=metrics)

    def _abandon_simulation(self, progress_url, item, why):
        """Give up a simulation that is still running on the platform.

        The run is over (the session died, or an unexpected error broke the
        slot) and nobody will ever poll this simulation again. Walking away
        from it is the thing that causes the 429s: the simulation keeps
        running in the platform's queue and holds one of its concurrency
        slots (the limit is 8, measured on the platform 2026-11-26) for the
        rest of the day, and every new simulation of the next runs pays for
        it with a 429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED.

        So the simulation is DELETED here, and the slot of the platform comes
        back. The row of the alpha says the simulation was cancelled: it
        never produced an alpha, so there is nothing to submit tomorrow.

        The claim of the registry is taken first, so a slot that is polling
        the same simulation at this very moment does not write a second row
        for it.

        Returns True when this call wrote the row, False when somebody else
        owns the simulation and writes it.
        """
        if not self.registry.complete(progress_url):
            # Somebody else owns this simulation: it is writing its row.
            return False
        # The simulation is cancelled, so it does not hold a slot of the
        # platform any more.
        self._simulation_ended()
        status = self.api.cancel_simulation(progress_url)
        reason = (f"Simulation abandoned ({why}) — cancelled on the platform "
                  f"(HTTP {status}) so it does not hold a platform slot. No "
                  "alpha was created.")
        self._log({"alpha_id": None, "source": item.get("source"), "error": reason})
        with self._lock:
            self.store.save_failure(item, item.get("simulated_at"), reason,
                                    outcome="simulation_cancelled")
        return True

    def _run_poll(self, progress_url):
        """Poll a simulation that has been posted but is not finished.

        Used for the simulations that are still running on the server after
        a re-login, and for the ones a slot posted but could not finish
        polling.

        The poll uses `once=True` (a single poll) and not a poll until the
        end: a slot that waits until the simulation is done is occupied for
        the whole wait, while it could be doing something else. That
        simulation is polled again on the next round.
        """
        item = self.registry.get(progress_url)
        if item is None:
            # Already claimed and finished by another slot (or the recovery
            # sweep): nothing left to poll and no item to write a row for.
            # Polling on from here would process the same alpha twice.
            return
        if "items" in item:
            # A BATCH: it is polled with the multi machinery, and its
            # children are the alphas.
            self._run_poll_batch(progress_url, item)
            return
        result = self.api.poll_simulation(progress_url, once=True,
                                          timeout=const.SUBMIT_POLL_TIMEOUT_SECONDS)
        if self.guard.dead:
            self.session_dead = True
            # The session is gone and nobody will ever poll this simulation
            # again. It is deleted, so it does not hold one of the slots of
            # the platform for the rest of the day.
            self._abandon_simulation(progress_url, item, "session lost while polling")
            return
        if result.get("running"):
            # Still running: back onto the poll queue, tried again later.
            # Wait exactly the Retry-After the platform gave so the poll is
            # not too dense.
            self._progress(f"       [POLL] running sim={simulation_id(progress_url)} "
                        f"retry in {result.get('retry_after', const.SUBMIT_RETRY_WAIT_SECONDS)}s")
            self._enqueue_poll(progress_url)
            time.sleep(result.get("retry_after", const.SUBMIT_RETRY_WAIT_SECONDS))
            return
        # The claim: whoever removes the entry from the registry owns the
        # alpha. The recovery sweep and this poll can see the same finished
        # simulation at the same time — without the claim, the alpha would
        # be measured twice. `claim` returns the item it removed, so every
        # use below works with the claimed item, never with `None`.
        claimed = self.registry.claim(progress_url)
        if claimed is None:
            return
        item = claimed
        # The simulation is over from the point of view of the platform, so
        # the slot of the platform comes back.
        self._simulation_ended()
        if result["alpha_id"] is None:
            if result.get("alive"):
                # The simulation is still running there and holds a slot of
                # the platform. It is cancelled: a simulation left behind
                # makes every new simulation of the run pay for it with a
                # 429, and this one already failed to answer its poll.
                status = self.api.cancel_simulation(progress_url)
                reason = (f"Simulation returned no result when polled again "
                          f"({result.get('error')}) — cancelled on the platform "
                          f"(HTTP {status}) so it does not hold a platform slot. No "
                          "alpha was created.")
                outcome = "simulation_cancelled"
            else:
                reason = f"simulation failed: {result.get('error')}"
                outcome = "simulation_error"
            self._log({"alpha_id": None, "source": item["source"], "error": reason})
            with self._lock:
                self.store.save_failure(item, item.get("simulated_at"), reason,
                                        outcome=outcome)
            return
        self._process_completed(item, result["alpha_id"], item.get("simulated_at"))
        self._maybe_recover()

    def _run_poll_batch(self, progress_url, batch):
        """Poll a BATCH that has been posted but is not finished.

        The same shape as `_run_poll` of a single simulation: one poll, and
        the batch goes back onto the poll queue when it is still running.
        """
        result = self.api.poll_multi_simulation(
            progress_url, once=True, timeout=const.SUBMIT_POLL_TIMEOUT_SECONDS)
        if self.guard.dead:
            self.session_dead = True
            self._abandon_batch(progress_url, batch, "session lost while polling")
            return
        if result.get("running"):
            self._progress(f"       [POLL] batch running sim={simulation_id(progress_url)} "
                        f"retry in {result.get('retry_after', const.SUBMIT_RETRY_WAIT_SECONDS)}s")
            self._enqueue_poll(progress_url)
            time.sleep(result.get("retry_after", const.SUBMIT_RETRY_WAIT_SECONDS))
            return
        if not self.registry.complete(progress_url):
            return
        self._simulation_ended()
        self._batch_ended(batch)
        if not result.get("children"):
            reason = (f"Batch returned no result when polled again "
                      f"({result.get('error')}) — no alpha was created.")
            for item in batch["items"]:
                self._log({"alpha_id": None, "source": item["source"], "error": reason})
                with self._lock:
                    self.store.save_failure(item, batch.get("simulated_at"), reason,
                                            outcome="simulation_error")
            return
        self._process_batch_children(batch, result["children"],
                                     batch.get("simulated_at"))
        self._maybe_recover()

    # -- 3. The recovery after a dead session --------------------------------

    def _maybe_recover(self):
        """If the session has just been refreshed successfully → recover in-flight.

        The flag `just_refreshed` is set by the guard. It has to be cleared
        after it is handled, so the recovery does not run twice. The
        clearing happens under the lock of the dispatcher: three slots can
        reach this point at the same moment after the re-login, and only one
        of them may start the sweep.
        """
        with self._lock:
            if not self.guard.just_refreshed:
                return
            self.guard.just_refreshed = False
            self._recovered = True
        self._recover_inflight()

    def _recover_inflight(self):
        """After a successful re-login: scan the running simulations again.

        Every simulation still in the registry is polled again with the new
        session:
        - Done (Retry-After == 0, an `alpha` is there) → take the alpha_id,
          the measurement, store the result, and mark the reverse when the
          sharpe is below the threshold.
        - Still running (Retry-After above 0) → do NOT block: the
          progress_url goes onto the poll queue so any free slot can
          continue polling it.
        - Failed (status ERROR, alpha == 0) → write the error record, do
          not simulate it again.

        This function does not block the dispatching of new payloads: it
        returns right after the classification, and the "still running" part
        is pushed onto the poll queue.
        """
        for item in self.registry.pending_items():
            progress_url = item.get("progress_url")
            if progress_url is None:
                continue
            if "items" in item:
                # A BATCH: it is polled with the multi machinery.
                self._recover_batch(progress_url, item)
                continue
            result = self.api.poll_simulation(progress_url, once=True,
                                              timeout=const.SUBMIT_POLL_TIMEOUT_SECONDS)
            if result.get("running"):
                # Still running → onto the poll queue, it does not block the
                # other slots.
                self._enqueue_poll(progress_url)
                continue
            # The claim: the slot that owns the poll of this simulation
            # removes it from the registry, so the alpha is processed once.
            # A slot that is polling the same simulation at the same time
            # loses the claim and does nothing.
            if not self.registry.complete(progress_url):
                continue
            # The simulation is over from the point of view of the platform,
            # so the slot of the platform comes back.
            self._simulation_ended()
            if result["alpha_id"] is None:
                if result.get("alive"):
                    # The simulation is still running there and holds a slot
                    # of the platform. It is cancelled, for the same reason
                    # as everywhere else: a simulation left behind makes
                    # every new simulation of the run pay for it with a 429.
                    status = self.api.cancel_simulation(progress_url)
                    reason = (f"Simulation returned no result after re-login "
                              f"({result.get('error')}) — cancelled on the platform "
                              f"(HTTP {status}) so it does not hold a platform slot. No "
                              "alpha was created.")
                    outcome = "simulation_cancelled"
                else:
                    reason = f"recovered simulation failed: {result.get('error')}"
                    outcome = "simulation_error"
                self._log({"alpha_id": None, "source": item["source"], "error": reason})
                with self._lock:
                    self.store.save_failure(item, item.get("simulated_at"), reason,
                                            outcome=outcome)
                continue
            # Done → take the result like any other alpha.
            self._process_completed(item, result["alpha_id"], item.get("simulated_at"))

    def _recover_batch(self, progress_url, batch):
        """Take over a BATCH after a re-login.

        The same three cases as a single simulation: done (the children are
        polled and the alphas that exist are measured), still running (the
        batch goes back onto the poll queue) and failed (every alpha of the
        batch gets its row).
        """
        result = self.api.poll_multi_simulation(
            progress_url, once=True, timeout=const.SUBMIT_POLL_TIMEOUT_SECONDS)
        if result.get("running"):
            self._enqueue_poll(progress_url)
            return
        if not self.registry.complete(progress_url):
            return
        self._simulation_ended()
        self._batch_ended(batch)
        if not result.get("children"):
            reason = (f"Batch returned no result after re-login "
                      f"({result.get('error')}) — no alpha was created.")
            for item in batch["items"]:
                self._log({"alpha_id": None, "source": item["source"], "error": reason})
                with self._lock:
                    self.store.save_failure(item, batch.get("simulated_at"), reason,
                                            outcome="simulation_error")
            return
        self._process_batch_children(batch, result["children"],
                                     batch.get("simulated_at"))

    # -- 4. The decision on a finished alpha ---------------------------------

    def _attach_description(self, alpha_id, item):
        """Put the description of the alpha on the platform.

        The description is attached to every alpha that is KEPT — the ones
        whose metrics could not be read, so they are measured again on
        another day — because those are read again on another day, and
        whoever opens the alpha has to see what it is about. An alpha that
        is written off (|sharpe| below the threshold) is never read again,
        so it is not touched.

        The measurement was taken BEFORE the PATCH, so the description is
        put back into it: the local snapshot in results/alphas/ has to
        show the same description as the platform, or the two contradict
        each other.
        """
        description = item.get("description")
        if not description:
            return
        self.api.patch_description(alpha_id, description)
        metrics = item.get("metrics")
        if metrics is not None:
            raw = metrics.get("raw")
            if isinstance(raw, dict):
                raw.setdefault("regular", {})["description"] = description

    def _process_completed(self, item, alpha_id, simulated_at=None):
        """Process an alpha that has an alpha_id: measure → decide → store.

        Used for the alpha that just simulated and for the alpha recovered
        after a re-login — the two only differ in where the alpha_id comes
        from, the rest is exactly the same.

        `simulated_at` is the moment we posted /simulations. For an alpha
        recovered after a dead session that moment lies in an earlier run, so
        it can be None — then `save_results` takes the current time, and the
        platform's `alpha_created_at` is the reference to compare it with.

        The decision branches:
          broken metrics              → fail branch (a system error)
          |sharpe| < threshold        → fail branch (below the threshold)
          |sharpe| >= threshold       → potential (the candidate branch)

        The two modes that follow the platform (`regular`, `theme-regular`,
        `spa-regular`) insert two more branches between the sharpe and the
        candidate: the fitness and the turnover of the platform. The mode
        `theme` does not — it is a threshold pool, not a submission list.

        Every alpha that has an `alpha_id` leaves a line in the evolve
        ledger, whatever the branch was — except an alpha of `spa-regular`,
        which is a blend of what the store already holds and teaches the
        cache of the draw nothing (see `_write_ledger`). The `finally` block
        writes the line, so the line is written exactly once on every path
        out of this method.
        """
        outcome = "unknown"
        metrics = None
        try:
            try:
                metrics = self.api.fetch_alpha(alpha_id)
            except MeasurementError as exc:
                # The measurement never came back. The alpha exists but is
                # unmeasured, so there is nothing to decide about it — it goes
                    # to the fail branch with its own outcome, which says "not
                # measured yet" and not "measured and blocked".
                # It is KEPT, so it carries its description: it is read again
                # on another day, and whoever opens it has to see what it is.
                self._attach_description(alpha_id, item)
                self._log({"alpha_id": alpha_id, "source": item["source"],
                           "error": str(exc)})
                with self._lock:
                    self.store.save_failure(
                        item, simulated_at,
                            const.MEASUREMENT_ERROR_REASON.format(error=exc),
                        outcome="measurement_error", alpha_id=alpha_id)
                    outcome = "measurement_error"
                    return outcome
            sharpe = metrics["sharpe"]
            turnover = metrics["turnover"]
            # The measurement is put on the item so that a failure AFTER this
            # point still writes the numbers it obtained: an alpha written down
            # with empty numbers reads as an alpha the platform never measured,
            # which is a different thing from an alpha whose processing failed
            # after it was measured.
            item["metrics"] = metrics

            # -- 0. A broken measurement. A NaN sharpe compares False with every
            # threshold, so it would slip through the sharpe test and be written
            # down as a good alpha. A missing turnover means the platform answered
            # with an incomplete measurement. Neither is a verdict on the alpha, so
            # the alpha is KEPT: it goes to the fail branch with its own
            # outcome, to be measured again.
            broken_metrics = is_broken_metrics(sharpe, turnover)
            if broken_metrics:
                self._attach_description(alpha_id, item)
                reason = const.BROKEN_METRICS_REASON
                with self._lock:
                    row = self.store.save_results(metrics, item["source"], item["scope"],
                                                  item["expression"], "measurement_error",
                                                  simulated_at=simulated_at, reason=reason,
                                                  operator_count=item.get("operator_count"),
                                                  operator_count_effective=item.get("operator_count_effective"),
                                                  sources=item.get("sources"))
                self._log(row)
                outcome = "measurement_error"
                return outcome


            # -- SPA. Independent of the mode verdict below: past the SPA bar
            # the alpha is copied into SPAlphas/ whatever the mode decides.
            # It stands after the broken-metrics check, so an incomplete
            # measurement is never stored as a SPA row.
            #
            # The counts are handed down because the bar of the store asks for
            # the shape of the book as well as the sharpe: `SPA_MIN_LEGS` rows
            # are blended two at a time, so a thin or one-sided leg would be
            # blended into every alpha built from it. The fitness of the two
            # halves is handed down for the same reason: a leg that only holds
            # on the whole sample is blended into every alpha built from it.
            #
            # A run of `spa-regular` does NOT write back: its alphas are
            # blends of what the store already holds, so storing them again
            # would let the store feed itself — the next run would blend a
            # blend of a blend.
            if self.mode != const.SPA_MODE:
                self.spa_store.append(item["scope"], sharpe, metrics.get("fitness"),
                                      item["expression"],
                                      long_count=metrics.get("long_count"),
                                      short_count=metrics.get("short_count"),
                                      fitness_train=metrics.get("fitness_train"),
                                      fitness_test=metrics.get("fitness_test"))

            # -- 1a. The SHAPE OF THE BOOK. Every mode asks for it, before the
            # sharpe: an alpha whose book is too thin on one side, or whose
            # counts the platform did not measure, is not a candidate of any
            # mode. It stands before the sharpe gate on purpose — a one-sided
            # alpha with a strong sharpe is not "an alpha at the threshold",
            # it is an alpha that cannot be traded as drawn.
            long_count = metrics.get("long_count")
            short_count = metrics.get("short_count")
            if not const.book_counts_pass(long_count, short_count):
                self._attach_description(alpha_id, item)
                reason = (f"longCount = {long_count} and shortCount = "
                          f"{short_count} do not both reach the floor of "
                          f"{const.COUNT_FLOOR} positions, so the book is too "
                          f"thin on one side to be a candidate of any mode.")
                with self._lock:
                    row = self.store.save_results(
                        metrics, item["source"], item["scope"], item["expression"],
                        "count_below_floor", simulated_at=simulated_at, reason=reason,
                        operator_count=item.get("operator_count"),
                        operator_count_effective=item.get("operator_count_effective"),
                        sources=item.get("sources"))
                self._log(row)
                outcome = "count_below_floor"
                return outcome

            # -- 1a-bis. The BALANCE of the book. Both sides are thick enough,
            # but they can be lopsided: a book of 900 long and 250 short is a
            # book that bets one way. It is not a candidate of any mode either,
            # and it is judged on the same counts, before the sharpe.
            if not const.book_is_balanced(long_count, short_count):
                self._attach_description(alpha_id, item)
                low, high = const.SPA_BALANCE_BAND
                reason = (f"longCount = {long_count} and shortCount = "
                          f"{short_count} give a long/short ratio outside "
                          f"[{low}, {high}], so the book is lopsided to one "
                          f"side and is not a candidate of any mode.")
                with self._lock:
                    row = self.store.save_results(
                        metrics, item["source"], item["scope"], item["expression"],
                        "balance_out_of_band", simulated_at=simulated_at, reason=reason,
                        operator_count=item.get("operator_count"),
                        operator_count_effective=item.get("operator_count_effective"),
                        sources=item.get("sources"))
                self._log(row)
                outcome = "balance_out_of_band"
                return outcome

            # -- 1. The mode `theme` is the threshold pool of the Power Pool: it
            # asks nothing but the sharpe. The two modes that follow the platform
            # ask three things, and the FIRST of them is not a threshold at all:
            # the platform has to have measured the fitness. A fitness the
            # platform did not measure is a GAP OF THE MEASUREMENT, not a
            # verdict on the alpha — `abs(None)` raises, and an alpha that was
            # never measured is neither a candidate nor a failure.
            #
            # The guard stands BEFORE the sharpe on purpose: an alpha whose
            # sharpe is 0.0 because the platform could not measure anything
            # (the shape of the alphas the platform creates when it cannot
            # backtest the expression) is not an alpha below the threshold — it
            # is an alpha nobody measured. Measured on the archive: 5 alphas of
            # the routes that follow the platform are in this shape, and without
            # the guard they would be counted as "below the threshold".
            if self.mode in const.PLATFORM_THRESHOLD_MODES:
                if metrics.get("fitness") is None:
                    self._attach_description(alpha_id, item)
                    with self._lock:
                        row = self.store.save_results(
                            metrics, item["source"], item["scope"], item["expression"],
                            "fitness_unmeasured", simulated_at=simulated_at,
                            reason=const.FITNESS_UNMEASURED_REASON,
                            operator_count=item.get("operator_count"),
                            operator_count_effective=item.get("operator_count_effective"),
                            sources=item.get("sources"))
                    self._log(row)
                    outcome = "fitness_unmeasured"
                    return outcome

            # -- 2. Below the threshold ⇒ it is not a candidate.
            # The comparison is on `abs(sharpe)` in the regions that can be
            # traded both ways: the sign of the sharpe says which way the
            # alpha bets, not how strong it is. A sharpe of -2.5 is as
            # strong a signal as a sharpe of +2.5, so both are candidates.
            # CHN is the exception (see `const.SIGNED_REWARD_REGIONS`): there
            # a wrong-signed alpha cannot be negated and traded the other
            # way, so it is compared with its SIGNED sharpe and a losing
            # alpha of CHN is not a candidate.
            # A sharpe the platform did not give (None) is not a candidate either.
            # The threshold is the one of the mode of the run, and the region
            # matters for the modes that follow the platform: see
            # `const.MODE_SHARPE_THRESHOLDS` and
            # `const.MODE_SHARPE_THRESHOLDS_BY_REGION`.
            delay = item["scope"]["delay"]
            region = item["scope"]["region"]
            threshold = const.sharpe_threshold(self.mode, delay, region=region)
            if not const.clears_threshold(sharpe, threshold, region):
                with self._lock:
                    row = self.store.save_results(metrics, item["source"], item["scope"],
                                                  item["expression"], "sharpe_below_threshold",
                                                  simulated_at=simulated_at,
                                                  operator_count=item.get("operator_count"),
                                                  operator_count_effective=item.get("operator_count_effective"),
                                                  sources=item.get("sources"))
                self._log(row)
                outcome = "sharpe_below_threshold"
                return outcome

            # -- 3. The two modes that follow the platform are judged by the
            # platform's own numbers, not by the sharpe alone: the fitness and
            # the turnover have to clear their limits too. The limits are read
            # from the payload of the alpha (`is.checks[]`), so they are the
            # thresholds the platform applies to THIS alpha — the region and
            # the delay decide them (the turnover cap of IND is 0.4, not 0.7).
            #
            # The mode `theme` does not come here: it is the threshold pool of
            # the Power Pool, and the Power Pool is exempt from fitness and
            # from the turnover band.
            if self.mode in const.PLATFORM_THRESHOLD_MODES:
                verdict = self._platform_gate(metrics, item)
                if verdict is not None:
                    outcome, reason = verdict
                    with self._lock:
                        row = self.store.save_results(metrics, item["source"], item["scope"],
                                                      item["expression"], outcome,
                                                      simulated_at=simulated_at, reason=reason,
                                                      operator_count=item.get("operator_count"),
                                                      operator_count_effective=item.get("operator_count_effective"),
                                                      sources=item.get("sources"))
                    self._log(row)
                    return outcome

            # -- 3b. The STABILITY of the measurement. `is` is the whole
            # backtest and `train`/`test` are its two halves; an alpha whose
            # overall fitness is good but whose halves disagree worked in one
            # part of the history only. Both halves have to clear
            # `FITNESS_TRAIN_TEST_FLOOR` (see its comment for the signed /
            # magnitude convention and for the unmeasured case).
            #
            # Every mode asks for it, `theme` included: it is not a platform
            # bar but a property of the measurement itself.
            unstable = self._stability_gate(metrics, item)
            if unstable is not None:
                outcome, reason = unstable
                with self._lock:
                    row = self.store.save_results(metrics, item["source"], item["scope"],
                                                  item["expression"], outcome,
                                                  simulated_at=simulated_at, reason=reason,
                                                  operator_count=item.get("operator_count"),
                                                  operator_count_effective=item.get("operator_count_effective"),
                                                  sources=item.get("sources"))
                self._log(row)
                return outcome

            # -- 4. The SHAPE of the alpha. The mode `theme` is the mode of the
            # Power Pool Alpha, and a Power Pool candidate has to have the shape
            # of a Power Pool Alpha: at most 8 operators (the backfill operators
            # are free — see `ExpressionBuilder.effective_operator_count`) and at
            # most 3 unique data fields (the builtin grouping fields do not
            # count). The alpha may have a good sharpe and still not be a Power
            # Pool candidate, so the check stands between the sharpe and the
            # candidate branch.
            #
            # The two other modes have no shape of their own: they follow the
            # route Regular, which counts no operator and no field.
            #
            # A count the item does not carry is NOT a violation: the alpha may
            # come from the recovery sweep, which reads the alphas of an earlier
            # run and has no profile to count from.
            shape = self._pp_shape_violation(item)
            if shape is not None:
                with self._lock:
                    row = self.store.save_results(metrics, item["source"], item["scope"],
                                                  item["expression"], "pp_shape_violation",
                                                  simulated_at=simulated_at, reason=shape,
                                                  operator_count=item.get("operator_count"),
                                                  operator_count_effective=item.get("operator_count_effective"),
                                                  sources=item.get("sources"))
                self._log(row)
                outcome = "pp_shape_violation"
                return outcome

            # -- 5. |sharpe| clears the threshold. The alpha is written down in
            # the file the operator opens to pick what to submit by hand. The
            # project does NOT submit: the operator does that on the web.
            #
            # The reason of the candidate carries the results of the checks of
            # the platform that the project does NOT gate on (the weight test,
            # the sub-universe test, the IS ladder): they are in the payload
            # already, and the operator reads them on the web when it tunes
            # the alpha by hand. A candidate whose platform checks are mostly
            # FAIL has to be visible as such from the CSV alone.
            self._attach_description(alpha_id, item)
            reason = const.OUTCOME_REASON["potential"]
            free = const.free_check_results(metrics.get("checks"))
            if free:
                reason = f"{reason} Platform checks: {free}."
            # The platform compares the SIGNED fitness, the project compares its
            # magnitude. An alpha with a negative fitness is a candidate here and
            # a FAIL there, so the row has to say it: the operator opens the
            # alpha on the web and sees a red check.
            if const.check_result(metrics.get("checks"), "LOW_FITNESS") == "FAIL":
                reason = f"{reason} {const.NEGATIVE_FITNESS_HINT}"
            with self._lock:
                row = self.store.save_results(metrics, item["source"], item["scope"],
                                              item["expression"], "potential",
                                              simulated_at=simulated_at, reason=reason,
                                              operator_count=item.get("operator_count"),
                                              operator_count_effective=item.get("operator_count_effective"),
                                              sources=item.get("sources"))
            self._log(row)
            outcome = "potential"
            return outcome
        finally:
            self._write_ledger(item, metrics, outcome, alpha_id, simulated_at)

    def _write_ledger(self, item, metrics, outcome, alpha_id, simulated_at=None):
            """Write the line of one alpha into the evolve ledger.

            The ledger is the only thing that carries what an alpha taught back
            to the next draw, so a line is written for EVERY alpha that has an
            `alpha_id` — including the alphas that failed, with the outcome
            that says what happened. Their absence would be information too:
            a dataset that keeps producing broken alphas is a fact worth seeing.

            The line holds the RAW metrics, not a score: the score is computed
            when the ledger is read, so the normalisation can change without
            invalidating the file.

            The write happens under the lock of the dispatcher, so two slots
            never interleave a line.

            `metrics` is None for an alpha that was never measured; the line
            then says so, and the fields it read are still recorded — they are
            a fact about the draw, not about the measurement.

            A run of `spa-regular` writes NO line at all, and the guard is
            here rather than at each caller: the cache of the draw is
            updated from this method, so one return keeps the ledger and the
            weights table free of alphas the mode did not draw from fields.
            """
            if self.mode == const.SPA_MODE:
                return
            if not alpha_id:
                return
            fields = item.get("data_fields") or []
            # The fields are deduplicated by dataset: an alpha that reads two
            # fields of one dataset gives that dataset ONE vote, not two. The
            # key is (datasetid, type), because the same dataset id carries
            # two disjoint sets of fields in MATRIX and in VECTOR.
            seen = set()
            unique = []
            repeats = []
            for field in fields:
                dataset = field.get("datasetid")
                if dataset is None:
                    continue
                key = (str(dataset), str(field.get("type")))
                if key in seen:
                    repeats.append(str(field.get("fieldid")))
                    continue
                seen.add(key)
                unique.append({
                    "fieldid": field.get("fieldid"),
                    "datasetid": str(dataset),
                    "categoryid": field.get("categoryid"),
                    "subcategoryid": field.get("subcategoryid"),
                    "type": field.get("type"),
                    "dataset_valueScore": field.get("dataset_valueScore"),
                })
            scope = item.get("scope") or {}
            settings = item.get("settings") or {}
            metrics = metrics or {}
            row = {
                "alpha_id": alpha_id,
                "simulated_at": simulated_at or datetime.now(const.TZ).isoformat(
                    timespec="seconds"),
                "mode": self.mode,
                "outcome": outcome,
                "region": scope.get("region"),
                "delay": scope.get("delay"),
                "universe": scope.get("universe"),
                "decay": settings.get("decay"),
                "neutralization": settings.get("neutralization"),
                "truncation": settings.get("truncation"),
                "settings": {
                    "decay": settings.get("decay"),
                    "neutralization": settings.get("neutralization"),
                    "truncation": settings.get("truncation"),
                },
                "fields": unique,
                "repeat_fields": repeats,
                "sharpe": metrics.get("sharpe"),
                "fitness": metrics.get("fitness"),
                "turnover": metrics.get("turnover"),
                "returns": metrics.get("returns"),
                "drawdown": metrics.get("drawdown"),
                "margin": metrics.get("margin"),
                "long_count": metrics.get("long_count"),
                "short_count": metrics.get("short_count"),
                "fitness_train": metrics.get("fitness_train"),
                "fitness_test": metrics.get("fitness_test"),
                "checks": metrics.get("checks") or [],
                "arm": item.get("arm") or "weighted",
            }
            # The encoded `(role, semantics, horizon_bucket)` states of the
            # expression in post-order go into their own monthly ledger.
            operator_row = {
                "alpha_id": alpha_id,
                "simulated_at": row.get("simulated_at"),
                "mode": row.get("mode"),
                "outcome": outcome,
                "region": row.get("region"),
                "delay": row.get("delay"),
                "universe": row.get("universe"),
                "arm": row.get("arm"),
                "sharpe": row.get("sharpe"),
                "fitness": row.get("fitness"),
                "turnover": row.get("turnover"),
                "long_count": row.get("long_count"),
                "short_count": row.get("short_count"),
                "fitness_train": row.get("fitness_train"),
                "fitness_test": row.get("fitness_test"),
                "checks": row.get("checks"),
                "operator_chain": item.get("operator_chain"),
            }
            # The ledger line is written under the lock of the dispatcher, so
            # two slots never interleave a line. The CACHE is NOT: the write
            # of the cache is a file rewrite of the whole table, and holding
            # the lock across it makes every other slot wait for the disk.
            # The cache is written under its own lock, and only the last
            # writer of a burst pays for the write (see `_flush_cache`).
            with self._lock:
                append_ledger_row(row)
                ensure_operators_ledger()
                append_operators_ledger_row(operator_row)
            self._update_cache(row)
            self._update_transition_cache(operator_row)

    def _update_cache(self, row):
        """Teach the cache of the draw what this alpha was worth.

        The ledger is the RECORD; the cache is the STATE the draw reads. The
        cache is updated HERE, next to the ledger write, because this is the
        one place that knows what the platform measured.

        A mode that EXPLOITS the weights never teaches anything: the table
        it reads is the table another run left behind, and a run that wrote
        its own alphas into it would answer its own question — the table
        would drift towards whatever the last run happened to draw.

        Only an alpha that was MEASURED teaches anything. An alpha nobody
        measured says nothing about its datasets. The alphas the platform
        could not measure properly — a sharpe above the cap, a turnover
        above the band of the platform — have no reward at all, and so they
        are left out here as well: they are facts about the configuration,
        not about the data.

        Only an alpha of the UNIFORM arm teaches anything: the uniform arm
        is the only part of the ledger the mechanism did not select itself,
        so it is the only part that can say what the data of a cell was
        worth without answering its own question.

        The reward that goes into the cache is the RAW reward of the alpha
        — the distance between its sharpe and the threshold `r` of its
        mode, delay and region, plus the bonus of its fitness and of its
        turnover, minus the two book penalties of its long and short counts
        and the stability penalty of its train and test fitness
        (`Functions/evolve/scoring.py`). No baseline is subtracted, so an
        alpha teaches the cache
        as soon as it is measured: a baseline would need more than one
        sample of a cell, so the first alpha of a cell would teach nothing
        and the cache would stay empty for a long time. The raw reward
        says on its own how far the alpha went past the line the mode
        drew.

        Because the reward is raw, it does not depend on WHEN the alpha
        was measured: two alphas of the same cell are measured against
        the same threshold whichever of them came first.

        The threshold `r` is stored with every row, so a row of the file
        says on its own which scale its rewards live on.
        """
        if self.cache is None:
            return
        if self.mode in const.EXPLOIT_MODES:
            return
        if row.get("arm") != "uniform":
            return
        reward = reward_of(row)
        if reward is NO_REWARD:
            return
        with self._cache_lock:
            self.cache.observe_alpha(row, reward, threshold_of(row))
            self._cache_dirty = True
            now = time.monotonic()
            if now - self._cache_written_at >= const.SUBMIT_CACHE_WRITE_DEBOUNCE_SECONDS:
                self.cache.write()
                self._cache_written_at = now
                self._cache_dirty = False

    def _update_transition_cache(self, row):
        """Teach the operator-chain cache one measured `uniform` alpha.

        The gate is the same as `WeightCache`: `regular` only, `uniform` arm
        only, and a reward must exist. `theme`, `theme-regular` and
        `spa-regular` never touch the cache or its file.
        """
        if (self.transition_cache is None
                or self.mode in const.EXPLOIT_MODES
                or self.mode == const.SPA_MODE
                or row.get("arm") != "uniform"):
            return
        reward = reward_of(row)
        if reward is NO_REWARD:
            return
        with self._cache_lock:
            self.transition_cache.observe_chain(
                row.get("operator_chain"), reward, threshold_of(row),
                row.get("region"), row.get("delay"),
            )
            self._transition_dirty = True

    def _flush_cache(self):
        """Write the cache of the draw, if anything is pending.

        The write is DEBOUNCED during the run: the cache is rewritten in
        full after every alpha, and a run that measures eight alphas in a
        minute would rewrite the whole table eight times for one batch of
        measurements. The write happens at most once per
        `SUBMIT_CACHE_WRITE_DEBOUNCE_SECONDS`, and the alphas that arrived
        in between are all in the file that is written at the end of the
        window — the file is a snapshot of a known state, never a log.

        The cost of the debounce is that a run killed in the middle of a
        window loses the alphas of that window. The ledger has them: the
        cache is rebuilt from the ledger when it is missing.
        """
        if self.cache is None and self.transition_cache is None:
            return
        with self._cache_lock:
            if self.cache is not None and self._cache_dirty:
                self.cache.write()
                self._cache_dirty = False
            if (self.transition_cache is not None and self._transition_dirty
                    and self.mode not in const.EXPLOIT_MODES
                    and self.mode != const.SPA_MODE):
                self.transition_cache.write()
            self._cache_written_at = time.monotonic()
            self._cache_dirty = False
            self._transition_dirty = False

    def _platform_gate(self, metrics, item):
        """Why the alpha is not a candidate of the platform's route, or None.

        The route Regular of the platform asks three things of an alpha
        (BRAIN Consultant, section 1 — Regular D1 / D0):

        - `|Sharpe|` clears the `LOW_SHARPE` limit — checked by the
          caller, before this;
        - `|Fitness|` clears the `LOW_FITNESS` limit — 1.0 on delay 1 and
          1.5 on delay 0;
        - the turnover sits between the `LOW_TURNOVER` limit (1 %) and the
          `HIGH_TURNOVER` limit (70 %, and 40 % in IND).

        The comparison is on `abs(fitness)` in the regions that can be
        traded both ways, and on the SIGNED fitness in the regions of
        `const.SIGNED_REWARD_REGIONS` (CHN), the same convention as the
        sharpe. The sign says which way the alpha bets, not how strong it
        is — except in CHN, where a wrong-signed alpha cannot be negated
        and traded the other way, so a losing alpha of CHN is not a
        candidate. The platform itself compares the signed value, so a
        negative fitness is a FAIL there — the row of the candidate says
        so in its reason, so the reader sees it before opening the alpha.

        A fitness the platform did not measure (`None`, with `LOW_FITNESS`
        = ERROR) is NOT a verdict on the alpha: the platform created it and
        could not measure it. That case is decided by the caller, before
        the sharpe — see the guard in `_process_completed`.

        Returns the (outcome, reason) of the failure, or None when the
        alpha clears all three.
        """
        checks = metrics.get("checks")
        delay = item["scope"]["delay"]
        region = item["scope"]["region"]
        fitness = metrics.get("fitness")
        fitness_limit = const.fitness_threshold(checks, delay)
        if not const.clears_threshold(fitness, fitness_limit, region, strict=True):
            shown = fitness if region in const.SIGNED_REWARD_REGIONS else abs(fitness)
            return ("fitness_below_threshold",
                    f"Fitness = {shown:.4f} does not clear the "
                    f"platform threshold (`LOW_FITNESS` = {fitness_limit}), so it is not "
                    f"eligible as a candidate.")
        turnover = metrics.get("turnover")
        low, high = const.turnover_band(checks, region)
        if not (low < turnover < high):
            return ("turnover_out_of_band",
                    f"Turnover = {turnover:.4f} is outside the platform band "
                    f"(`LOW_TURNOVER` = {low} < turnover < `HIGH_TURNOVER` = "
                    f"{high}), so it is not eligible as a candidate.")
        return None

    def _stability_gate(self, metrics: dict[str, Any], item: dict[str, Any]) -> tuple[str, str] | None:
        """Why the alpha is not stable across `train` and `test`, or None.

        `is` is the whole backtest, `train` and `test` its two halves. Both
        halves have to clear `const.FITNESS_TRAIN_TEST_FLOOR`:

        - `abs(fitness)` in the regions that can be traded both ways,
        - the SIGNED `fitness` in `const.SIGNED_REWARD_REGIONS` (CHN),

        the same convention `clears_threshold` follows for the sharpe.

        A fitness the platform did not give fails: an unmeasured half is not
        a passing one. This is asked AFTER the platform gate, so an alpha
        whose whole measurement is missing is already reported as
        `fitness_unmeasured` by the three modes that ask it, and the `theme`
        mode is the only one that can meet a missing half here.

        Returns the (outcome, reason) of the failure, or None when both
        halves clear the floor.
        """
        region = item["scope"]["region"]
        floor = const.FITNESS_TRAIN_TEST_FLOOR
        for part in ("train", "test"):
            value = metrics.get(f"fitness_{part}")
            if not const.clears_threshold(value, floor, region, strict=True):
                shown = value if region in const.SIGNED_REWARD_REGIONS else (
                    abs(value) if value is not None else None)
                return (f"fitness_{part}",
                        f"The {part} fitness = {shown} does not clear the "
                        f"stability floor of {floor} "
                        f"({'signed' if region in const.SIGNED_REWARD_REGIONS else '|fitness|'}), "
                        f"so the alpha is not stable across the two halves of its "
                        f"backtest and is not a candidate.")
        return None

    def _pp_shape_violation(self, item):
        """Why the alpha is not a Power Pool candidate, or None when it is.

        The shape of a Power Pool Alpha (BRAIN Consultant, "Power Pool
        Alpha", section 3.1):

        - at most 8 operators, counting every use of an operator and
          EXEMPTING `ts_backfill` and `group_backfill`;
        - at most 3 unique MATRIX and VECTOR data fields, the grouping
          fields not counting — neither the builtin ones (`country`,
          `industry`, `subindustry`, `currency`, `market`, `sector`,
          `exchange`) nor the GROUP field the group operators group by.

        Only the mode `theme` has this shape: it is the mode of the Power
        Pool. The other two modes follow the route Regular.

        Returns None when the alpha has the shape, and when the counts are
        not known — a count that is missing is not a violation, it is an
        absence of information.
        """
        if self.mode != "theme":
            return None
        budget = const.OPERATOR_LIMIT_BY_MODE["theme"]
        effective = item.get("operator_count_effective")
        if effective is not None and effective > budget:
            return (f"|Sharpe| clears the theme-mode threshold but the expression uses "
                    f"{effective} effective operators (Power Pool limit: {budget}) "
                    f"— not a Power Pool candidate.")
        fields = item.get("unique_data_fields")
        if fields is not None and fields > const.PP_MAX_DATA_FIELDS:
            return (f"|Sharpe| clears the theme-mode threshold but the expression reads "
                    f"{fields} unique MATRIX/VECTOR data fields (Power Pool limit: "
                    f"{const.PP_MAX_DATA_FIELDS}) — not a Power Pool candidate.")
        return None
    # -- 5. The log of the run ------------------------------------------------

    def _log(self, record):
        """Write one JSON line into the history file.

        The file is appended, each line is an alpha that was processed (or
        a failure). That way a killed run still keeps the alphas that have
        an alpha_id.

        The trace line is also written to `measured_trace.log` and printed
        through the progress bar: the outcome of every alpha, with the file
        it landed in. Without it a long run is a black box — the reader
        only sees the final CSVs, and cannot tell which branch was taken
        while the run was happening.
        """
        with self._lock:
            self.measured_log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.measured_log_path.open("a") as f:
                f.write(json.dumps(record, default=str) + "\n")
            line = self._outcome_line(record)
            if line:
                self._trace_line(line)
        if line:
            self._write(line)

    def _outcome_line(self, record):
        """One line per alpha: its id, its sharpe, its outcome, its file.

        The order is the reading order of the report: which alpha, how good
        it was, what was decided about it, and where the decision was
        written down.
        """
        outcome = record.get("outcome")
        if outcome is None:
            # Not a verdict on an alpha: a failure of the run itself.
            error = record.get("error")
            if error:
                # The alpha is named when there is one: without it the
                # reader cannot tell WHICH alpha the failure was about.
                alpha_id = record.get("alpha_id") or "-"
                sharpe = record.get("sharpe")
                try:
                    sharpe_str = "None" if sharpe is None else f"{float(sharpe):.3f}"
                except (TypeError, ValueError):
                    sharpe_str = str(sharpe)
                source = record.get("source", "")
                source_str = f" ({source})" if source else ""
                return (f"       [ERROR] {alpha_id} sharpe={sharpe_str}"
                        f"{source_str}: {error}")
            return None
        alpha_id = record.get("alpha_id") or "-"
        sharpe = record.get("sharpe")
        try:
            sharpe_str = "None" if sharpe is None else f"{float(sharpe):.3f}"
        except (TypeError, ValueError):
            sharpe_str = str(sharpe)
        branch = const.outcome_branch(
            record.get("mode") or "theme", record.get("delay"), outcome)
        source = record.get("source", "")
        source_str = f" ({source})" if source else ""
        return (f"       -> {alpha_id} sharpe={sharpe_str} outcome={outcome}"
                f"{source_str} -> {branch}")

    def _event(self, text):
        """Write one line of the run's events into the trace file.

        The events are the things that are NOT a verdict on an alpha but a
        fact about the platform: a 401 and the re-login that answered it, a
        429 and the wait it cost. They are written to the same file as the
        verdicts, in the order they happened, because the order is what
        makes the run readable.
        """
        self._trace_line(text)
        self._write(text)

    def _trace_line(self, text):
        """Append one line to the trace file, flushed.

        The trace is the only output of a run that survives a redirected
        stdout: the lines written through the progress bar sit in the stdout
        buffer and are overwritten by the next bar redraw before they are
        flushed. This file is flushed on every line.

        The parent directory is created here: the trace is written BEFORE the
        result row (the row is what creates the directory), so without this
        the very first alpha of a run would raise instead of being recorded.

        Every line carries the UTC time it was written. Three slots write to
        this file at the same time and the platform answers them in whatever
        order it finishes them, so the order of the lines is NOT the order of
        the alphas — the timestamp is what makes the trace readable.
        """
        with self._trace_lock:
            self.trace_path.parent.mkdir(parents=True, exist_ok=True)
            with self.trace_path.open("a") as f:
                f.write(f"{self._now()} {text.strip()}\n")
                f.flush()

    def _session_dead_reason(self, fallback):
        """Why the session is dead, in one line.

        The two deaths are different and the reader has to know which one
        happened: a revoked token cannot be recovered at all, while a
        persona that could not be verified is a human problem — somebody
        has to confirm the biometric confirmation in the browser. The
        second one is what the platform's "Persona verification failed"
        answer means.
        """
        if getattr(self.guard, "persona_failed", False):
            return ("Persona verification failed — persona could not be verified "
                    "so no new session could be obtained. Run stopped: the platform allows "
                    "only 25 logins/day and cannot be retried. Confirm the "
                    "persona in the browser, then run again.")
        return fallback

    @staticmethod
    def _now():
        """The timestamp of the moment, second precision, in UTC+7."""
        return datetime.now(const.TZ).isoformat(timespec="seconds")

    # -- 6. The slots ---------------------------------------------------------

    def run(self, stop_event):
        """Start the slots and wait for them to finish.

        Each slot is a thread that loops: take a job from the queue, POST,
        poll, process the result, take the next job. A slot that finds no
        work waits a moment and looks again, so a payload that arrives later
        is picked up without restarting anything.
        """
        threads = [
            threading.Thread(target=self._slot_loop, args=(stop_event,), daemon=True)
            for _ in range(self.slots)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    def _slot_loop(self, stop_event):
        """The loop of one slot: take a job, do it, take the next one."""
        while True:
            if self.session_dead:
                return
            job = self._take()
            if job is None:
                if stop_event.is_set():
                    return
                time.sleep(0.05)
                continue
            kind, value, sent_at = job
            try:
                if kind == "batch":
                    self._run_batch(value, sent_at)
                elif kind == "payload":
                    self._run_slot(value, sent_at)
                else:
                    self._run_poll(value)
            finally:
                with self._lock:
                    self._active -= 1

    def drain(self, timeout=600):
        """Wait until every queue is empty and no slot is working.

        Returns True when the work is done, False when the timeout hit.

        A dead session ends the run by itself: the payloads that are still
        in the queue will never be processed, so waiting for the queue to
        empty would only burn the whole timeout.

        While it waits, it also enforces the deadline of EACH simulation
        (`SUBMIT_SIMULATION_DEADLINE_SECONDS`, counted from its own POST):
        a simulation that is over its deadline is cancelled on the platform
        and written down, and the slot polling it is freed by the 404 that
        follows. Without that, the only deadline a simulation had was the
        deadline of the WHOLE drain — a deadline relative to the drain, so a
        simulation posted late was cut early (measured 2026-11-19: two
        healthy alphas of 9.5 and 6.6 min were cancelled by a 900 s budget
        that belonged to the drain, not to them).
        """
        deadline = time.monotonic() + timeout
        # The drain IS the end of the run: no more alphas will come, so the
        # buffers of the multi path are sealed here. Without it the alphas
        # that wait in a partial buffer would never be posted, and the drain
        # would wait for a buffer that nothing is going to fill.
        self.close_input()
        in_flight = len(self.registry.pending_items())
        if in_flight:
            self._progress(f"       [SIM] drain: {in_flight} simulation(s) still on the platform")
        while time.monotonic() < deadline:
            if self.session_dead:
                self._flush_cache()
                return True
            self._cancel_expired()
            with self._lock:
                idle = (
                    self._active == 0
                    and not self.queue_normal
                    and not self.poll_queue
                    and not self._ready_batches
                    and not self._buckets
                )
            if idle:
                self._flush_cache()
                return True
            time.sleep(0.05)
        self._flush_cache()
        return False

    def _cancel_expired(self):
        """Cancel the simulations that are over their own deadline.

        The deadline of a simulation is counted from the moment it was
        POSTed, so it means the same thing for a simulation posted at the
        beginning of the run and for one posted at the end. A simulation
        parked at `progress: 0.1` (measured 2026-11-17: two of them sat
        there for three hours) is over its deadline within minutes of the
        drain starting and is cancelled at once, so the anti-hang mechanism
        keeps its speed.

        The claim of the registry is taken FIRST, so a slot that is polling
        the same simulation at this very moment loses the claim and does not
        write a second row for it.
        """
        now = time.monotonic()
        for item in self.registry.pending_items():
            posted_at = item.get("posted_at")
            if posted_at is None:
                continue
            if now - posted_at <= const.SUBMIT_SIMULATION_DEADLINE_SECONDS:
                continue
            progress_url = item.get("progress_url")
            if progress_url is None:
                continue
            if not self.registry.complete(progress_url):
                # A slot owns this simulation: it is polling it right now
                # and it will write the row itself.
                continue
            # The simulation is cancelled on the platform, so it does not
            # hold a slot of the platform any more.
            self._simulation_ended()
            status = self.api.cancel_simulation(progress_url)
            if self.multi and "items" in item:
                # A BATCH: every alpha of it gets its own row.
                self._batch_ended(item)
                reason = const.BATCH_DRAIN_CANCELLED_REASON.format(
                    deadline=const.SUBMIT_SIMULATION_DEADLINE_SECONDS, status=status)
                for alpha in item["items"]:
                    self._log({"alpha_id": None, "source": alpha.get("source"),
                               "error": reason})
                    with self._lock:
                        self.store.save_failure(alpha, item.get("simulated_at"), reason,
                                                outcome="simulation_cancelled")
                continue
            reason = const.SIMULATION_EXPIRED_REASON.format(
                deadline=const.SUBMIT_SIMULATION_DEADLINE_SECONDS, status=status)
            self._log({"alpha_id": None, "source": item.get("source"), "error": reason})
            with self._lock:
                self.store.save_failure(item, item.get("simulated_at"), reason,
                                        outcome="simulation_cancelled")

    def cancel_pending(self):
        """Cancel the simulations that are still on the platform.

        Called when the drain gave up: the hard cap of the drain
        (`SUBMIT_DRAIN_TIMEOUT_SECONDS`) is shorter than the poll budget
        (`SUBMIT_POLL_BUDGET_SECONDS`), so the poll never reaches the
        branch that cancels a stuck simulation on its own. Walking away
        from the simulations that are still running would leave them in
        the platform's queue, where each of them holds one of the seven
        concurrency slots for the rest of the day — and every new
        simulation of the next run pays for it with a 429.

        Every simulation that is cancelled here also gets its row: it never
        produced an alpha, so there is nothing to submit tomorrow — the row
        goes to the fail branch (outcome `simulation_cancelled`), NOT to
        the potential branch, whose every row is an alpha that exists on the
        platform. The claim of the registry is taken first, so a slot that is
        polling the same simulation at the same moment does not write a
        second row for it.

        Returns the number of simulations that were cancelled.
        """
        cancelled = 0
        for item in self.registry.pending_items():
            progress_url = item.get("progress_url")
            if progress_url is None:
                continue
            if not self.registry.complete(progress_url):
                # A slot owns this simulation: it is polling it right now
                # and it will write the row itself.
                continue
            # The simulation is cancelled on the platform, so it does not
            # hold a slot of the platform any more.
            self._simulation_ended()
            status = self.api.cancel_simulation(progress_url)
            if self.multi and "items" in item:
                # A BATCH: every alpha of it gets its own row.
                self._batch_ended(item)
                reason = const.BATCH_RUN_ENDED_REASON.format(status=status)
                for alpha in item["items"]:
                    self._log({"alpha_id": None, "source": alpha.get("source"),
                               "error": reason})
                    with self._lock:
                        self.store.save_failure(alpha, item.get("simulated_at"), reason,
                                                outcome="simulation_cancelled")
                cancelled += 1
                continue
            reason = const.SIMULATION_DRAIN_CANCELLED_REASON.format(status=status)
            self._log({"alpha_id": None, "source": item.get("source"), "error": reason})
            with self._lock:
                self.store.save_failure(item, item.get("simulated_at"), reason,
                                        outcome="simulation_cancelled")
            cancelled += 1
        return cancelled
