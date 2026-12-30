"""The worker that builds alphas inside a process of the process pool.

One ExpressionBuilder, one operator table and one model per worker process.
The pool pickles the functions it runs, so the worker state lives on the class
rather than on an instance that would have to be sent along with every task.

The model is built here, in the worker, and not in the parent: ChatOllama
holds an httpx client whose cookie jar carries a lock, so it cannot be
pickled into a worker process.
"""

from __future__ import annotations

from typing import Any

from Functions import constants as const
from Functions.generation.llm.models import REQUEST_TIMEOUT_SECONDS, local_llm, preload_model
from Functions.generation.llm.stats import LlmStats
from Functions.generation.secondary import SecondaryExpressionBuilder
from Functions.submit.spa_store import SpaStore
from Functions.utils.random import IntegerSampler


class AlphaWorker:
    """Builds alphas inside a worker process of the process pool.

    One ExpressionBuilder, one operator table and one model per worker
    process. The pool pickles the functions it runs, so the worker state lives
    on the class rather than on an instance that would have to be sent along
    with every task.

    The model is built here, in the worker, and not in the parent: ChatOllama
    holds an httpx client whose cookie jar carries a lock, so it cannot be
    pickled into a worker process.
    """

    # Set by `init_worker` in each worker process.
    state: AlphaWorker | None = None

    # How many times one alpha is redrawn when its expression cannot fit the
    # operator limit of the mode. A bound, not a guarantee: an impossible
    # combination is skipped after this many draws instead of stalling the run.
    MAX_OPERATOR_RETRIES = 20

    @classmethod
    def init_worker(cls, expressions, operators, spa=None):
        """Prepare one worker process: the builder, the table and the model.

        `spa` is `(scope, rows, universes, neutralization)` for a run of
        `spa-regular`, and None for the modes that draw their fields from the
        catalog. The blend builder is built HERE, in the worker, for the same
        reason the model is: it holds the model, and the model cannot be
        pickled into a worker process. The `NEUTRALIZATION` knob of the run
        travels in the same tuple: a run of this mode keeps that knob, and the
        blend is measured with it.

        The (region, delay) is pinned but the UNIVERSE is not: `universes`
        lists the tables of that pair, and `self.spa_universes` keeps them for
        the per-alpha draw of `generate`.
        """
        cls.state = cls(expressions, operators)
        # Pay the model load here, at pool start, not inside the first
        # alpha's deadline. Best effort: a down server must not kill pool
        # initialisation — alphas already fall back deterministically.
        preload_model()
        if spa is not None:
            scope, rows, universes, neutralization = spa
            cls.state.spa_scope = scope
            cls.state.spa_universes = list(universes) or [scope["universe"]]
            cls.state.secondary = SecondaryExpressionBuilder(
                scope, operators, cls.state.llm, rows=rows,
                neutralization=neutralization,
            )

    def __init__(self, expressions, operators):
        self.expressions = expressions
        self.operators = operators
        # The wall-clock budget of the language model for one alpha, shared by
        # the readable form and the description (see `_explain`).
        self.alpha_deadline_seconds = const.LLM_ALPHA_DEADLINE_SECONDS
        # The builder of the blends of a `spa-regular` run; None in every other
        # mode (see `init_worker`). `spa_universes` is the list of tables of the
        # pinned (region, delay) the universe of each alpha is drawn from.
        self.secondary: SecondaryExpressionBuilder | None = None
        self.spa_scope = None
        self.spa_universes = []
        # reasoning=False: this model is a thinking model, and with reasoning
        # on it spends the whole token budget thinking and returns an empty
        # answer (done=length, content empty). Off, it answers in about 1 s.
        #
        # ONE model serves both calls. The Ollama server keeps every model on
        # one GPU and serializes the requests, so two DIFFERENT models in one
        # worker means one is unloaded and reloaded between the two calls.
        # Measured on the real pool (4 workers, 48 alphas): the shipped pair
        # (lfm3 for the description, qwen3.5 for the readable form) gives
        # 0.39 alphas/s; one qwen3.5 for both gives 0.51 alphas/s, and the
        # texts stay in the same shape — the description keeps the three
        # labelled parts, the readable form keeps its comment, and neither
        # falls back to the deterministic text.
        #
        # The smaller qwen3:0.6b is faster still (0.91 alphas/s) but it is
        # rejected: it echoes the prompt back ("The economic mechanism the
        # signal could be capturing...") and copies the deterministic text
        # instead of writing its own.
        # The timeout bounds every HTTP call this worker makes (readable form
        # and its plan; the description makes none): a wedged Ollama server
        # must not hold the worker for ever. It is the client's timeout, so it
        # survives `with_structured_output`. See `REQUEST_TIMEOUT_SECONDS`.
        self.llm: Any = local_llm(timeout=REQUEST_TIMEOUT_SECONDS)

    @property
    def description_llm(self):
        """The model handle of the description slot: the same one as the readable form.

        The description is rendered from the catalog facts now
        (`description.describe`), so this model is not asked for it any more.
        The property stays because `_explain` still takes the two model
        arguments (the workers and the benchmark scripts build both artifacts
        through that one call), and it is the same object as `llm` so no caller
        can be handed a second model by mistake.
        """
        return self.llm

    @classmethod
    def generate(cls, n: int) -> tuple[int, dict[str, Any] | None, str | None]:
        """Build one alpha of `n` fields, with its readable form.

        The scope of the alpha is drawn here, per alpha: the region, the
        delay and the universe, out of the pool of scopes the run draws from.
        One scope per alpha, so a run covers many markets instead of one.

        Returns `(n, profile, skip_reason)`.

        The profile is None when the scope has no field to draw, which is
        not an error: the field count simply cannot be served at this
        scope. The `skip_reason` says WHICH of the reasons it was, so a
        run that skips every alpha can say why in its summary mail.

        An expression that cannot fit the operator band of the mode is
        redrawn up to twenty times. Other builder errors propagate through
        `future.result()` to the parent.

        A run of `spa-regular` takes the first branch and nothing else: there
        is no field to draw and no budget to fit, because every alpha is a
        blend of two alphas the store already measured. The (region, delay) of
        the run is pinned, and the UNIVERSE is drawn here, per alpha, out of
        the tables of that pair: each table is read in the worker that uses it,
        and the blend builder is pointed at that table before the blend is
        built.
        """
        worker = cls.state
        assert worker is not None
        stats = LlmStats()
        if worker.secondary is not None:
            if len(worker.spa_universes) > 1:
                universe = worker.spa_universes[IntegerSampler.sample(
                    (0, len(worker.spa_universes) - 1), None,
                    SecondaryExpressionBuilder.UNIVERSE_STREAM,
                )]
                scope = dict(worker.spa_scope or {}, universe=universe)
                store = SpaStore()
                rows = store.read(scope)
                store.close()
                worker.secondary.use_scope(scope, rows)
            n, profile, reason = worker.secondary.generate(
                n, stats=stats, deadline_seconds=worker.alpha_deadline_seconds
            )
            return n, cls._with_stats(profile, stats), reason
        operator_limit = worker.expressions.operator_limit
        # `theme-regular` is the mode that spends the budget: it asks for
        # more than the Power Pool's 8 operators and never more than
        # OPERATOR_LIMIT.
        floor = 9 if worker.expressions.mode == "theme-regular" else 0

        for _ in range(cls.MAX_OPERATOR_RETRIES):
            worker.expressions.draw_arm()
            field_types, field_ids, scope, drawn = worker.expressions.draw_fields(n)
            if not field_ids:
                return n, cls._with_stats(None, stats), worker.expressions.skip_reason(scope)
            try:
                profile = worker.expressions.build(
                    field_ids, field_types, field_meta=drawn,
                    llm=worker.llm, description_llm=worker.description_llm,
                    operators=worker.operators, scope=scope,
                    stats=stats, deadline_seconds=worker.alpha_deadline_seconds,
                )
            except ValueError as error:
                # A draw that cannot fit the budget is retried; any other
                # builder error is a fact about the configuration.
                if "OPERATOR_LIMIT" not in str(error):
                    raise
                continue
            count = profile["operator_count_effective"]
            if floor < count <= operator_limit:
                return n, cls._with_stats(profile, stats), None
        return n, cls._with_stats(None, stats), (
            f"operator_limit_retry_exhausted ({floor} < operators <= {operator_limit})"
        )

    @staticmethod
    def _with_stats(profile: dict[str, Any] | None, stats: LlmStats) -> dict[str, Any] | None:
        """`profile` carrying the LLM counters of its alpha under "llm_stats".

        The counters travel with the profile because the summary is written by
        the parent process, and this process's counters die with the alpha
        otherwise. A profile that is None stays None: a skipped alpha has no
        counters of its own to report, and it is not counted as an alpha.
        """
        if profile is not None:
            stats.add(alphas=1)
            profile["llm_stats"] = stats.snapshot()
        return profile
