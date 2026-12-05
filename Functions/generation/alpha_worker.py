"""The worker that builds alphas inside a process of the process pool.

One ExpressionBuilder, one operator table and one model per worker process.
The pool pickles the functions it runs, so the worker state lives on the class
rather than on an instance that would have to be sent along with every task.

The model is built here, in the worker, and not in the parent: ChatOllama
holds an httpx client whose cookie jar carries a lock, so it cannot be
pickled into a worker process.
"""

from langchain_ollama import ChatOllama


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

    @classmethod
    def init_worker(cls, expressions, operators):
        """Prepare one worker process: the builder, the table and the model."""
        cls.state = cls(expressions, operators)

    def __init__(self, expressions, operators):
        self.expressions = expressions
        self.operators = operators
        # reasoning=False: this model is a thinking model, and with reasoning
        # on it spends the whole token budget thinking and returns an empty
        # answer (done=length, content empty). Off, it answers in about 1 s.
        self.llm = ChatOllama(
            model="qwen3.5:0.8b", base_url="http://localhost:11434",
            temperature=0.3, reasoning=False,
        )
        # A second model, for the description the platform asks for. It is a
        # separate model because the two tasks are different: one renames
        # nodes of a parsed expression, the other writes three lines of prose.
        # The two are called one after the other, never at the same time: the
        # Ollama server keeps both models on one GPU and serializes the
        # requests anyway, so overlapping them buys no time.
        self.description_llm = ChatOllama(
            model="lfm3:latest", base_url="http://localhost:11434",
            temperature=0.3, reasoning=False,
        )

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

        A `ValueError` from the builder is NOT caught here: it is a fact
        about the configuration (the scope does not hold the theme the
        operator named), and the run has to see it. It is raised inside
        the worker and comes back through `future.result()`, so the
        parent decides what to do with it — the traceback is not lost in
        a worker process.
        """
        worker = cls.state
        # The arm is drawn FIRST, before any field is drawn, so the whole
        # alpha belongs to one arm: an alpha that mixed the two would
        # describe neither, and the flag in the ledger would say nothing.
        worker.expressions.draw_arm()
        field_types, field_ids, scope, drawn = worker.expressions.draw_fields(n)
        if not field_ids:
            return n, None, worker.expressions.skip_reason(scope)
        profile = worker.expressions.build(
            field_ids, field_types, field_meta=drawn,
            llm=worker.llm, description_llm=worker.description_llm,
            operators=worker.operators, scope=scope,
        )
        return n, profile, None
