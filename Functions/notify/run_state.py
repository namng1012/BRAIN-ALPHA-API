"""The state a run can be halted in: why it stopped, and the flag it watches."""

import threading


class RunState:
    """Why the run stopped, and the flag every thread of the run watches.

    Four things can end a run before it has its alphas: the daily login
    budget is spent ("login_cap"), the persona could not be verified
    ("persona_timeout"), the mail server is down ("smtp_down") and the
    session died and could not be renewed ("session_dead"). The first
    reason wins: it is the one that explains the rest.
    """

    def __init__(self):
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._reason = None
        # True when the run was stopped WITHOUT killing the simulation
        # pipeline: the simulations that are already on the platform are
        # waited for, only the generation stops.
        self._graceful = False
        # The three things a halt has to reach. They exist only once the
        # run has built them, so they are attached later.
        self.guard = None
        self.dispatcher = None
        self.stop_event = None
        # Why the alphas were skipped, and how many of them each reason
        # skipped. A skipped alpha is not an error, but a run that skipped
        # EVERY alpha has to say why in its summary mail — a summary that
        # says "Run alphas: 0" and nothing else is the silence this
        # count exists to break.
        self._skips = {}
        # Set by the SIGUSR1 handler: the operator asked, in the thread of
        # the mail, for a renewal now instead of waiting for the next
        # moment of the schedule. The flag is read and cleared by the
        # watchdog, which is the only thread that renews.
        self.verify_requested = False

    def ask_verify(self):
        """The operator asked for a renewal now."""
        with self._lock:
            self.verify_requested = True

    def take_verify(self):
        """Read the ask and consume it: one ask, one renewal."""
        with self._lock:
            asked = self.verify_requested
            self.verify_requested = False
            return asked

    def note_skip(self, reason):
        """Count one skipped alpha, under the reason it was skipped."""
        with self._lock:
            self._skips[reason] = self._skips.get(reason, 0) + 1

    @property
    def skips(self):
        """The skipped alphas, by reason."""
        with self._lock:
            return dict(self._skips)

    @property
    def skipped_count(self):
        """How many alphas were skipped, for any reason."""
        with self._lock:
            return sum(self._skips.values())

    def attach(self, guard=None, dispatcher=None, stop_event=None):
        """Give the state the parts of the run it has to be able to stop."""
        with self._lock:
            if guard is not None:
                self.guard = guard
            if dispatcher is not None:
                self.dispatcher = dispatcher
            if stop_event is not None:
                self.stop_event = stop_event
            graceful = self._graceful
        if dispatcher is not None and graceful:
            # The run was stopped before the dispatcher existed: the stop
            # has to reach it now, or it would keep posting new alphas.
            dispatcher.begin_drain()

    def halt(self, reason):
        """Stop the run and remember why.

        The guard is marked dead, the dispatcher is told the session is
        gone and the stop event is set: the simulation slots are waiting on
        that event, so without it they would wait for the full drain
        timeout.
        """
        with self._lock:
            if self._reason is None:
                self._reason = reason
            self._event.set()
            guard = self.guard
            dispatcher = self.dispatcher
            stop_event = self.stop_event
        if guard is not None:
            guard.dead = True
        if dispatcher is not None:
            dispatcher.session_dead = True
        if stop_event is not None:
            stop_event.set()

    def stop_gracefully(self, reason):
        """Stop the generation, but let the posted simulations finish.

        The hard halt (`halt`) kills the simulation pipeline: the guard is
        marked dead and the dispatcher is told the session is gone. That
        is right when the session itself is dead — nothing can be polled
        any more — and wrong for a stop that is not about the session:
        the simulations that are already on the platform keep running
        there, and their results are the ones the operator asked for.

        So this stop only closes the door of the generation: the
        dispatcher stops taking new payloads and keeps the ones it is
        working on, and the run ends when they are done.
        """
        with self._lock:
            if self._reason is None:
                self._reason = reason
            self._event.set()
            dispatcher = self.dispatcher
            self._graceful = True
        if dispatcher is not None:
            dispatcher.begin_drain()

    @property
    def halted(self):
        return self._event.is_set()

    @property
    def reason(self):
        with self._lock:
            return self._reason
