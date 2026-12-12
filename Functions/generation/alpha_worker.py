"""The worker that builds alphas inside a process of the process pool.

One ExpressionBuilder, one operator table and one model per worker process.
The pool pickles the functions it runs, so the worker state lives on the class
rather than on an instance that would have to be sent along with every task.

The model is built here, in the worker, and not in the parent: ChatOllama
holds an httpx client whose cookie jar carries a lock, so it cannot be
pickled into a worker process.
"""

from langchain_ollama import ChatOllama

from Functions.generation.secondary import SecondaryExpressionBuilder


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
    state = None

    # How many times one alpha is redrawn when its expression cannot fit the
    # operator limit of the mode. A bound, not a guarantee: an impossible
    # combination is skipped after this many draws instead of stalling the run.
    MAX_OPERATOR_RETRIES = 20

    @classmethod
    def init_worker(cls, expressions, operators, spa=None):
        """Prepare one worker process: the builder, the table and the model.

        `spa` is `(scope, rows)` for a run of `spa-regular`, and None for the
        modes that draw their fields from the catalog. The blend builder is
        built HERE, in the worker, for the same reason the model is: it holds
        the model, and the model cannot be pickled into a worker process.
        The `NEUTRALIZATION` knob of the run travels in the same tuple: a run
        of this mode keeps that knob, and the blend is measured with it.
        """
        cls.state = cls(expressions, operators)
        if spa is not None:
            scope, rows, neutralization = spa
            cls.state.secondary = SecondaryExpressionBuilder(
                scope, operators, cls.state.llm, rows=rows,
                neutralization=neutralization,
            )

    def __init__(self, expressions, operators):
        self.expressions = expressions
        self.operators = operators
        # The builder of the blends of a `spa-regular` run; None in every other
        # mode (see `init_worker`).
        self.secondary = None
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
        self.llm = ChatOllama(
            model="qwen3.5:0.8b", base_url="http://localhost:11434",
            temperature=0.3, reasoning=False,
        )

    @property
    def description_llm(self):
        """The model that writes the description: the same one as the readable form.

        It is the same object, so the server never has to swap a model between
        the two calls of one alpha (see `__init__`).
        """
        return self.llm

    @classmethod
    def generate(cls, n):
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
        blend of two alphas the store already measured. The blend builder holds
        the rows of the one scope the run was pinned to, so the two legs are
        read from that list by index.
        """
        worker = cls.state
        if worker.secondary is not None:
            return worker.secondary.generate(n)
        operator_limit = worker.expressions.operator_limit
        # `theme-regular` is the mode that spends the budget: it asks for
        # more than the Power Pool's 8 operators and never more than
        # OPERATOR_LIMIT.
        floor = 9 if worker.expressions.mode == "theme-regular" else 0

        for _ in range(cls.MAX_OPERATOR_RETRIES):
            worker.expressions.draw_arm()
            field_types, field_ids, scope, drawn = worker.expressions.draw_fields(n)
            if not field_ids:
                return n, None, worker.expressions.skip_reason(scope)
            try:
                profile = worker.expressions.build(
                    field_ids, field_types, field_meta=drawn,
                    llm=worker.llm, description_llm=worker.description_llm,
                    operators=worker.operators, scope=scope,
                )
            except ValueError as error:
                # A draw that cannot fit the budget is retried; any other
                # builder error is a fact about the configuration.
                if "OPERATOR_LIMIT" not in str(error):
                    raise
                continue
            count = profile["operator_count_effective"]
            if floor < count <= operator_limit:
                return n, profile, None
        return n, None, (
            f"operator_limit_retry_exhausted ({floor} < operators <= {operator_limit})"
        )
