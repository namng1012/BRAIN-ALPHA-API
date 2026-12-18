"""The process pool of the generation must not hold a stopped run.

A run that is stopped with SIGTERM unwinds in the middle of the process
pool: the handler raises `SystemExit`, and the pool's exit is what the run
waits for on the way out. The pool's exit waits for the tasks that are
already running — sixteen workers, each one building an expression and
asking the model twice — so the stop was answered with a wait of minutes
instead of the end of the run.

So the two things this file checks are:

- the pool is shut down with `cancel_futures`, so the tasks that have not
  started yet are dropped instead of started on the way out;
- the workers are KILLED when the run is interrupted, so the exit does
  not wait for the ones that are running.

The pool here is a real one with real worker processes: the behaviour
under test is the behaviour of `ProcessPoolExecutor`, and a fake pool
would only prove that the fake behaves as the test expects. The workers
live at module level because the pool pickles them.

The pool runs on the `fork` context: the `forkserver` one opens a socket
to its own server, and the test suite refuses every connection that is
not the loopback interface.
"""

import multiprocessing
import time
from concurrent.futures import ProcessPoolExecutor as RealPool

import pytest

from main import RunLogic

FORK_CONTEXT = multiprocessing.get_context("fork")

# The tasks run in the worker processes, so the count of them has to be
# in memory they share.
COUNTED = multiprocessing.Value("i", 0)

# How long a worker task sleeps. It stands for the expression build: a
# FASTEXPR, a description and two questions to the model.
TASK_SECONDS = 30


class HaltedState:
    """A run state that is already halted."""

    halted = True
    reason = "stopped"


class SlowWorker:
    """A worker whose task takes a while, like an expression build."""

    @staticmethod
    def init_worker(*args):
        pass

    @staticmethod
    def generate(n):
        time.sleep(TASK_SECONDS)
        return n, None, "no_fields_in_scope (GLB_1_MINVOL1M)"


class CountingWorker:
    """Counts every task it is given.

    The count is in shared memory: the tasks run in the worker processes,
    and a list on the class would be a copy in each of them.
    """

    @staticmethod
    def init_worker(*args):
        pass

    @staticmethod
    def generate(n):
        with COUNTED.get_lock():
            COUNTED.value += 1
        return n, None, "no_fields_in_scope (GLB_1_MINVOL1M)"


class ReportingWorker:
    """A worker that hands back a profile carrying its LLM counters.

    It stands for the real worker: the counters are made in the worker
    process and travel with the profile, and only the parent can print them.
    """

    @staticmethod
    def init_worker(*args):
        pass

    @staticmethod
    def generate(n):
        return n, {
            "expression": "add(a, b)",
            "operator_count": 3,
            "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
            "settings": {"decay": 0, "neutralization": "MARKET", "truncation": 0.08},
            "llm_stats": {"alphas": 1, "requests": 4, "responses": 3, "timeouts": 1},
        }, None


class InterruptingPool(RealPool):
    """A pool that raises the way the SIGTERM handler does.

    The exception is raised once the workers are busy: the tasks that were
    submitted before it are running, and the ones after it were never
    started. That is the exact state the run is in when the signal
    arrives in the middle of the generation.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.submitted = 0

    def submit(self, fn, *args, **kwargs):
        if self.submitted >= 8:
            raise SystemExit(143)
        self.submitted += 1
        return super().submit(fn, *args, **kwargs)


def _generate(monkeypatch, worker, field_counts=(2, 3), alpha_count=45,
              run_state=None, pool_class=RealPool, progress=None):
    """Run the generation with `worker` in place of the real one."""
    monkeypatch.setattr("main.AlphaWorker", worker)
    monkeypatch.setattr(
        "main.ProcessPoolExecutor",
        lambda *args, **kwargs: pool_class(
            *args, mp_context=FORK_CONTEXT, **kwargs
        ),
    )
    return RunLogic.generate_alphas(
        None, None, None, progress, False,
        field_counts, alpha_count, 4, run_state=run_state,
    )


def test_an_interrupted_run_does_not_wait_for_the_workers(monkeypatch):
    """An interrupted run ends at once instead of waiting for the pool.

    The workers here sleep for thirty seconds. Without the kill the
    generation would take that long to unwind, and the test would take it
    too — so the elapsed time below is the assertion.
    """
    start = time.time()
    with pytest.raises(SystemExit):
        _generate(monkeypatch, SlowWorker, pool_class=InterruptingPool)
    elapsed = time.time() - start

    assert elapsed < 15, f"the interrupted run waited {elapsed:.1f}s for the pool"


def test_a_halted_run_cancels_the_tasks_that_have_not_started(monkeypatch):
    """A run that was told to stop does not start the alphas it will not use."""
    COUNTED.value = 0

    _generate(monkeypatch, CountingWorker, field_counts=(2, 3), alpha_count=5,
              run_state=HaltedState())

    assert COUNTED.value == 0, (
        f"a halted run started {COUNTED.value} tasks"
    )


def test_a_run_that_goes_on_generates_every_alpha(monkeypatch):
    """The normal path is unchanged: every task is generated."""
    COUNTED.value = 0

    _generate(monkeypatch, CountingWorker, field_counts=(2, 3), alpha_count=5)

    assert COUNTED.value == 10


def test_the_llm_counters_of_every_worker_are_aggregated_once(monkeypatch, capsys):
    """Ten alphas, each reporting four requests: one line says forty, not ten."""
    from Functions.display import ProgressTracker

    _generate(monkeypatch, ReportingWorker, field_counts=(2, 3), alpha_count=5,
              progress=ProgressTracker())
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if line.startswith("[llm]")]
    assert len(lines) == 1, out
    assert "alphas=10" in lines[0]
    assert "requests=40" in lines[0]
    assert "responses=30" in lines[0]
    assert "timeouts=10" in lines[0]
