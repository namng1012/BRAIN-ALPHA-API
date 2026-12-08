"""Gửi mail trigger để chạy pipeline từ xa.

Mail phải **gửi tới** `SMTP_USER` (account của máy) — đó là mailbox mà
watcher theo dõi. Subject phải là `BRAIN RUN`, không phân biệt hoa
thường; `Re:` và `Fwd:` không kích hoạt.

Thân mail có thể chứa các knob của run, mỗi dòng một `KEY=VALUE`:

    REGION=USA,EUR
    DELAY=0,1
    UNIVERSE=TOP3000
    THEME_FIELD=model
    SUB_CATEGORY=model-mlai-models
    DATASET=model109
    NEUTRALIZATION=MARKET,INDUSTRY
    FIELD_COUNTS=2,3
    ALPHA_COUNT=20
    WORKERS=8
    MODE=theme

Bảy knob thu hẹp (REGION, DELAY, UNIVERSE, THEME_FIELD, SUB_CATEGORY,
DATASET, NEUTRALIZATION) đều có cùng một nghĩa: **giá trị rỗng là "tất
cả"**, giá trị có là "ép". `MODE=regular` bỏ qua cả bảy: chạy mọi
region, mọi category, mọi neutralization. `MODE=theme` (mặc định) và
`MODE=theme-regular` làm theo chúng.

Chạy thử mà không gửi (mặc định):

    uv run scripts/send_trigger.py --region USA --theme-field model \
        --field-counts 2,3 --alpha-count 20

Gửi thật:

    uv run scripts/send_trigger.py --region USA --theme-field model \
        --field-counts 2,3 --alpha-count 20 --send

Dừng run đang chạy (subject `BRAIN STOP`):

    uv run scripts/send_trigger.py --stop --send
"""

import argparse
import os
import smtplib
import sys
from email.message import EmailMessage

from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from Functions.notify.mail_thread import read_mail_thread

# Subject mà watcher chờ. Phải trùng `TRIGGER_SUBJECT` trong `main.py`.
TRIGGER_SUBJECT = "BRAIN RUN"

# Subject dừng run. Phải trùng `TRIGGER_STOP_SUBJECT` trong `main.py`.
TRIGGER_STOP_SUBJECT = "BRAIN STOP"


