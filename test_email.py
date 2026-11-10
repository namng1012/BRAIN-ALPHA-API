"""Send one test email to check that the SMTP credentials work."""

import asyncio
import os

import aiosmtplib
from dotenv import load_dotenv
from email.message import EmailMessage


async def send_test_email():
    load_dotenv()

    message = EmailMessage()
    message["From"] = os.environ["SMTP_USER"]
    message["To"] = os.environ["NOTIFY_EMAIL"]
    message["Subject"] = "Test email"
    message.set_content("Hello world")

    port = int(os.environ["SMTP_PORT"])
    # Port 465 is implicit TLS (SSL from the first byte); 587 is STARTTLS.
    use_tls = port == 465
    start_tls = None if use_tls else True

    recipient_errors, response = await aiosmtplib.send(
        message,
        hostname=os.environ["SMTP_HOST"],
        port=port,
        use_tls=use_tls,
        start_tls=start_tls,
        username=os.environ["SMTP_USER"],
        password=os.environ["SMTP_PASSWORD"],
        timeout=30,
    )
    return recipient_errors, response


if __name__ == "__main__":
    errors, response = asyncio.run(send_test_email())
    print(f"sent: {response}")
    print(f"recipient errors: {errors}")
