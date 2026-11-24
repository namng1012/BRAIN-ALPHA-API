"""The gaps between the HTTP answer and the truth, one test each.

The simulation pipeline trusts the platform in two places where it must not:

1. `Retry-After` is parsed with `float()`, which raises on the HTTP-date
   form RFC 9110 allows.
2. Every HTTP call went out without a timeout, so a socket the platform
   never closes held a slot for ever.
"""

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
    from Functions import constants as const
    from Functions.auth.session_guard import SessionGuard
    from conftest import FakeLogin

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
