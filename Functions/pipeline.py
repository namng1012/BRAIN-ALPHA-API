"""The steps of a run, from the catalog to the summary.

The pipeline is a class so the pieces it uses can be handed to it: the
`RunLogic` and the `RunDisplay` of `main.py` stay there, and this module
holds the ORDER of the steps, not the steps themselves. The dependency
goes one way — the pipeline calls the logic and the display, never the
other way round — so `main.py` can import the pipeline without a cycle.

The collaborators the pipeline builds itself (the catalog builder, the
expression builder, the session guard, the summary) are handed over as
well. When they are not, the ones of this module are used, read at call
time — so a caller that replaces one of them in its own namespace
replaces it in the pipeline too. That is the seam the tests have always
used, and it stays where it was.
"""

import signal

from Functions import constants as const
from Functions.auth.session_guard import SessionGuard
from Functions.catalog.data import CatalogBuilder
from Functions.display import ProgressTracker
from Functions.evolve.operator_transition import OperatorTransitionCache
from Functions.evolve.scoring import read_ledger_rows
from Functions.evolve.weight_cache import WeightCache
from Functions.generation.expression_builder import ExpressionBuilder
from Functions.notify.run_state import RunState
from Functions.notify.summary import RunSummary
from Functions.trigger.knobs import effective_scopes


def _mail_summary_of(notify, dispatcher, guard, session_start):
    """Mail the summary of the run: the numbers and the alphas of this run."""
    RunSummary(notify, dispatcher, guard, session_start).mail()


class StopHandler:
    """Make SIGTERM stop the run instead of killing it.

    Python's default answer to SIGTERM is to die at once: the `finally`
    of `main()` does not run, so the notify threads are left behind and
    the summary mail with the CSVs of the run never goes out. The server
    stops a run with SIGTERM (see `RunTrigger.stop`), so this is exactly
    the path of a run that was asked to stop.

    The handler halts the run through the same mechanism the other
    endings use (`run_state.stop_gracefully`), and then ends the
    process, so the main thread unwinds at once — even when it is
    blocked in the wait of the persona, which is the one place where
    nothing else would notice the stop for minutes. The unwinding is
    what lets the summary mail with the CSVs go out.

    The signal arrives TWICE: once from the `killpg` of the server and
    once from `uv`, which forwards it to the python it spawned. Only the
    first one acts — the second one must not interrupt the unwinding,
    because that is the moment the summary is written.

    The signal is only catchable in the main thread, so a failure to
    install it (a thread that is not the main one) leaves the default
    behaviour alone.

    The handler carries a run state of its own, so a run without the notify
    feature can still be stopped: the state is what tells the generator to
    cancel the alphas it has not started yet. Without it the SIGTERM would
    unwind the run in the middle of the process pool, and the pool's exit
    would wait for every task still running — the run would answer the
    stop with a wait of minutes instead of ending at once.
    """

    def __init__(self, notify):
        self.notify = notify
        # The state the generation watches. With the notify feature it is the
        # run's own state; without it, a fresh one the pipeline is given.
        self.run_state = notify.run_state if notify is not None else RunState()

    def install(self):
        """Install the handler. The handler that was in place is returned."""
        notify = self.notify
        acted = []

        def on_verify(signum, frame):
            # The operator asked for a renewal now, by mail. Nothing is
            # stopped: the flag is raised and the watchdog of the session
            # renews on its next tick, whatever the schedule says.
            if notify is not None:
                notify.run_state.ask_verify()
            else:
                self.run_state.ask_verify()

        def on_terminate(signum, frame):
            if acted:
                # The second signal: the run is already unwinding.
                return
            acted.append(True)
            if notify is not None:
                # The stop is the graceful one: the generation stops, but the
                # simulations that are already on the platform are waited for.
                # The signal itself ends the process, so the drain has to
                # happen before the process leaves — the pipeline catches the
                # SystemExit and drains the dispatcher before the summary.
                notify.run_state.stop_gracefully("stopped")
            else:
                # Without the notify feature there is no dispatcher to drain,
                # but the generation still has to stop: the state is what the
                # generator watches to cancel the alphas it has not started.
                self.run_state.stop_gracefully("stopped")
            raise SystemExit(143)

        try:
            previous = signal.signal(signal.SIGTERM, on_terminate)
        except (ValueError, OSError):
            # Not the main thread: the signal cannot be caught here.
            return None
        # SIGUSR1 is the "verify now" ask. It is installed after SIGTERM
        # because it is the optional one: a run that cannot catch it keeps
        # the default action, and the server only sends it to a run whose
        # process it started.
        try:
            signal.signal(signal.SIGUSR1, on_verify)
        except (ValueError, OSError):
            pass
        return previous


