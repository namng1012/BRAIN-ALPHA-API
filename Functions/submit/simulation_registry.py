import threading


class SimulationRegistry:
    """Tracks the running simulations so they can be recovered after a session death.

    Why: a dead session does NOT stop the simulation on the server. It keeps
    running and will produce an alpha. If its trace is lost (a slot is
    killed, the run is restarted), that alpha exists in the account and
    nobody takes its measurement — a silent loss of results.

    The registry holds the (progress_url, payload, description, source) of
    every simulation that has been posted but is not finished. After a
    re-login every progress_url is polled again: the finished ones get
    their alpha_id, measurement and submission check; the ones still
    running go back onto the poll queue.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._pending = {}   # progress_url -> item

    def track(self, progress_url, item):
        """Record a simulation that has just been posted and is not finished."""
        with self._lock:
            self._pending[progress_url] = item

    def claim(self, progress_url):
        """Take the item of a progress_url out of the registry, atomically.

        Returns the item when THIS call is the one that took it, None when
        somebody else already did. This is the claim: two slots that poll
        the same progress_url (a slot and the recovery sweep, say) get the
        alpha_id exactly once, because only the one that removed the entry
        from the registry continues — and it continues with the item it
        removed, so no caller ever has to pair a separate `get()` with a
        separate `complete()` and guess whether the entry is still there.
        """
        with self._lock:
            return self._pending.pop(progress_url, None)

    def complete(self, progress_url):
        """Drop the progress_url from the registry (finished or failed).

        Returns True when THIS call is the one that dropped it, False when
        somebody else already did. Kept for callers that already hold the
        item and only need the ownership answer; callers that do not hold
        it must use `claim()` and work with the item it returns.
        """
        return self.claim(progress_url) is not None

    def get(self, progress_url):
        """Get the original item of a tracked progress_url."""
        with self._lock:
            return self._pending.get(progress_url)

    def pending_items(self):
        """The items of every simulation still being tracked."""
        with self._lock:
            return list(self._pending.values())
