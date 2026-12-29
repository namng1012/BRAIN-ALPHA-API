"""The gaps between the HTTP answer and the truth, one test each.

The simulation pipeline trusts the platform in two places where it must not:

1. `Retry-After` is parsed with `float()`, which raises on the HTTP-date
   form RFC 9110 allows.
2. Every HTTP call went out without a timeout, so a socket the platform
   never closes held a slot for ever.
"""

from conftest import branch_rows, run_dispatcher

from Functions import constants as const
from Functions.submit.brain_api import retry_after_seconds

# -- 1. Retry-After that is not a number -------------------------------------

def test_a_float_retry_after_is_read_as_a_float():
    """The platform sends the wait as a string of a float ("5.0")."""
    assert retry_after_seconds({"Retry-After": "5.0"}) == 5.0
    assert retry_after_seconds({"Retry-After": "0.5"}) == 0.5


def test_an_http_date_retry_after_falls_back_instead_of_crashing():
    """RFC 9110 also allows an HTTP-date, which `float()` cannot read.

    A slot that dies on a header it did not expect is a slot that is lost
    for the rest of the run, so the fallback is a real interval.
    """
    headers = {"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"}

    assert retry_after_seconds(headers, 7.0) == 7.0


def test_a_missing_retry_after_falls_back_to_the_default():
    assert retry_after_seconds({}, 3.0) == 3.0
    assert retry_after_seconds({"Retry-After": None}, 3.0) == 3.0


# -- 2. Every call carries a timeout -----------------------------------------

def test_every_http_call_carries_a_timeout():
    """A socket the platform never closes must not hold a slot for ever.

    The guard is the only door to the platform, so a call without a timeout
    would have to go through it. The request is checked by intercepting the
    call the session makes.
    """
    from conftest import FakeLogin

    from Functions import constants as const
    from Functions.auth.session_guard import SessionGuard

    seen = []

    class _Session:
        def request(self, method, url, **kwargs):
            seen.append(kwargs.get("timeout"))
            raise RuntimeError("stop here")

    guard = SessionGuard(login=FakeLogin("http://platform.test"),
                         session=_Session())
    try:
        guard.request("GET", "/alphas/x")
    except RuntimeError:
        pass

    assert seen == [const.SESSION_REQUEST_TIMEOUT_SECONDS]
    assert const.SESSION_REQUEST_TIMEOUT_SECONDS > 0


# -- 3. A 2xx without a Location ---------------------------------------------

def test_a_2xx_without_a_location_is_a_system_error(mock_brain, dispatcher,
                                                     results_dir):
    """A 2xx that names no simulation is written down, not hidden.

    The platform accepted the payload but did not say which simulation it
    started. There is no url to poll and no id to cancel, so nothing can
    be followed and nothing can be given back — but the row has to say it,
    and the slot of the platform has to come back to the run.
    """
    mock_brain.plan = {"simulate": "no_location"}

    run_dispatcher(dispatcher, items=1)

    rows = branch_rows(results_dir, const.FAIL_BRANCH)
    assert len(rows) == 1
    # It is a system error of the platform, not a verdict on the alpha.
    assert rows[0]["outcome"] == "simulation_error"
    assert "Location" in rows[0]["reason"]
    # No simulation was started, so nothing was cancelled and the slot of
    # the platform came back.
    assert mock_brain.count("DELETE", "/simulations/") == 0
    assert dispatcher.holds_count() == 0


def test_a_2xx_with_a_location_behaves_exactly_as_before(mock_brain, dispatcher,
                                                          results_dir):
    """The normal answer of the platform is not touched.

    The 201 with its Location is the path every real simulation takes: the
    simulation is polled, the alpha is measured, and the row carries the
    numbers.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    rows = branch_rows(results_dir, "theme_potential")
    assert len(rows) == 1
    assert rows[0]["sharpe"] == "1.8"
    assert mock_brain.count("GET", "/simulations/") >= 1
    assert dispatcher.holds_count() == 0
