"""A reply that corrects a refused config starts the run it asks for.

The complaint this file answers (measured on the real mailbox,
2026-11-27): the operator sent a `BRAIN RUN` whose config was refused
(`ALPHA_COUNT=9999` is over the cap of 200). The server answered in the
thread of that mail, asking for a config that works. The operator hit
"Reply" in that thread, wrote a legal config and sent it back.

Nothing happened. No run, no answer, silence.

The cause was in `MailTrigger._find_action_mail`: every mail that
carries an `In-Reply-To` was skipped, because the mails of a run are
replies too and they sit in the same mailbox. The reply of the operator
was skipped with them.

The rule now is: a reply is a trigger when it carries the knobs of a
run. The quoted lines are not counted — a mail client quotes the mail it
answers, so the refused config comes back inside the reply, and reading
it would start the run the operator is fixing.
"""

import main
from test_mail_thread import FakeTrigger, make_watcher


# -- the reply that corrects a refused config --------------------------------

def test_a_reply_with_the_knobs_of_a_run_starts_the_run(monkeypatch):
    """The reply of the operator is the corrected config, and it runs."""
    trigger = FakeTrigger()
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                              in_reply_to="<refusal@test>",
                              bodies=["ALPHA_COUNT=5\nFIELD_COUNTS=2\nREGION=USA"])

    assert watcher.poll_once() is True
    assert trigger.calls == 1
    assert trigger.overrides == [
        {"ALPHA_COUNT": 5, "FIELD_COUNTS": (2,), "REGION": ["USA"]}
    ]


def test_a_reply_that_quotes_the_refused_config_runs_the_correction(
    monkeypatch,
):
    """The quoted lines are the mail being answered, not the answer.

    A mail client quotes the mail it answers. The refused config comes
    back inside the reply, and reading it would start the run the
    operator is fixing — with the value that was refused.
    """
    trigger = FakeTrigger()
    body = (
        "ALPHA_COUNT=5\n"
        "REGION=USA\n"
        "> ALPHA_COUNT=9999\n"
        "> REGION=USA\n"
    )
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                              in_reply_to="<refusal@test>", bodies=[body])

    assert watcher.poll_once() is True
    assert trigger.overrides == [{"ALPHA_COUNT": 5, "REGION": ["USA"]}]


def test_a_reply_with_an_illegal_config_is_refused_in_the_thread(monkeypatch):
    """A reply is refused the same way a fresh trigger is refused."""
    trigger = FakeTrigger()
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                              in_reply_to="<refusal@test>",
                              bodies=["ALPHA_COUNT=9999"])

    assert watcher.poll_once() is False
    assert trigger.calls == 0


def test_a_reply_without_knobs_starts_nothing(monkeypatch):
    """A reply that is only prose is not a trigger.

    The mails of a run are replies: they sit in the same mailbox and
    they must never start a run of their own. A reply that carries no
    knob is one of them.
    """
    trigger = FakeTrigger()
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                              in_reply_to="<trigger@test>",
                              bodies=["[tổng kết run]\nAlphas của run: 3"])

    assert watcher.poll_once() is False
    assert trigger.calls == 0


def test_a_reply_with_a_prose_line_carrying_an_equal_sign_is_not_a_trigger(
    monkeypatch,
):
    """`thanks=alot` is prose, not a knob name, so it starts nothing."""
    trigger = FakeTrigger()
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                              in_reply_to="<trigger@test>",
                              bodies=["thanks=alot"])

    assert watcher.poll_once() is False
    assert trigger.calls == 0


def test_a_reply_with_an_unknown_knob_name_is_refused(monkeypatch):
    """A name written like a knob but that is not one is refused, not ignored.

    Same rule as a fresh trigger: a knob that is ignored is a knob the
    run does with its default, and the operator is told nothing.
    """
    trigger = FakeTrigger()
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                              in_reply_to="<refusal@test>",
                              bodies=["ALPHA_COUNTS=5"])

    assert watcher.poll_once() is False
    assert trigger.calls == 0


def test_the_reply_starts_the_run_in_the_thread_of_the_operator(monkeypatch,
                                                                tmp_path):
    """The conversation of the corrected run is the thread of the reply.

    The operator sent one request, got one refusal, and answered in that
    conversation. The run belongs to that conversation — so the mails of
    the run (the persona link, the summary) answer the reply, not the
    refused trigger.
    """
    from Functions.notify.mail_thread import read_mail_thread

    monkeypatch.setattr(main.const, "STATE_DIR", tmp_path)
    trigger = FakeTrigger()
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                              in_reply_to="<refusal@test>",
                              message_ids=["<reply@test>"],
                              bodies=["ALPHA_COUNT=5"])

    watcher.poll_once()

    # The thread of a mail is named by the mail itself: the run answers
    # the reply of the operator, so the reply is what the conversation
    # hangs on.
    assert read_mail_thread()["in_reply_to"] == "<reply@test>"


# -- the shape of the knob in a reply ----------------------------------------

def test_the_knob_of_a_reply_is_the_knob_of_a_trigger():
    """One parser for both doors: the body of a reply is parsed the same way.

    A reply that is parsed by a different rule than a fresh trigger would
    mean two truths about what a knob is — and the run would be started
    with knobs the watcher did not check.
    """
    from Functions.trigger.knobs import TriggerKnobs

    body = "REGION=USA\nDELAY=1\nUNIVERSE=TOP3000\nTHEME_FIELD=model\n"
    knobs, error = TriggerKnobs.parse(body)

    assert error is None
    assert knobs == {
        "REGION": ["USA"], "DELAY": [1], "UNIVERSE": ["TOP3000"],
        "THEME_FIELD": ["model"],
    }
