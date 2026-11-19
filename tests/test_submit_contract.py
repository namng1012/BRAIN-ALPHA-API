"""The five gaps between the HTTP answer and the truth, one test each.

The submit pipeline trusts the platform in two places where it must not:

1. `requests` follows a redirect by default, so a 303 of the submit POST
   was never seen as a 303 — the client made a second GET on the redirect
   target instead, and the branch that handled the 303 was dead code.
2. A 403 of Django REST Framework with `{"detail": "permission_denied"}`
   names no check, so it read as "the platform changed the rules" and the
   alpha was filed as policy drift.
3. `Retry-After` is parsed with `float()`, which raises on the HTTP-date
   form RFC 9110 allows.
4. Every HTTP call went out without a timeout, so a socket the platform
   never closes held a slot for ever.
5. The HTTP answer of the submit endpoint is not the verdict: the platform
   answers 201/202/303/503 when the submission is only QUEUED. The proof
   that the alpha is really on the platform is the alpha's own record —
   `status == ACTIVE`, `dateSubmitted` set, `stage == OS`.
"""

import json

from Functions.submit.brain_api import (
    is_permission_denied,
    retry_after_seconds,
)
from conftest import (
    FakeLogin,
    all_rows,
    quota_log_lines,
    read_rows,
    run_dispatcher,
)


# -- 3. Retry-After that is not a number -------------------------------------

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


# -- 2. 403 permission_denied ------------------------------------------------

class _Response:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self.text = json.dumps(body)

    def json(self):
        return json.loads(self.text)


def test_a_permission_denied_403_is_recognised():
    """`detail: permission_denied` is the endpoint refusing the ACCOUNT."""
    assert is_permission_denied(_Response(403, {"detail": "permission_denied"}))


def test_a_403_that_names_a_check_is_not_a_permission_error():
    """A 403 with `is.checks` is a verdict on the alpha, not a permission."""
    body = {"is": {"checks": [{"name": "SELF_CORRELATION", "result": "FAIL"}]}}

    assert not is_permission_denied(_Response(403, body))


def test_a_403_that_is_not_json_is_not_a_permission_error():
    assert not is_permission_denied(_Response(403, {}))


def test_a_permission_denied_is_not_a_policy_drift(mock_brain, dispatcher, results_dir):
    """The alpha is neither wrong nor drifted: it goes back into the pile.

    Filing it as policy drift would blame the platform for a rule change
    that did not happen, and would hide a good alpha in the one pile nobody
    has to look at.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass",
                        "submit": "permission_403", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    rows = read_rows(results_dir / "submitable.csv")
    assert len(rows) == 1
    assert rows[0]["outcome"] == "submit_error"
    assert "permission_denied" in rows[0]["reason"]
    # It is NOT in the policy-drift file.
    assert read_rows(results_dir / "passcheck_unsubmitable.csv") == []
    assert quota_log_lines(results_dir) == 0


# -- 1. The redirect of the submit POST --------------------------------------

def test_the_submit_post_does_not_follow_the_redirect(mock_brain, dispatcher, results_dir):
    """A 303 is read as "in flight"; the redirect is NOT followed.

    `requests` follows a redirect by default: it turns the POST into a GET
    on the redirect target, and the `Location` of a 303 has been observed
    with a scheme and a port that do not belong to the API. A redirect to
    another host takes the session cookie with it.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass",
                        "submit": "redirect_303", "sharpe": 1.8,
                        "submit_retry_after": 0}

    run_dispatcher(dispatcher, items=1)

    # The verdict came from the poll of the SAME url, not from a redirect.
    assert mock_brain.count("POST", "/alphas/") == 1
    rows = all_rows(results_dir)
    assert len(rows) == 1
    assert rows[0]["outcome"] == "submitted"


# -- 5. The verification of the submission -----------------------------------

def test_a_submission_the_platform_never_confirmed_is_not_a_success(
        mock_brain, dispatcher, results_dir):
    """The HTTP answer is not the verdict: the alpha's own record is.

    The platform accepts the submission and answers 200, but the alpha
    stays UNSUBMITTED / IS with no `dateSubmitted`. Nothing is confirmed,
    so nothing is written as a success and no quota is consumed.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass",
                        "submit": "no_verification", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    rows = read_rows(results_dir / "submitable.csv")
    assert len(rows) == 1
    assert rows[0]["outcome"] == "submit_indeterminate"
    # The alpha EXISTS, so it keeps its id and can be submitted another day.
    assert rows[0]["alpha_id"]
    # And it is not in the success file.
    assert read_rows(results_dir / "success_submit.csv") == []
    # No quota was consumed: nothing was confirmed.
    assert quota_log_lines(results_dir) == 0


def test_a_confirmed_submission_consumes_the_quota(mock_brain, dispatcher, results_dir):
    """The three fields of the alpha's own record are the proof.

    `status == ACTIVE`, `dateSubmitted` set and `stage == OS` — that is
    what a submitted alpha reads on the platform.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    rows = read_rows(results_dir / "success_submit.csv")
    assert len(rows) == 1
    assert rows[0]["outcome"] == "submitted"
    assert quota_log_lines(results_dir) == 1


# -- 4. Every call carries a timeout -----------------------------------------

def test_every_http_call_carries_a_timeout(mock_brain, dispatcher, results_dir):
    """A socket the platform never closes must not hold a slot for ever.

    The guard is the only door to the platform, so a call without a timeout
    would have to go through it. The request is checked by intercepting the
    call the session makes.
    """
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
