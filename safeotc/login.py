"""Sign-in for the whole site. On when SAFEOTC_LOGIN_USER and SAFEOTC_LOGIN_HASH are set.

    python -m safeotc.login        # asks for a password and prints its hash

One shared account keeps a demo private. For real members, use your identity provider instead.
"""

from __future__ import annotations

import base64
import getpass
import hashlib
import hmac
import os
import time

from safeotc.crypto import Crypto

COOKIE = "safeotc_login"
HOURS = 8
_N, _R, _P = 2**15, 8, 1

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>Sign in to SafeOTC</title>
<style>
body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#f8fafc;color:#0f172a;
font:16px/1.5 system-ui,sans-serif}}
form{{width:min(22rem,calc(100% - 2rem));background:#fff;border:1px solid #cbd5e1;
border-radius:16px;padding:28px;box-sizing:border-box}}
h1{{margin:0 0 20px;font-size:24px}} label{{display:block;margin:0 0 16px;font-weight:600}}
input{{display:block;width:100%;box-sizing:border-box;margin-top:6px;padding:11px 14px;font:inherit;
border:1px solid #94a3b8;border-radius:12px}}
button{{width:100%;padding:12px;border:0;border-radius:12px;background:#047857;color:#fff;
font:600 16px system-ui,sans-serif;cursor:pointer}}
p{{margin:0 0 16px;color:#9f1239}}
</style></head><body><form method="post" action="/login"><h1>Sign in to SafeOTC</h1>{message}
<label>User name<input name="user" autocomplete="username" required autofocus></label>
<label>Password<input name="password" type="password" autocomplete="current-password" required>
</label><button>Sign in</button></form></body></html>"""


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=2**26)
    return ".".join(base64.urlsafe_b64encode(x).decode().rstrip("=") for x in (salt, key))


def password_ok(password: str, stored: str) -> bool:
    salt = stored.split(".")[0]
    raw = base64.urlsafe_b64decode(salt + "=" * (-len(salt) % 4))
    return hmac.compare_digest(hash_password(password, raw), stored)


def make_cookie(crypto: Crypto) -> str:
    expires = int(time.time()) + HOURS * 3600
    return f"{expires}.{crypto.link_signature('login', expires)}"


def cookie_ok(crypto: Crypto, cookie: str) -> bool:
    expires, _, signature = cookie.partition(".")
    return expires.isdecimal() and crypto.link_ok("login", int(expires), signature)


def page(failed: bool = False) -> str:
    message = '<p role="alert">That user name or password is wrong.</p>' if failed else ""
    return PAGE.format(message=message)


if __name__ == "__main__":
    print(hash_password(getpass.getpass("Password: ")))
