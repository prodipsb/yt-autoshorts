"""Admin login for the web studio (session cookie, env-configured).

Env (.env or real environment):
  ADMIN_USERNAME        default "admin"
  ADMIN_PASSWORD_HASH   werkzeug hash (preferred). Make one: python -m autoshorts.auth
  ADMIN_PASSWORD        plain fallback (avoid in production)
  SECRET_KEY            session signing key; auto-generated into secrets/.session_key if unset
  COOKIE_SECURE=1       set when served over HTTPS
If no password is configured, the UI refuses to start on a non-loopback host.
"""
from __future__ import annotations

import hmac
import os
import secrets as pysecrets
import time
from pathlib import Path
from urllib.parse import urlparse

from flask import jsonify, redirect, render_template_string, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

SESSION_HOURS = 12
_fails: dict[str, list[float]] = {}
MAX_FAILS, WINDOW = 5, 300

LOGIN_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign in · Shorts Studio</title><style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f4f5f7;font:15px system-ui,sans-serif;color:#111}
form{background:#fff;padding:32px;border-radius:14px;box-shadow:0 8px 30px rgba(0,0,0,.08);width:min(360px,92vw)}
h1{font-size:20px;margin:0 0 20px}label{display:block;font-size:13px;margin:14px 0 6px;color:#555}
input{width:100%;padding:10px 12px;border:1px solid #d5d8de;border-radius:8px;font:inherit}
button{margin-top:22px;width:100%;padding:11px;border:0;border-radius:8px;background:#111;color:#fff;font:inherit;font-weight:600;cursor:pointer}
.err{background:#fde8e8;color:#9b1c1c;padding:9px 12px;border-radius:8px;margin-bottom:6px;font-size:13px}
</style></head><body><form method="post" action="{{ url_for('login') }}">
<h1>Shorts Studio</h1>{% if error %}<div class="err">{{ error }}</div>{% endif %}
<input type="hidden" name="next" value="{{ next }}">
<label>Username</label><input name="username" autocomplete="username" autofocus required>
<label>Password</label><input name="password" type="password" autocomplete="current-password" required>
<button>Sign in</button></form></body></html>"""


def password_configured() -> bool:
    return bool(os.environ.get("ADMIN_PASSWORD_HASH") or os.environ.get("ADMIN_PASSWORD"))


def _secret_key() -> str:
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    p = Path("secrets/.session_key")
    if not p.exists():
        p.parent.mkdir(exist_ok=True)
        p.write_text(pysecrets.token_hex(32))
        p.chmod(0o600)
    return p.read_text().strip()


def _verify(username: str, password: str) -> bool:
    user_ok = hmac.compare_digest(username, os.environ.get("ADMIN_USERNAME", "admin"))
    h = os.environ.get("ADMIN_PASSWORD_HASH")
    pw_ok = check_password_hash(h, password) if h else hmac.compare_digest(password, os.environ.get("ADMIN_PASSWORD", "\0"))
    return user_ok and pw_ok


def _safe_next(target: str) -> str:
    u = urlparse(target or "")
    return target if target.startswith("/") and not target.startswith("//") and not u.netloc else "/"


def init_auth(app) -> None:
    app.secret_key = _secret_key()
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1",
        PERMANENT_SESSION_LIFETIME=SESSION_HOURS * 3600,
    )

    @app.before_request
    def _guard():
        if request.endpoint in ("login", "healthz"):
            return None
        if not session.get("admin"):
            if request.path.startswith(("/api/", "/media/")):
                return jsonify({"error": "Not signed in"}), 401
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        # CSRF defence in depth on top of SameSite=Strict: same-origin only for writes
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("Origin")
            if origin and urlparse(origin).netloc != request.host:
                return jsonify({"error": "Bad origin"}), 403
        return None

    @app.after_request
    def _headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if request.path.startswith("/api/") or session.get("admin"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/healthz")
    def healthz():
        return "ok"

    @app.route("/login", methods=["GET", "POST"])
    def login():
        nxt = _safe_next(request.values.get("next", "/"))
        if request.method == "GET":
            return render_template_string(LOGIN_HTML, error=None, next=nxt)
        ip = request.remote_addr or "?"
        now = time.time()
        recent = [t for t in _fails.get(ip, []) if now - t < WINDOW]
        if len(recent) >= MAX_FAILS:
            return render_template_string(LOGIN_HTML, error="Too many attempts. Try again in a few minutes.", next=nxt), 429
        if _verify(request.form.get("username", ""), request.form.get("password", "")):
            _fails.pop(ip, None)
            session.clear()
            session["admin"] = True
            session.permanent = True
            return redirect(nxt)
        _fails[ip] = recent + [now]
        time.sleep(0.6)
        return render_template_string(LOGIN_HTML, error="Invalid username or password.", next=nxt), 401

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))


if __name__ == "__main__":
    import getpass
    print("ADMIN_PASSWORD_HASH=" + generate_password_hash(getpass.getpass("New admin password: ")))
