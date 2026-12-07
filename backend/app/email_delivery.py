"""SMTP delivery for email sign-in codes."""

import smtplib
import ssl
from email.message import EmailMessage

from app.config import get_settings


def send_sign_in_code(*, recipient: str, code: str) -> None:
    settings = get_settings()
    host = settings.smtp_host
    username = settings.smtp_username
    password = settings.smtp_password.get_secret_value()
    if not all((host, username, password)):
        raise RuntimeError("SMTP delivery is not configured")
    message = EmailMessage()
    message["From"] = username
    message["To"] = recipient
    message["Subject"] = "Your Namma Ride sign-in code"
    message.set_content(
        f"Your Namma Ride sign-in code is {code}.\n\n"
        "If you did not request this code, you can ignore this email."
    )
    with smtplib.SMTP_SSL(
        host, 465, timeout=10, context=ssl.create_default_context()
    ) as smtp:
        smtp.login(username, password)
        smtp.send_message(message, from_addr=username, to_addrs=[recipient])
