"""Một run: mọi mail do server gửi đều có Message-ID và nối tiếp chain.

Khi operator bấm Reply vào persona link hoặc summary thì `In-Reply-To`
phải trỏ tới một ID có thật, và `References` phải chứa root của config
mail. Nếu thiếu, answer của watcher rơi ra ngoài thread hoặc bị nhầm
là mail lạ.
"""

import json
from email.message import EmailMessage

from Functions import constants as const
from Functions.notify import bundle
from Functions.notify.mail_thread import (
    MAIL_THREAD_ENV,
    append_thread_chain,
    read_closed_threads,
    read_mail_thread,
    write_mail_thread,
)
from Functions.notify.mailer import Mailer
from Functions.notify.summary import RunSummary


class Transport:
    def __init__(self):
        self.sent = []

    async def __call__(self, message):
        self.sent.append(message)


def test_every_server_mail_carries_its_own_message_id():
    transport = Transport()
    client = Mailer(
        transport=transport, llm=lambda p: "i",
        recipient="a@test", sender="a@test",
        in_reply_to="<config@test>", thread_subject="BRAIN RUN",
    )
    try:
        assert client.send_summary(["done"]) is True
    finally:
        client.stop()

    sent = transport.sent[0]
    message_id = sent["Message-ID"]
    assert message_id and message_id.startswith("<brain-")
    assert sent["In-Reply-To"] == "<config@test>"


def test_build_notify_appends_to_the_thread_chain(monkeypatch, tmp_path):
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)
    root = EmailMessage()
    root["Subject"] = "BRAIN RUN"
    root["Message-ID"] = "<config@test>"
    thread = write_mail_thread(root, label="20261227-120000")
    monkeypatch.setenv(MAIL_THREAD_ENV, json.dumps(thread))

    transport = Transport()
    class FakeLogin:
        persona_url_path = tmp_path / "persona_url.txt"

        def start_session(self, email, password):
            return None

        def save_session(self, session):
            pass

    notification = bundle.build_notify(
        {"NOTIFY_ENABLED": True, "LOGIN_DAILY_LIMIT": 15,
         "MAX_PERSONA_ATTEMPTS": 1, "PERSONA_POLL_INTERVAL": 3600,
         "SESSION_RENEW_POLL_SECONDS": 3600}, FakeLogin(),
        mailer_class=lambda **kwargs: Mailer(
            transport=transport, llm=lambda p: "i", **kwargs),
    )
    assert notification is not None
    try:
        assert notification.mailer.send_summary(["done"]) is True
        assert notification.mailer.send_notice(["x"]) is True
    finally:
        notification.stop()

    ids = [message["Message-ID"] for message in transport.sent]
    assert len(ids) == 2
    assert set(ids) <= set(read_mail_thread()["chain"].split())
    for message in transport.sent:
        assert "<config@test>" in message["References"]


def test_append_thread_chain_is_noop_without_a_thread(monkeypatch, tmp_path):
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)
    append_thread_chain("<orphan@test>")
    assert read_mail_thread() == {}


def test_summary_closes_the_chain_of_the_run(monkeypatch, tmp_path):
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)
    root = EmailMessage()
    root["Subject"] = "BRAIN RUN"
    root["Message-ID"] = "<config@test>"
    write_mail_thread(root, label="20261227-120000")
    append_thread_chain("<persona@test>")

    class Notify:
        class run_state:
            skips = {}
            reason = None

        class counter:
            @staticmethod
            def used():
                return 1

            limit = 15

        class mailer:
            @staticmethod
            def send_summary(lines, attachments=None):
                return True

    class Guard:
        refresh_count = 0
        count_401 = 0
        persona_failed = False

    RunSummary(Notify(), None, Guard(), "2026-12-27T12:00:00+07:00").mail()

    closed = read_closed_threads()
    assert len(closed) == 1
    assert "<persona@test>" in closed[0]["chain"].split()