def send(sender, recipient, subject, body, in_reply_to=None, references=None):
    """Gửi mail. True khi gửi được."""
    port = int(os.environ["SMTP_PORT"])
    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = subject
    # The reply headers are what keep the mails of one run inside one
    # conversation of the mailbox. Without them every mail of a run is a
    # mail of its own and the operator gets a dozen separate threads.
    if in_reply_to:
        message["In-Reply-To"] = in_reply_to
    if references:
        message["References"] = references
    message.set_content(body)
    # Port 465 là TLS ẩn (SSL từ byte đầu); 587 là STARTTLS.
    if port == 465:
        with smtplib.SMTP_SSL(os.environ["SMTP_HOST"], port, timeout=30) as server:
            server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            server.send_message(message)
    else:
        with smtplib.SMTP(os.environ["SMTP_HOST"], port, timeout=30) as server:
            server.starttls()
            server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            server.send_message(message)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--send", action="store_true",
                        help="gửi thật (mặc định chỉ in ra, không gửi)")
    parser.add_argument("--stop", action="store_true",
                        help=f"dừng run đang chạy (subject {TRIGGER_STOP_SUBJECT})")
    parser.add_argument("--region", default=None,
                        help="REGION — region codes, phân tách bằng dấu phẩy")
    parser.add_argument("--delay", default=None,
                        help="DELAY — delay codes, phân tách bằng dấu phẩy")
    parser.add_argument("--universe", default=None,
                        help="UNIVERSE — universe names, phân tách bằng dấu phẩy")
    parser.add_argument("--theme-field", default=None,
                        help="THEME_FIELD — categoryid values, phân tách bằng dấu phẩy")
    parser.add_argument("--sub-category", default=None,
                        help="SUB_CATEGORY — subcategoryid values, phân tách bằng dấu phẩy")
    parser.add_argument("--dataset", default=None,
                        help="DATASET — datasetid values, phân tách bằng dấu phẩy")
    parser.add_argument("--neutralization", default=None,
                        help="NEUTRALIZATION — neutralization modes, phân tách bằng dấu phẩy")
    parser.add_argument("--mode", default=None,
                        choices=["theme", "regular", "theme-regular", "theme_regular"],
                        help="MODE — theme: theo các knob thu hẹp, ngưỡng 1.0; "
                             "regular: mọi region, mọi category, ngưỡng của platform; "
                             "theme-regular: theo các knob thu hẹp, ngưỡng của platform")
    parser.add_argument("--field-counts", default=None,
                        help="FIELD_COUNTS — số lá của expression, phân tách bằng dấu phẩy")
    parser.add_argument("--alpha-count", type=int, default=None,
                        help="ALPHA_COUNT — số alpha mỗi entry của FIELD_COUNTS")
    parser.add_argument("--workers", type=int, default=None,
                        help="WORKERS — số worker process")
    args = parser.parse_args()

    load_dotenv()
    account = os.environ["SMTP_USER"]
    sender = os.environ.get("NOTIFY_EMAIL", account)
    # The mail has to go to the mailbox the watcher reads. A mail to
    # another address is never seen, so there is no option to change it.
    recipient = account

    knobs = []
    if args.region:
        knobs.append(f"REGION={args.region}")
    if args.delay:
        knobs.append(f"DELAY={args.delay}")
    if args.universe:
        knobs.append(f"UNIVERSE={args.universe}")
    if args.theme_field:
        knobs.append(f"THEME_FIELD={args.theme_field}")
    if args.sub_category:
        knobs.append(f"SUB_CATEGORY={args.sub_category}")
    if args.dataset:
        knobs.append(f"DATASET={args.dataset}")
    if args.neutralization:
        knobs.append(f"NEUTRALIZATION={args.neutralization}")
    if args.mode:
        knobs.append(f"MODE={args.mode}")
    if args.field_counts:
        knobs.append(f"FIELD_COUNTS={args.field_counts}")
    if args.alpha_count is not None:
        knobs.append(f"ALPHA_COUNT={args.alpha_count}")
    if args.workers is not None:
        knobs.append(f"WORKERS={args.workers}")
    body = "\n".join(knobs) if knobs else "Start a run."

    # The STOP mail has no knob: it does not start a run, it ends one.
    subject = TRIGGER_SUBJECT
    in_reply_to = None
    references = None
    if args.stop:
        # The body carries the word of the stop, because the subject of a
        # reply is the subject of the mail it answers: a STOP that answers
        # the thread of the run is titled "Re: BRAIN RUN" and would
        # otherwise look like an ordinary reply.
        body = "BRAIN STOP"
        thread = read_mail_thread()
        if thread:
            subject = f"Re: {thread.get('subject') or TRIGGER_SUBJECT}"
            in_reply_to = thread.get("in_reply_to")
            references = thread.get("references")
        else:
            subject = TRIGGER_STOP_SUBJECT

    if not args.send:
        print("DRY RUN — chưa gửi. Thêm --send để gửi thật.")
        print(f"  From:     {sender}")
        print(f"  To:       {recipient}")
        print(f"  Subject:  {subject}")
        if in_reply_to:
            print(f"  Reply to: {in_reply_to}")
        print(f"  Body:")
        for line in body.splitlines():
            print(f"    {line}")
        return 0

    send(sender, recipient, subject, body, in_reply_to=in_reply_to,
         references=references)
    print(f"đã gửi: subject={subject!r} to={recipient}")
    if knobs:
        print("knobs của run:")
        for line in knobs:
            print(f"  {line}")
    print("watcher poll mỗi 60 s — run sẽ bắt đầu trong khoảng 1 phút.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
