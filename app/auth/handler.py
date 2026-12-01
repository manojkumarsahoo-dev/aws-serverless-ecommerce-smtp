"""Sign-up with our own email OTP (replaces Cognito's 24-hour confirmation code).

Routes (public):
  POST /api/auth/register    {email, password}  -> creates a DISABLED Cognito user + emails an OTP
  POST /api/auth/send-otp    {email}            -> new OTP (the previous one stops working)
  POST /api/auth/verify-otp  {email, code}      -> correct code enables the user

OTP rules: 6 digits, valid 5 minutes, only the newest code works, max 5 wrong tries,
30 s between sends. Only a salted hash of the code is stored (DynamoDB, TTL cleanup).
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formataddr

import boto3

POOL_ID = os.environ["USER_POOL_ID"]
SMTP_HOST = os.environ["SMTP_HOST"]
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USERNAME = os.environ["SMTP_USERNAME"]
FROM_EMAIL = os.environ["FROM_EMAIL"]
PASSWORD_PARAM = os.environ["SMTP_PASSWORD_PARAM"]

ALLOWED_DOMAINS = {d.strip().lower() for d in os.environ.get("ALLOWED_DOMAINS", "").split(",") if d.strip()}
# Throwaway-mailbox providers (extend as you like)
DISPOSABLE = {
    "mailinator.com", "guerrillamail.com", "guerrillamail.net", "10minutemail.com", "temp-mail.org",
    "tempmail.com", "yopmail.com", "trashmail.com", "sharklasers.com", "getnada.com", "dispostable.com",
    "throwawaymail.com", "maildrop.cc", "fakeinbox.com", "mailnesia.com", "mintemail.com", "mohmal.com",
}
REGISTER_PER_IP_HOUR = 5
OTP_SEND_PER_IP_HOUR = 10

OTP_TTL = 300        # seconds a code stays valid
COOLDOWN = 30        # seconds between two sends to the same email
MAX_ATTEMPTS = 5     # wrong tries before the code is burned

idp = boto3.client("cognito-idp")
ssm = boto3.client("ssm")
table = boto3.resource("dynamodb").Table(os.environ["OTP_TABLE"])
_smtp_password = None
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ApiError(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message


def resp(code, body):
    return {"statusCode": code, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}


def smtp_password():
    global _smtp_password
    if _smtp_password is None:
        _smtp_password = ssm.get_parameter(Name=PASSWORD_PARAM, WithDecryption=True)["Parameter"]["Value"]
    return _smtp_password


def send_mail(to, code):
    msg = EmailMessage()
    msg["Subject"] = "Your ShopNova verification code"
    msg["From"] = formataddr(("ShopNova", FROM_EMAIL))
    msg["To"] = to
    msg.set_content(
        f"Your ShopNova verification code is {code}\n\n"
        f"It expires in {OTP_TTL // 60} minutes. Only the newest code works.\n"
        "If you did not request it, ignore this email.\n"
    )
    ctx = ssl.create_default_context()
    server = (
        smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=10, context=ctx)
        if SMTP_PORT == 465
        else smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10)
    )
    with server:
        if SMTP_PORT != 465:
            server.starttls(context=ctx)
        server.login(SMTP_USERNAME, smtp_password())
        server.send_message(msg)


def digest(salt, code):
    return hashlib.sha256((salt + code).encode()).hexdigest()


def issue_otp(email):
    now = int(time.time())
    old = table.get_item(Key={"email": email}).get("Item")
    if old and now - int(old["sent_at"]) < COOLDOWN:
        raise ApiError(429, f"Please wait {COOLDOWN} seconds before requesting another code")
    code = f"{secrets.randbelow(10**6):06d}"
    salt = secrets.token_hex(8)
    token = secrets.token_urlsafe(24)  # handed only to the browser that asked; must come back with the code
    # put_item REPLACES the old record, so every earlier code stops working immediately
    table.put_item(Item={
        "email": email,
        "salt": salt,
        "hash": digest(salt, code),
        "token_hash": hashlib.sha256(token.encode()).hexdigest(),
        "attempts": 0,
        "sent_at": now,
        "expires_at": now + OTP_TTL,
        "ttl": now + OTP_TTL + 300,
    })
    try:
        send_mail(email, code)
    except (smtplib.SMTPException, OSError) as e:
        print(f"SMTP send failed for {email}: {type(e).__name__}: {e}")
        raise ApiError(502, "Could not send the email, please try again later")
    return token


def canonical(email):
    """One mailbox = one account: reject +aliases, fold Gmail dots / googlemail.com."""
    email = str(email).strip().lower()
    if not EMAIL_RE.match(email):
        raise ApiError(400, "Enter a valid email address")
    local, domain = email.rsplit("@", 1)
    if "+" in local:
        raise ApiError(400, "Email aliases with '+' are not allowed - use your main address")
    if domain in ("gmail.com", "googlemail.com"):
        local, domain = local.replace(".", ""), "gmail.com"
    return f"{local}@{domain}"


def client_ip(event):
    # CloudFront appends the real viewer IP at the END of X-Forwarded-For (earlier entries can be spoofed)
    xff = (event.get("headers") or {}).get("x-forwarded-for", "")
    if xff:
        return xff.split(",")[-1].strip()
    return event["requestContext"]["http"]["sourceIp"]


def ip_limit(kind, ip, maximum):
    """Allow at most `maximum` calls per IP per hour (counter row in the OTP table)."""
    key, now = f"ip#{kind}#{ip}", int(time.time())
    item = table.get_item(Key={"email": key}).get("Item")
    if item and int(item["ttl"]) > now:
        if int(item["cnt"]) >= maximum:
            raise ApiError(429, "Too many requests from your network - try again later")
        item["cnt"] = int(item["cnt"]) + 1
    else:
        item = {"email": key, "cnt": 1, "ttl": now + 3600}
    table.put_item(Item=item)


def get_user(email):
    try:
        return idp.admin_get_user(UserPoolId=POOL_ID, Username=email)
    except idp.exceptions.UserNotFoundException:
        return None


def register(body, ip):
    email = canonical(body.get("email", ""))
    password = str(body.get("password", ""))
    domain = email.rsplit("@", 1)[1]
    if domain in DISPOSABLE:
        raise ApiError(400, "Disposable email addresses are not allowed")
    if ALLOWED_DOMAINS and domain not in ALLOWED_DOMAINS:
        raise ApiError(400, "Sign-up is limited to: " + ", ".join(sorted(ALLOWED_DOMAINS)))
    ip_limit("register", ip, REGISTER_PER_IP_HOUR)

    user = get_user(email)
    if user and user["Enabled"]:
        raise ApiError(409, "An account with this email already exists - log in instead")

    created = False
    if not user:
        idp.admin_create_user(
            UserPoolId=POOL_ID, Username=email, MessageAction="SUPPRESS",
            UserAttributes=[{"Name": "email", "Value": email}, {"Name": "email_verified", "Value": "false"}],
        )
        created = True
    try:
        idp.admin_set_user_password(UserPoolId=POOL_ID, Username=email, Password=password, Permanent=True)
    except idp.exceptions.InvalidPasswordException as e:
        if created:
            idp.admin_delete_user(UserPoolId=POOL_ID, Username=email)
        raise ApiError(400, e.response["Error"]["Message"])
    if created:
        idp.admin_disable_user(UserPoolId=POOL_ID, Username=email)  # cannot log in until the OTP is verified
    return {"message": "Verification code sent", "token": issue_otp(email)}


def send_otp(body, ip):
    try:
        email = canonical(body.get("email", ""))
    except ApiError:
        return {"message": "If this account still needs verification, a new code was sent"}
    ip_limit("otp", ip, OTP_SEND_PER_IP_HOUR)
    user = get_user(email)
    # same answer shape either way (fake token when nothing was sent), so this cannot
    # be used to find out who has an account
    token = issue_otp(email) if user and not user["Enabled"] else secrets.token_urlsafe(24)
    return {"message": "If this account still needs verification, a new code was sent", "token": token}


def verify_otp(body, ip):
    code = str(body.get("code", "")).strip()
    bad = ApiError(400, "Code expired or not found - request a new code")
    try:
        email = canonical(body.get("email", ""))
    except ApiError:
        raise bad
    item = table.get_item(Key={"email": email}).get("Item")
    if not item or int(item["expires_at"]) < time.time():
        raise bad
    attempts = int(table.update_item(
        Key={"email": email}, UpdateExpression="ADD attempts :one",
        ExpressionAttributeValues={":one": 1}, ReturnValues="UPDATED_NEW",
    )["Attributes"]["attempts"])
    if attempts > MAX_ATTEMPTS:
        table.delete_item(Key={"email": email})
        raise ApiError(400, "Too many wrong attempts - request a new code")
    token_hash = hashlib.sha256(str(body.get("token", "")).encode()).hexdigest()
    if not hmac.compare_digest(token_hash, item["token_hash"]):
        raise ApiError(400, "This code was requested from a different browser or device - request a new code here")
    if not hmac.compare_digest(digest(item["salt"], code), item["hash"]):
        raise ApiError(400, f"Wrong code ({MAX_ATTEMPTS - attempts} tries left)")

    table.delete_item(Key={"email": email})  # one-time use
    idp.admin_update_user_attributes(
        UserPoolId=POOL_ID, Username=email, UserAttributes=[{"Name": "email_verified", "Value": "true"}]
    )
    idp.admin_enable_user(UserPoolId=POOL_ID, Username=email)
    return {"message": "Email verified"}


ROUTES = {"register": register, "send-otp": send_otp, "verify-otp": verify_otp}


def handler(event, context):
    try:
        action = event["rawPath"].rstrip("/").rsplit("/", 1)[-1]
        fn = ROUTES.get(action)
        if not fn:
            raise ApiError(404, "Not found")
        return resp(200, fn(json.loads(event.get("body") or "{}"), client_ip(event)))
    except ApiError as e:
        return resp(e.code, {"message": e.message})
    except json.JSONDecodeError:
        return resp(400, {"message": "Invalid request"})