class RunPipeline:
    """The steps of a run, from the catalog to the summary.

    It is a class of its own so that the threads of the notify feature
    can be stopped in one place: `main()` opens the try/finally around it.

    The SIGTERM handler raises `SystemExit`, and the exception unwinds the
    run wherever the signal happened to arrive. Without the `except` below
    the summary of the run would never be written — and the CSVs of the
    run are exactly what the operator asked for when they stopped it. The
    summary is therefore written on that path too, and the exception
    continues its way out of the run.
    """

    def __init__(self, logic, display, builder_class=None,
                 expression_class=None, guard_class=None, summary=None,
                 run_state=None):
        self.logic = logic
        self.display = display
        self.builder_class = builder_class
        self.expression_class = expression_class
        self.guard_class = guard_class
        self.summary = summary
        # The state the generation watches. The notify feature has one of its
        # own; a run without it gets the state of the stop handler, so a
        # SIGTERM can cancel the alphas that have not started yet.
        self.run_state = run_state

    def run(self, config, login, notify, effective_submit_allow, session_start):
        """The steps of a run, from the catalog to the summary."""
        logic = self.logic
        display = self.display
        builder_class = self.builder_class or CatalogBuilder
        expression_class = self.expression_class or ExpressionBuilder
        guard_class = self.guard_class or SessionGuard
        summary = self.summary or _mail_summary_of
        # The state the generation watches for a stop. With the notify feature
        # it is the run's own state; without it, the one of the stop handler.
        # Either way the generation has a state to watch, so a SIGTERM cancels
        # the alphas that have not started instead of waiting for them.
        run_state = self.run_state
        if run_state is None and notify is not None:
            run_state = notify.run_state
        dispatcher = None
        dispatcher_thread = None
        stop_event = None
        guard = None
        # The one scope a `spa-regular` run blends from, and its rows. It is
        # resolved BEFORE the catalog so that the knobs echoed in the start
        # mail are the pinned scope. This does NOT narrow the catalog step:
        # `CatalogBuilder` reads every scope of `config/scopes.yaml` whatever
        # the knobs say, so the download is decided by the cache alone.
        spa = None
        try:
            # The scope is resolved INSIDE the `try` on purpose: a scope that
            # leaves no table is a configuration error like any other, and the
            # `except ValueError` below is what mails the notice and the summary
            # for it. Outside the `try` it would escape the run in silence.
            if config.get("MODE") == const.SPA_MODE:
                spa = logic.spa_scope(
                    config["REGION"], config["DELAY"], config["UNIVERSE"],
                )
                config["REGION"] = [spa[0]["region"]]
                config["DELAY"] = [spa[0]["delay"]]
                # The UNIVERSE knob is NOT narrowed to one table: the universe
                # is drawn per alpha out of `spa[2]` (see `spa_scope`), and a
                # knob that names none keeps every table of the pair.
                spa = (spa[0], spa[1], spa[2], config.get("NEUTRALIZATION") or ())
            # -- 1. The catalog of data fields --------------------------------------
            # The builder knows which fields exist in which scope and which of them
            # are worth drawing. Fetching is its job; this run only asks it to.
            builder = builder_class(
                config["MIN_COVERAGE"], refetch_stale=effective_submit_allow,
                max_value_score=config["MAX_VALUE_SCORE"],
                min_value_score=config["MIN_VALUE_SCORE"],
                underutilized_mode=config.get("UNDERUTILIZED_MODE", "OFF"),
                min_alphacount=config.get("MIN_ALPHACOUNT", None),
            )

            # The login the run uses: the plain one, or the one that counts the
            # logins of the day and watches the persona.
            login_for_run = notify.tracker if notify is not None else login
            data = None
            if effective_submit_allow:
                s, data = logic.open_session(login_for_run)
                if s is None:
                    # The run never started, so there is no CSV to send. The
                    # operator gets a notice in the thread of the trigger
                    # instead — a reply of the same conversation, so the
                    # mailbox stays readable.
                    if notify is not None:
                        reason = notify.run_state.reason or "login_failed"
                        notify.mailer.send_notice([
                            f"Run did not start (reason: {reason}).",
                            "The simulation never existed, so there is no CSV attached.",
                        ])
                    return
                if notify is not None and getattr(login_for_run, "reused_session", False):
                    # The session was ALREADY alive: the run needs no persona,
                    # and the operator is told how much run time the token
                    # still guarantees (the token lives four hours).
                    notify.mailer.send_answer([
                        "Already logged in (reusing the existing session); no persona verification needed.",
                        f"Session still valid for: {getattr(login_for_run, 'session_expiry', 0)}s.",
                    ])
            else:
                s, expiry = logic.cached_session_expiry(login)
                if expiry is not None:
                    display.session_countdown(expiry)

            # -- 3. The operator table ----------------------------------------------
            operators, source = logic.load_operators(data)
            if source == "loaded":
                display.operators_loaded(operators)
            elif source == "written":
                display.operators_written(operators)
            else:
                display.operators_unavailable()
                return

            # -- 4. The field catalog on disk ----------------------------------------
            # run() fetches whatever it considers a miss, and with LOGIN_ALLOW off the
            # only misses left are absent scopes. Completing that fetch would need a
            # session this branch deliberately never opened.
            if not effective_submit_allow and builder.needs_download():
                display.cache_incomplete()
                return

            wanted = effective_scopes(
                builder, config["REGION"], config["DELAY"], config["UNIVERSE"],
            )
            builder.run(data, scopes=wanted)

            # -- 4b. Offline, the run exists only to complete the cache --------
            # With LOGIN_ALLOW off there is no session, so no dispatcher and no
            # alpha can be simulated: the catalog step above is the whole job.
            # Stopping here keeps the draw (and the local LLM it calls) from
            # spinning for ninety alphas that would never be posted.
            if not effective_submit_allow:
                display.cache_complete()
                return

            soonest = logic.soonest_cache_expiry(builder)
            if soonest is not None:
                display.cache_expiry(soonest, len(builder.scopes))

            # -- 5. The pool of scopes this run draws from ---------------------------
            # The scope of an ALPHA is drawn per alpha, out of this pool: the
            # region, the delay and the universe. The pool is what the REGION,
            # DELAY and UNIVERSE knobs narrow, so the run covers many markets
            # instead of one.
            scope_pool = logic.scope_pool(
                builder, config["REGION"], config["DELAY"], config["UNIVERSE"],
            )
            pruned = scope_pool.get("pruned_regions") or []
            if pruned:
                display.pruned_regions(pruned, config["DELAY"], config["UNIVERSE"])

            # -- 6. The builder -------------------------------------------------------
            # The mode of the run. It decides the share of the uniform arm and
            # whether the run may write to the cache at all, so it is read
            # HERE — before the builder is built.
            mode = config.get("MODE", "theme")
            # The cache of the draw: six levels of probabilities, one row
            # each. It is read HERE, in the parent process, and handed to
            # the workers — the workers never read the file themselves.
            #
            # A cache that does not exist yet is BUILT from the ledger: the
            # cache is a derived form of the ledger, so a machine whose
            # cache was lost starts from the state the ledger already
            # describes instead of from nothing. Only a ledger that is
            # empty as well leaves the draw uniform — the safe state: the
            # mechanism starts from the neutral draw and separates from it
            # as the cache fills.
            #
            # A mode that EXPLOITS the weights never WRITES the file: the
            # table it reads is the table another run left behind.
            cache = WeightCache()
            if cache.path.exists():
                cache.load()
            else:
                cache.rebuild_from_ledger(read_ledger_rows())
                if mode not in const.EXPLOIT_MODES:
                    cache.write()
            expressions = expression_class(
                builder, scope_pool, config["THEME_FIELD"], config["OPERATOR_LIMIT"],
                config["JOIN_COST"], config["POST_WRAPPERS"],
                config["SUB_CATEGORY"], config["DATASET"], config["NEUTRALIZATION"],
                cache=cache,
            )
            # Same derived-cache contract for the operator chain. A missing
            # file rebuilds from the ledger IN RAM in exploit modes; only
            # `regular` writes it. `spa-regular` never loads or rebuilds it.
            transition_cache = None
            if mode != const.SPA_MODE:
                transition_cache = OperatorTransitionCache()
                if transition_cache.path.exists():
                    transition_cache.load()
                else:
                    transition_cache.rebuild_from_ledger(
                        read_ledger_rows(prefix=const.OPERATORS_LEDGER_PREFIX))
                    if mode not in const.EXPLOIT_MODES:
                        transition_cache.write()
            expressions.transition_cache = transition_cache
            # The mode of the run. It decides the share of the uniform arm
            # (see `ExpressionBuilder.draw_arm`): the modes that exploit the
            # weights draw everything with them.
            expressions.mode = mode
            # The pool is reported per scope of the pool: every alpha of the run
            # reads its fields from one of them, and the pools say what each of
            # them holds.
            for region, pairs in scope_pool["pairs_by_region"].items():
                for pair in pairs:
                    for universe in scope_pool["universes_by_pair"][(region, pair["delay"])]:
                        display.pool(
                            builder.cache.key({
                                "region": region,
                                "delay": pair["delay"],
                                "universe": universe,
                            }),
                            expressions.pools_of(
                                {"region": region, "delay": pair["delay"],
                                 "universe": universe},
                            ),
                            config["THEME_FIELD"],
                        )

            # -- 7. The simulation pipeline ----------------------------------------
            progress = ProgressTracker()
            if effective_submit_allow:
                if s is None:
                    display.no_session()
                    return
                # The session files of the run are cleared here: they hold
                # the alphas of the run that is going on, and a file left
                # over from an earlier run would be read as the alphas of
                # this one.
                #
                # The delay of an alpha is drawn per alpha, so a run can hold
                # alphas of BOTH delays: every branch of the mode is cleared,
                # not one of them.
                const.clear_session_files(mode)
                # Two branches, two different lookups. The stock guard is read from
                # the module globals at call time, so a test that replaces it still
                # replaces it. The guard of the notify feature is the budgeted one,
                # read from the module globals of its own name.
                if notify is not None:
                    guard = notify.guard_for(s)
                    notify.run_state.attach(
                        guard=guard, dispatcher=None, stop_event=None,
                    )
                else:
                    guard = guard_class(login, s)
                dispatcher, dispatcher_thread, stop_event = logic.start_dispatcher(
                    guard, progress, mode, config.get("SIM_MODE"),
                    config.get("NUM_BATCH"), transition_cache=transition_cache)
                if notify is not None:
                    notify.run_state.attach(dispatcher=dispatcher, stop_event=stop_event)

            # -- 8. The alphas --------------------------------------------------------
            if notify is not None:
                # The operator is told that the simulation starts, and with
                # which knobs: a run of forty-five alphas takes hours, and a
                # silence of that length reads as a dead server.
                #
                # `MODE` and the narrowing knobs are in the line because they
                # DECIDE the run — the mode is the threshold the alphas are
                # judged by, the knobs are the pool the expressions are
                # drawn from. A knob that is not echoed here is a knob whose
                # loss nobody can see: the run goes on with its default and
                # the operator is told nothing.
                notify.mailer.send_answer([
                    "Starting simulation.",
                    f"MODE={config.get('MODE', 'theme')}, "
                    f"SIM_MODE={config.get('SIM_MODE', 'multi')}, "
                    f"REGION={config['REGION']}, DELAY={config['DELAY']}, "
                    f"UNIVERSE={config['UNIVERSE']}, "
                    f"THEME_FIELD={config['THEME_FIELD']}, "
                    f"SUB_CATEGORY={config['SUB_CATEGORY']}, "
                    f"DATASET={config['DATASET']}, "
                    f"NEUTRALIZATION={config['NEUTRALIZATION']}, "
                    f"FIELD_COUNTS={config['FIELD_COUNTS']}, "
                    f"ALPHA_COUNT={config['ALPHA_COUNT']}, WORKERS={config['WORKERS']}.",
                ])
            # The (region, delay) a `spa-regular` run is pinned to, and the
            # tables it blends from. The rows are read ONCE, in this process,
            # and handed to every worker: the index of a row is the handle a
            # blend is replayed from, so a list re-read in a worker could name
            # another alpha.
            if spa is not None:
                display.spa_scope(spa[0], len(spa[1]), spa[2])

            logic.generate_alphas(
                expressions, operators, dispatcher, progress, effective_submit_allow,
                config["FIELD_COUNTS"], config["ALPHA_COUNT"], config["WORKERS"],
                run_state=run_state, spa=spa,
            )

            # -- 9. The end of the simulation pipeline --------------------------------
            if dispatcher is not None:
                # No more alphas will come: the partial buffers of the multi
                # path are sealed here, before the drain.
                logic.close_dispatcher_input(dispatcher)
                logic.drain_dispatcher(dispatcher, dispatcher_thread, stop_event)

                # The session died during the run: the guard has tried one re-login.
                # If that did not work either (the token was revoked, or the persona
                # could not be verified within PERSONA_TIMEOUT_SECONDS), the run
                # stops here.
                if dispatcher.session_dead:
                    display.session_lost()

                display.run_summary(dispatcher, guard, session_start, mode)

            # -- 10. The summary of the run, by mail -----------------------------------
            if notify is not None:
                summary(notify, dispatcher, guard, session_start)
        except SystemExit:
            # The run was interrupted by the SIGTERM handler. The simulation
            # pipeline is drained FIRST: the simulations that are already on
            # the platform keep running there, and their results are what the
            # operator asked for when they stopped the run. Only after they
            # are collected is the summary written.
            if dispatcher is not None:
                logic.drain_dispatcher(dispatcher, dispatcher_thread, stop_event)
            if notify is not None:
                summary(notify, dispatcher, guard, session_start)
            raise
        except ValueError as error:
            # The run hit a configuration the platform cannot serve: the
            # scope pool is empty, or the scope that was drawn does not hold
            # the theme / subcategory / dataset the operator named (the
            # builder raises `ValueError` for those).
            #
            # This is a configuration error and NOT a crash of the run, so
            # it is REPORTED: the operator gets a notice in the thread of
            # the trigger that named the knobs, and the summary of the run
            # with the alphas that were built before the error. Without the
            # notice the run would die in silence — the trigger mail would
            # wait for a summary that never came.
            #
            # The dispatcher is drained FIRST, for the same reason as on
            # the SystemExit path: the simulations that are already on the
            # platform hold slots of the platform (seven of them), and a
            # simulation left in the queue costs the NEXT run a 429 for the
            # rest of the day.
            if dispatcher is not None:
                logic.drain_dispatcher(dispatcher, dispatcher_thread, stop_event)
            if notify is not None:
                notify.mailer.send_notice([
                    f"Run stopped because the configuration is invalid: {error}",
                    "The alphas already created are in the attached file below.",
                ])
                summary(notify, dispatcher, guard, session_start)
            raise
