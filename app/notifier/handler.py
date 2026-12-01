"""Sends the order-confirmation email over SMTP (triggered by EventBridge).

Works with any SMTP server: Amazon SES SMTP interface, Gmail, Brevo, Mailgun,
SendGrid, your own server, ...

Config (Lambda environment variables):
  SMTP_HOST, SMTP_PORT, SMTP_USERNAME, FROM_EMAIL
  SMTP_PASSWORD_PARAM  -> name of the SSM SecureString parameter holding the password
Port 465 uses implicit TLS; any other port (587 / 2587 / 25) uses STARTTLS.
"""
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr
from html import escape

import boto3

SMTP_HOST = os.environ["SMTP_HOST"]
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USERNAME = os.environ["SMTP_USERNAME"]
FROM_EMAIL = os.environ["FROM_EMAIL"]
FROM_NAME = os.environ.get("FROM_NAME", "ShopNova")
PASSWORD_PARAM = os.environ["SMTP_PASSWORD_PARAM"]

ssm = boto3.client("ssm")
_password = None  # cached across warm invocations


def get_password():
    global _password
    if _password is None:
        _password = ssm.get_parameter(Name=PASSWORD_PARAM, WithDecryption=True)["Parameter"]["Value"]
    return _password


def build_message(to, d):
    lines = [f"- {i['name']} x{i['qty']}  (${float(i['price']):.2f} each)" for i in d["items"]]
    text = (
        "Thanks for shopping at ShopNova!\n\n"
        "Your order has been received:\n\n"
        + "\n".join(lines)
        + f"\n\nTotal: ${float(d['total']):.2f}\n\nWe will let you know when it ships.\n"
    )
    rows = "".join(
        f"<li>{escape(str(i['name']))} &times; {int(i['qty'])} "
        f"(${float(i['price']):.2f} each)</li>"
        for i in d["items"]
    )
    html = (
        "<p>Thanks for shopping at ShopNova!</p><p>Your order has been received:</p>"
        f"<ul>{rows}</ul><p><b>Total: ${float(d['total']):.2f}</b></p>"
        "<p>We will let you know when it ships.</p>"
    )
    msg = EmailMessage()
    msg["Subject"] = "Your ShopNova order confirmation"
    msg["From"] = formataddr((FROM_NAME, FROM_EMAIL))
    msg["To"] = to
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    return msg


def send(msg):
    ctx = ssl.create_default_context()
    if SMTP_PORT == 465:
        server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=10, context=ctx)
    else:
        server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10)
    with server:
        if SMTP_PORT != 465:
            server.starttls(context=ctx)
        server.login(SMTP_USERNAME, get_password())
        server.send_message(msg)


def handler(event, context):
    d = event["detail"]
    to = d.get("email")
    if not to:
        print("No email on event, skipping")
        return

    try:
        send(build_message(to, d))
        print(f"Confirmation sent to {to}")
    except (smtplib.SMTPException, OSError) as e:
        # e.g. bad credentials, recipient rejected, SMTP host unreachable.
        # Log, do not retry forever.
        print(f"SMTP send failed for {to}: {type(e).__name__}: {e}")
