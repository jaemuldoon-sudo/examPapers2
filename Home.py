import streamlit as st
import streamlit.components.v1 as components
import re
import os
import json
from anthropic import Anthropic
import random
from datetime import datetime, timezone, timedelta
import requests
import html
import time
import hmac
import hashlib
import base64
from supabase import create_client

#PAGE CONFIG (MUST BE FIRST ST COMMAND)
st.set_page_config(page_title="Leaving Certificate Honours Maths", layout="centered")



# ===========================================================================
# LOGIN + PAYWALL GATE
# Paste this block immediately AFTER st.set_page_config(...) and BEFORE the
# rest of your app. Nothing below this block runs until the user is logged in
# AND has paid. Works the same in all four apps (LCH/LCO/JCH/JCO).
#
# Required imports (add near the top of the file with your other imports):
#     import random
#     from datetime import datetime, timezone, timedelta
#     import requests
#     from supabase import create_client
#
# Required environment variables on this app's Railway service:
#     SUPABASE_URL, SUPABASE_ANON_KEY, SUPABASE_SERVICE_KEY,
#     STRIPE_PAYMENT_LINK, ADMIN_EMAIL, ADMIN_NOTIFY_EMAIL,
#     RESEND_API_KEY, ADMIN_CODE_FROM
# ===========================================================================

_SESSION_HOURS = 3

_SUPABASE_URL = os.getenv("SUPABASE_URL")
_SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY")
_STRIPE_PAYMENT_LINK = os.getenv("STRIPE_PAYMENT_LINK")
_ADMIN_EMAIL = (os.getenv("ADMIN_EMAIL") or "").strip().lower()
_ADMIN_NOTIFY_EMAIL = os.getenv("ADMIN_NOTIFY_EMAIL")
_RESEND_API_KEY = os.getenv("RESEND_API_KEY")
_ADMIN_CODE_FROM = os.getenv("ADMIN_CODE_FROM", "noreply@aimaths.ie")

# Which level THIS app serves: LCH / LCO / JCH / JCO. Set per Railway service.
# If unset, the app simply doesn't tag users (safe no-op).
_APP_LEVEL = (os.getenv("APP_LEVEL", "") or "").strip().upper()
_VALID_LEVELS = {"LCH", "LCO", "JCH", "JCO"}

_auth_supabase = create_client(_SUPABASE_URL, _SUPABASE_ANON_KEY)

# ---------------------------------------------------------------------------
# FREE TASTER MODE  (?free  or  ?free=<worksheet id>, optional &src=ig/fb/tt)
# Anyone can open it without logging in or paying. Only worksheets listed in
# the FREE_WORKSHEET_IDS env var (comma-separated, e.g. "5" or "5,10") can be
# opened this way; the first one is shown for a plain ?free link.
# ---------------------------------------------------------------------------
_FREE_IDS = [s.strip() for s in os.getenv("FREE_WORKSHEET_IDS", "").split(",") if s.strip().isdigit()]
_FREE_MODE = "free" in st.query_params and bool(_FREE_IDS)


def _has_paid(email):
    res = _auth_supabase.rpc("check_paid", {"user_email": email}).execute()
    return bool(res.data)


def _log_login(email):
    _auth_supabase.rpc("record_login", {"user_email": email}).execute()
    _record_level(email)


def _record_level(email):
    """Tag the user with this app's level (LCH/LCO/JCH/JCO), so worksheets can
    be targeted by level. Runs via a security-definer RPC so RLS doesn't block
    it. Never blocks login if it fails, and does nothing if APP_LEVEL is unset
    or invalid."""
    if _APP_LEVEL not in _VALID_LEVELS:
        return
    try:
        _auth_supabase.rpc("set_user_level",
                           {"user_email": email, "user_level": _APP_LEVEL}).execute()
    except Exception:
        pass  # tagging is best-effort; a failure must not stop the student


def _auth_logout(message=None):
    for k in ["email", "login_time", "code_sent", "pending_email",
              "admin_unlocked", "admin_code", "admin_code_sent"]:
        st.session_state.pop(k, None)
    if message:
        st.warning(message)


def _send_admin_code(code):
    try:
        r = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {_RESEND_API_KEY}"},
            json={
                "from": f"aimaths.ie admin <{_ADMIN_CODE_FROM}>",
                "to": [_ADMIN_NOTIFY_EMAIL],
                "subject": "Your aimaths.ie admin unlock code",
                "html": ("<p>Your admin unlock code is:</p>"
                         f"<p style='font-size:28px;font-weight:bold;letter-spacing:4px;'>{code}</p>"
                         "<p>If you didn't request this, someone is trying to open the admin panel.</p>"),
            },
            timeout=15,
        )
        return r.status_code in (200, 201)
    except Exception:
        return False


_APP_URL = os.getenv("APP_URL", "https://aimaths.ie")
_WORKSHEET_FROM = os.getenv("WORKSHEET_FROM", _ADMIN_CODE_FROM)


# ---------------------------------------------------------------------------
# ONE-CLICK LOGIN LINKS
# Each student's email link carries a signed, time-limited key (?t=...).
# Opening it logs them in, in any browser or tab, without a login code.
# Needs LINK_SECRET on Railway (any long random string). Without it, links
# still work but students log in the normal way.
# ---------------------------------------------------------------------------
_LINK_SECRET = os.getenv("LINK_SECRET", "")
_LINK_DAYS = 14  # how long an email link keeps logging the student in


def _b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _make_login_token(email):
    exp = int(time.time()) + _LINK_DAYS * 86400
    payload = f"{email}|{exp}".encode()
    sig = hmac.new(_LINK_SECRET.encode(), payload, hashlib.sha256).digest()
    return f"{_b64(payload)}.{_b64(sig)}"


def _check_login_token(token):
    """Return the email inside a valid, unexpired token, otherwise None."""
    if not _LINK_SECRET or not token or "." not in token:
        return None
    try:
        p, s = token.split(".", 1)
        payload = _unb64(p)
        good = hmac.new(_LINK_SECRET.encode(), payload, hashlib.sha256).digest()
        if not hmac.compare_digest(good, _unb64(s)):
            return None
        email, exp = payload.decode().rsplit("|", 1)
        if int(exp) < time.time():
            return None
        return email
    except Exception:
        return None


def _worksheet_link(ws_id, email=None):
    """Link to one shared worksheet, e.g. https://aimaths.ie/?worksheet=12&t=...
    With an email (and LINK_SECRET set), the link also logs that student in."""
    url = f"{_APP_URL.rstrip('/')}/?worksheet={ws_id}"
    if email and _LINK_SECRET:
        url += f"&t={_make_login_token(email)}"
    return url


# ---------------------------------------------------------------------------
# WORKSHEET EMAIL (same branded design as the welcome email below)
# Placeholders filled in per student: {{TITLE}}, {{LINK}}, {{DAYS}}
# ---------------------------------------------------------------------------
_WORKSHEET_HTML = """<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
</head>
<body style="margin:0; padding:0; background-color:#f6f8fb; font-family:Arial, Helvetica, sans-serif;">

  <div style="display:none; max-height:0; overflow:hidden; mso-hide:all;">Your new worksheet is ready: {{TITLE}}. Every question has a full step-by-step solution.</div>

  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background-color:#f6f8fb; padding:24px 12px;">
    <tr>
      <td align="center">

        <!-- Card -->
        <table role="presentation" width="600" cellpadding="0" cellspacing="0" style="max-width:600px; width:100%; background-color:#ffffff; border-radius:16px; overflow:hidden; box-shadow:0 4px 18px rgba(18,50,79,0.08);">

          <!-- Header -->
          <tr>
            <td style="background:linear-gradient(135deg,#12324f 0%,#0074d4 100%); background-color:#12324f; padding:36px 30px; text-align:center;">
              <div style="font-size:32px; font-weight:bold; color:#ffffff; letter-spacing:1px;">aiMATHS</div>
              <div style="font-size:15px; color:#ffd23f; font-weight:bold; margin-top:6px; letter-spacing:0.5px;">WEEKLY MOCK-PREP WORKSHEET</div>
            </td>
          </tr>

          <!-- Body -->
          <tr>
            <td style="padding:34px 34px 10px 34px; color:#1f2d3d; font-size:16px; line-height:1.6;">
              <p style="margin:0 0 18px 0;">Hi,</p>
              <p style="margin:0 0 18px 0;">Your worksheet for this week is ready on <strong>aiMATHS</strong>. A new one lands every week between now and the mock exams &mdash; little and often is what makes it stick. Every question comes with a full step-by-step solution.</p>

              <!-- Worksheet box -->
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 22px 0; border:1px solid #e3e9f0; border-radius:12px;">
                <tr>
                  <td style="padding:16px 18px; color:#1f2d3d; font-size:15px; line-height:1.6;">
                    <div style="font-size:12px; font-weight:bold; letter-spacing:1px; color:#0074d4; text-transform:uppercase; margin-bottom:4px;">Worksheet</div>
                    <div style="font-size:18px; font-weight:bold; color:#12324f;">{{TITLE}}</div>
                  </td>
                </tr>
              </table>

              <p style="margin:0 0 10px 0; font-weight:bold; color:#12324f; font-size:17px;">How to get the most out of it:</p>
            </td>
          </tr>

          <!-- Steps -->
          <tr>
            <td style="padding:0 34px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
                <tr>
                  <td style="padding:10px 0; vertical-align:top; width:42px;">
                    <div style="width:30px; height:30px; background-color:#0074d4; color:#ffffff; border-radius:50%; text-align:center; line-height:30px; font-weight:bold;">1</div>
                  </td>
                  <td style="padding:10px 0; color:#1f2d3d; font-size:15px; line-height:1.5;">
                    <strong>Tap the button below</strong> to open the worksheet. It logs you straight in, with no code needed.
                  </td>
                </tr>
                <tr>
                  <td style="padding:10px 0; vertical-align:top;">
                    <div style="width:30px; height:30px; background-color:#0074d4; color:#ffffff; border-radius:50%; text-align:center; line-height:30px; font-weight:bold;">2</div>
                  </td>
                  <td style="padding:10px 0; color:#1f2d3d; font-size:15px; line-height:1.5;">
                    <strong>Try each question first</strong>, on paper, before you tap <em>Show Answer</em>. That's where the learning happens.
                  </td>
                </tr>
                <tr>
                  <td style="padding:10px 0; vertical-align:top;">
                    <div style="width:30px; height:30px; background-color:#0074d4; color:#ffffff; border-radius:50%; text-align:center; line-height:30px; font-weight:bold;">3</div>
                  </td>
                  <td style="padding:10px 0; color:#1f2d3d; font-size:15px; line-height:1.5;">
                    <strong>Check the step-by-step solution</strong>, and if you got one wrong, practise that skill again until it sticks.
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- CTA button -->
          <tr>
            <td style="padding:26px 34px 10px 34px; text-align:center;">
              <a href="{{LINK}}" style="display:inline-block; background-color:#ffd23f; color:#12324f; font-size:17px; font-weight:bold; text-decoration:none; padding:15px 40px; border-radius:10px;">Open worksheet →</a>
            </td>
          </tr>

          <!-- Note + sign-off -->
          <tr>
            <td style="padding:16px 34px 10px 34px; color:#1f2d3d; font-size:15px; line-height:1.6;">
              <p style="margin:0 0 18px 0; background-color:#eef3f8; padding:14px 16px; border-radius:10px;">
                This button logs you straight in for the next <strong>{{DAYS}} days</strong>, so please <strong>don't forward this email</strong>.
              </p>
              <p style="margin:0 0 18px 0;">If you get stuck or anything doesn't work, just reply to this email and I'll help you out.</p>
              <p style="margin:0 0 6px 0;">Best of luck with it!</p>
              <p style="margin:0; color:#5b6b7c;">The aiMATHS Team<br><a href="https://aimaths.ie" style="color:#0074d4; text-decoration:none;">aimaths.ie</a></p>
            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td style="padding:24px 34px; text-align:center; color:#9aa7b4; font-size:12px; line-height:1.6; border-top:1px solid #eef3f8;">
              aiMATHS · Unlimited maths practice for Leaving &amp; Junior Cert<br>
              You're getting this because you have an aiMATHS account. To stop these emails, just reply 'unsubscribe'.
            </td>
          </tr>

        </table>

      </td>
    </tr>
  </table>

</body>
</html>
"""


def _send_worksheet_emails(recipients, title, ws_id=None):
    """Email each student individually (nobody sees anyone else's address),
    each with their own one-click login link.
    Uses Resend's batch endpoint: up to 100 emails per request.
    Returns (number sent, list of failed addresses)."""
    safe_title = html.escape(title)

    def body_for(r):
        link = _worksheet_link(ws_id, r) if ws_id else _APP_URL
        return (
            _WORKSHEET_HTML
            .replace("{{TITLE}}", safe_title)
            .replace("{{LINK}}", html.escape(link))
            .replace("{{DAYS}}", str(_LINK_DAYS))
        )

    def text_for(r):
        # Plain-text version sent alongside the HTML (helps inbox placement)
        link = _worksheet_link(ws_id, r) if ws_id else _APP_URL
        return (
            "Hi,\n\n"
            "Your worksheet for this week is ready on aiMATHS. A new one lands every "
            "week between now and the mock exams. Every question comes "
            "with a full step-by-step solution.\n\n"
            f"WORKSHEET: {title}\n\n"
            "How to get the most out of it:\n"
            "1. Open the worksheet with the link below. It logs you straight in, with no code needed.\n"
            "2. Try each question first, on paper, before you tap Show Answer.\n"
            "3. Check the step-by-step solution, and if you got one wrong, practise that skill again until it sticks.\n\n"
            f"Open worksheet: {link}\n\n"
            f"This link logs you straight in for the next {_LINK_DAYS} days, "
            "so please don't forward this email.\n\n"
            "If you get stuck or anything doesn't work, just reply to this email and I'll help you out.\n\n"
            "Best of luck with it!\n\n"
            "The aiMATHS Team\n"
            "https://aimaths.ie\n\n"
            "--\n"
            "aiMATHS · Unlimited maths practice for Leaving & Junior Cert\n"
            "You're getting this because you have an aiMATHS account. "
            "To stop these emails, just reply 'unsubscribe'.\n"
        )

    sent, failed = 0, []
    for i in range(0, len(recipients), 100):
        chunk = recipients[i:i + 100]
        payload = []
        for r in chunk:
            msg = {
                "from": f"aiMATHS <{_WORKSHEET_FROM}>",
                "to": [r],
                "subject": f"aiMATHS Weekly Mock-Prep: {title}",
                "html": body_for(r),
                "text": text_for(r),
            }
            if _ADMIN_NOTIFY_EMAIL:
                msg["reply_to"] = _ADMIN_NOTIFY_EMAIL
            payload.append(msg)
        try:
            resp = requests.post(
                "https://api.resend.com/emails/batch",
                headers={"Authorization": f"Bearer {_RESEND_API_KEY}"},
                json=payload,
                timeout=30,
            )
            if resp.status_code in (200, 201):
                sent += len(chunk)
            else:
                failed += chunk
        except Exception:
            failed += chunk
        time.sleep(0.6)  # stay under Resend's rate limit
    return sent, failed


# ---------------------------------------------------------------------------
# WELCOME EMAIL (sent from the admin panel when you grant someone access)
# ---------------------------------------------------------------------------
_WELCOME_SUBJECT = "Welcome to aiMATHS! \U0001F389"
_WELCOME_HTML = """<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
</head>
<body style="margin:0; padding:0; background-color:#f6f8fb; font-family:Arial, Helvetica, sans-serif;">

  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background-color:#f6f8fb; padding:24px 12px;">
    <tr>
      <td align="center">

        <!-- Card -->
        <table role="presentation" width="600" cellpadding="0" cellspacing="0" style="max-width:600px; width:100%; background-color:#ffffff; border-radius:16px; overflow:hidden; box-shadow:0 4px 18px rgba(18,50,79,0.08);">

          <!-- Header -->
          <tr>
            <td style="background:linear-gradient(135deg,#12324f 0%,#0074d4 100%); background-color:#12324f; padding:36px 30px; text-align:center;">
              <div style="font-size:32px; font-weight:bold; color:#ffffff; letter-spacing:1px;">aiMATHS</div>
              <div style="font-size:16px; color:#ffffff; opacity:0.9; margin-top:6px;">Welcome aboard! 🎉</div>
            </td>
          </tr>

          <!-- Body -->
          <tr>
            <td style="padding:34px 34px 10px 34px; color:#1f2d3d; font-size:16px; line-height:1.6;">
              <p style="margin:0 0 18px 0;">Hi,</p>
              <p style="margin:0 0 18px 0;">Thanks for joining <strong>aiMATHS</strong> — you're all set up and ready to go!</p>
              <p style="margin:0 0 10px 0; font-weight:bold; color:#12324f; font-size:17px;">Here's how to get started:</p>
            </td>
          </tr>

          <!-- Steps -->
          <tr>
            <td style="padding:0 34px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
                <tr>
                  <td style="padding:10px 0; vertical-align:top; width:42px;">
                    <div style="width:30px; height:30px; background-color:#0074d4; color:#ffffff; border-radius:50%; text-align:center; line-height:30px; font-weight:bold;">1</div>
                  </td>
                  <td style="padding:10px 0; color:#1f2d3d; font-size:15px; line-height:1.5;">
                    <strong>Go to aimaths.ie</strong> and choose your level — Leaving Cert or Junior Cert, Higher or Ordinary.
                  </td>
                </tr>
                <tr>
                  <td style="padding:10px 0; vertical-align:top;">
                    <div style="width:30px; height:30px; background-color:#0074d4; color:#ffffff; border-radius:50%; text-align:center; line-height:30px; font-weight:bold;">2</div>
                  </td>
                  <td style="padding:10px 0; color:#1f2d3d; font-size:15px; line-height:1.5;">
                    <strong>Log in with this email address</strong> — just enter it, and we'll send you a 6-digit code to type in. No password to remember.
                  </td>
                </tr>
                <tr>
                  <td style="padding:10px 0; vertical-align:top;">
                    <div style="width:30px; height:30px; background-color:#0074d4; color:#ffffff; border-radius:50%; text-align:center; line-height:30px; font-weight:bold;">3</div>
                  </td>
                  <td style="padding:10px 0; color:#1f2d3d; font-size:15px; line-height:1.5;">
                    <strong>Pick a topic</strong> (or try a lucky dip) and start practising. Every question comes with a full step-by-step solution.
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- CTA button -->
          <tr>
            <td style="padding:26px 34px 10px 34px; text-align:center;">
              <a href="https://aimaths.ie" style="display:inline-block; background-color:#ffd23f; color:#12324f; font-size:17px; font-weight:bold; text-decoration:none; padding:15px 40px; border-radius:10px;">Start practising →</a>
            </td>
          </tr>

          <!-- Access note -->
          <tr>
            <td style="padding:16px 34px 10px 34px; color:#1f2d3d; font-size:15px; line-height:1.6;">
              <p style="margin:0 0 18px 0; background-color:#eef3f8; padding:14px 16px; border-radius:10px;">
                Your access runs until the <strong>end of the current academic year</strong>, so you can practise as much as you like between now and your exams.
              </p>
              <p style="margin:0 0 18px 0;">📥 <strong>Quick tip:</strong> add <strong>{{FROM}}</strong> to your contacts, so your worksheet emails land in your main inbox.</p>
              <p style="margin:0 0 18px 0;">If you have any questions or run into any trouble, just reply to this email and I'll help you out.</p>
              <p style="margin:0 0 6px 0;">Best of luck with the maths!</p>
              <p style="margin:0; color:#5b6b7c;">The aiMATHS Team<br><a href="https://aimaths.ie" style="color:#0074d4; text-decoration:none;">aimaths.ie</a></p>
            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td style="padding:24px 34px; text-align:center; color:#9aa7b4; font-size:12px; border-top:1px solid #eef3f8;">
              aiMATHS · Unlimited maths practice for Leaving &amp; Junior Cert
            </td>
          </tr>

        </table>

      </td>
    </tr>
  </table>

</body>
</html>
"""


_WELCOME_TEXT = """Hi,

Thanks for joining aiMATHS. You're all set up and ready to go!

Here's how to get started:
1. Go to aimaths.ie and choose your level: Leaving Cert or Junior Cert, Higher or Ordinary.
2. Log in with this email address. Just enter it, and we'll send you a 6-digit code to type in. No password to remember.
3. Pick a topic (or try a lucky dip) and start practising. Every question comes with a full step-by-step solution.

Start practising: https://aimaths.ie

Your access runs until the end of the current academic year, so you can practise as much as you like between now and your exams.

Quick tip: add {{FROM}} to your contacts, so your worksheet emails land in your main inbox.

If you have any questions or run into any trouble, just reply to this email and I'll help you out.

Best of luck with the maths!

The aiMATHS Team
https://aimaths.ie

--
aiMATHS · Unlimited maths practice for Leaving & Junior Cert
"""


def _send_welcome_email(to_email):
    """Send the branded welcome email to one person. Returns True on success."""
    msg = {
        "from": f"aiMATHS <{_WORKSHEET_FROM}>",
        "to": [to_email],
        "subject": _WELCOME_SUBJECT,
        "html": _WELCOME_HTML.replace("{{FROM}}", html.escape(_WORKSHEET_FROM or "")),
        "text": _WELCOME_TEXT.replace("{{FROM}}", _WORKSHEET_FROM or ""),
    }
    if _ADMIN_NOTIFY_EMAIL:
        msg["reply_to"] = _ADMIN_NOTIFY_EMAIL
    try:
        r = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {_RESEND_API_KEY}"},
            json=msg,
            timeout=15,
        )
        return r.status_code in (200, 201)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# JANUARY GIVEAWAY BANNER (thin top bar, auto-hides after the deadline)
# Shows "sign up free = entry to win". Set GIVEAWAY_DEADLINE (YYYY-MM-DD) in the
# env to change/extend it; defaults to 31 Jan 2027. After that date it vanishes
# on its own, so there's nothing to remember to take down.
# ---------------------------------------------------------------------------
_GIVEAWAY_DEADLINE = os.getenv("GIVEAWAY_DEADLINE", "2027-01-31")


def _giveaway_active():
    try:
        _end = datetime.strptime(_GIVEAWAY_DEADLINE, "%Y-%m-%d").date()
        return datetime.now(timezone.utc).date() <= _end
    except Exception:
        return False


def _giveaway_banner():
    """Render the thin giveaway bar if the giveaway is still running."""
    if not _giveaway_active():
        return
    st.markdown(
        """
        <div style="background:linear-gradient(90deg,#12324f,#0074d4);
                    color:#fff;text-align:center;padding:10px 14px;border-radius:12px;
                    font-size:15px;font-weight:600;margin:0 0 14px 0;">
          🎁 Sign up free = entry to win 1 of 5 memberships
          <span style="color:#ffd23f;font-weight:800;"> · ends 31 Jan</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


st.session_state.setdefault("email", None)
st.session_state.setdefault("code_sent", False)

# Capture the worksheet id on arrival so it survives the whole login flow
# (both the one-click link and the email-code login).
if st.query_params.get("worksheet") and not st.session_state.get("pending_worksheet"):
    st.session_state["pending_worksheet"] = st.query_params.get("worksheet")

# one-click login from an email link (?t=...)
_link_token = st.query_params.get("t")
if _link_token:
    _link_email = _check_login_token(_link_token)
    # remember which worksheet they were opening, so it survives the rerun
    _ws_param = st.query_params.get("worksheet")
    if _ws_param:
        st.session_state["pending_worksheet"] = _ws_param
    # rebuild the query string: drop t, keep worksheet if present
    st.query_params.clear()
    if _ws_param:
        st.query_params["worksheet"] = _ws_param
    if _link_email and st.session_state.email is None:
        st.session_state.email = _link_email
        st.session_state.code_sent = False
        st.session_state.login_time = datetime.now(timezone.utc)
        _log_login(_link_email)
    st.rerun()

# session expiry
if st.session_state.email is not None:
    _lt = st.session_state.get("login_time")
    if _lt is None or datetime.now(timezone.utc) - _lt > timedelta(hours=_SESSION_HOURS):
        _auth_logout("Your session has expired. Please log in again.")
        st.rerun()

# ---------------------------------------------------------------------------
# LOGIN GATE  (mobile-friendly, larger inputs & buttons)
# Replaces the LOGIN GATE section of your gate block.
# ---------------------------------------------------------------------------
if st.session_state.email is None and not _FREE_MODE:

    # --- branded, mobile-friendly styling for the login screen ---
    st.markdown("""
        <style>
        /* constrain width on desktop, full on mobile */
        .block-container { max-width: 460px; padding-top: 1.2rem; }

        /* branded gradient header card with the logo */
        .login-hero {
            background: linear-gradient(135deg,#12324f 0%,#0074d4 100%);
            border-radius: 20px; padding: 30px 24px 26px 24px; text-align: center;
            box-shadow: 0 12px 30px rgba(18,50,79,.18); margin: 4px 0 22px 0;
        }
        .login-hero .logo { font-size: 34px; font-weight: 800; color:#fff; letter-spacing:1px; }
        .login-hero .tag {
            display:inline-block; margin-top:8px; background:#ffd23f; color:#12324f;
            font-weight:800; font-size:11px; letter-spacing:1px; padding:5px 12px; border-radius:999px;
        }
        .login-title {
            font-size: 1.5rem; font-weight: 800; text-align: center;
            color:#12324f; margin: 0 0 .3rem 0;
        }
        .login-sub {
            font-size: 1.02rem; text-align: center; color: #5b6b7c; margin-bottom: 1.3rem;
        }
        /* enlarge + round text inputs */
        div[data-testid="stTextInput"] input {
            font-size: 1.2rem !important; padding: 0.95rem 1rem !important;
            height: auto !important; border-radius: 12px !important;
            border: 1.5px solid #dbe6f2 !important;
        }
        div[data-testid="stTextInput"] input:focus {
            border-color:#0074d4 !important; box-shadow:0 0 0 3px rgba(0,116,212,.15) !important;
        }
        div[data-testid="stTextInput"] label p { font-size: 1.02rem !important; color:#12324f !important; }

        /* primary button = brand yellow; secondary = soft grey */
        div[data-testid="stButton"] button {
            font-size: 1.12rem !important; font-weight: 800 !important;
            padding: 0.9rem 1rem !important; width: 100% !important;
            border-radius: 12px !important; border: none !important;
        }
        div[data-testid="stButton"] button[kind="primary"] {
            background:#ffd23f !important; color:#12324f !important;
        }
        div[data-testid="stButton"] button[kind="secondary"] {
            background:#eef3f8 !important; color:#12324f !important;
        }
        </style>
    """, unsafe_allow_html=True)

    st.markdown(
        """
        <div class="login-hero">
          <div class="logo">aiMATHS</div>
          <div class="tag">LEAVING &amp; JUNIOR CERT MATHS</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    _giveaway_banner()

    if not st.session_state.code_sent:
        st.markdown('<div class="login-title">Log in</div>', unsafe_allow_html=True)
        st.markdown('<div class="login-sub">Enter your email and we\'ll send you a login code</div>', unsafe_allow_html=True)
        _email_input = st.text_input("Email address")
        if st.button("Send me a login code", type="primary"):
            if _email_input:
                _clean = _email_input.strip().lower()
                # Always advance to the code-entry screen. The code often sends
                # even when the client reports a transient error, so we move on
                # regardless and let the user type whatever code they receive.
                st.session_state.pending_email = _clean
                st.session_state.code_sent = True
                try:
                    _auth_supabase.auth.sign_in_with_otp({"email": _clean})
                except Exception as e:
                    msg = str(e).lower()
                    if "429" in msg or "rate" in msg or "too many" in msg:
                        st.session_state.login_notice = "Note: if you've requested several codes, use the most recent one, or wait a minute before requesting another."
                    else:
                        st.session_state.login_notice = ""
                st.rerun()
            else:
                st.error("Please enter your email.")
    else:
        st.markdown('<div class="login-title">Check your email</div>', unsafe_allow_html=True)
        st.markdown(
            f'<div class="login-sub">We emailed a 6-digit code to<br><b>{html.escape(st.session_state.pending_email or "")}</b></div>',
            unsafe_allow_html=True,
        )
        if st.session_state.get("login_notice"):
            st.info(st.session_state.login_notice)
        _code = st.text_input("Enter the 6-digit code")
        if st.button("Verify", type="primary"):
            try:
                _auth_supabase.auth.verify_otp({
                    "email": st.session_state.pending_email,
                    "token": _code.strip(),
                    "type": "email",
                })
                st.session_state.email = st.session_state.pending_email
                st.session_state.code_sent = False
                st.session_state.login_time = datetime.now(timezone.utc)
                _log_login(st.session_state.email)
                st.rerun()
            except Exception:
                st.error("Invalid or expired code. Try again.")
        if st.button("Use a different email", type="secondary"):
            st.session_state.code_sent = False
            st.rerun()
    st.stop()

# PAYWALL GATE  (the free taster page skips it)
if not _FREE_MODE and not _has_paid(st.session_state.email):
    st.title("One-time access - EUR 49")
    st.write("Get lifetime access to all of aimaths.ie (all four levels).")
    _pay_url = f"{_STRIPE_PAYMENT_LINK}?prefilled_email={st.session_state.email}"
    st.link_button("Pay EUR 49 to unlock", _pay_url)
    st.caption("After paying, come back here and click refresh.")
    if st.button("I've paid - refresh"):
        st.rerun()
    st.stop()

# small logged-in bar
if not _FREE_MODE:
    _c1, _c2 = st.columns([4, 1])
    with _c2:
        if st.button("Log out"):
            _auth_logout()
            st.rerun()

# ===========================================================================
# END GATE — your normal app runs below, only for logged-in + paid STUDENTS
# ===========================================================================









#st.write("API Key exists:", "ANTHROPIC_API_KEY" in os.environ)
#st.write("API Key value:", os.environ.get("ANTHROPIC_API_KEY", "NOT FOUND")[:20] + "...")
client = Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))


# -----------------------------
# LOAD EXAM INDEX
# -----------------------------
# Load the exam index from file
#def load_exam_index():
#    """Load the exam index JSON file"""
#    try:
#        with open('exam-index.json', 'r') as f:
#            return json.load(f)
#    except FileNotFoundError:
#        st.warning("⚠️ exam-index.json not found. Upload it to your Railway deployment.")
#        return None


def load_all_exam_indexes():
    files = [
        'JSON Files/exam-index1.json',
        'JSON Files/exam-index2.json',
        'JSON Files/exam-index3.json',
        'JSON Files/exam-index4.json',
        'JSON Files/exam-index5.json',
        'JSON Files/exam-index6.json',
    ]
    all_questions = []
    all_topics = set()

    for filename in files:
        try:
            with open(filename, 'r') as f:
                data = json.load(f)
                all_questions.extend(data['questions'])
                all_topics.update(data['topics'])
        except FileNotFoundError:
            st.warning(f"⚠️ {filename} not found.")

    return {
        "total_questions": len(all_questions),
        "topics": sorted(list(all_topics)),
        "questions": all_questions
    }


EXAM_INDEX = load_all_exam_indexes()

# -----------------------------
# TOPICS + SUBTOPICS
# -----------------------------
TOPICS = ["Probability", "Trigonometry", "Algebra", "Geometry of the Circle", "Geometry of the Line", "Statistics", "Enlargements", "Integration", "Differentation", "Complex Numbers"]

# Symbol shown on each topic tile in the picker (plain text / unicode)
TOPIC_SYMBOLS = {
    "Probability": "P",
    "Trigonometry": "△",
    "Algebra": "x²",
    "Geometry of the Circle": "◯",
    "Geometry of the Line": "╱",
    "Statistics": "σ",
    "Enlargements": "⤢",
    "Integration": "∫",
    "Differentation": "dy",
    "Complex Numbers": "𝑖",
}

SUBTOPICS = {
    "Probability": [
        "Combined events",
        "Conditional probability",
        "Expected value",
        "Venn Diagrams",
        "Permutations and combinations",
        "Binomial distribution",
        "Bernoulli Trials",
        "Normal Distribution"
    ],
    "Trigonometry": [
        "Trigonometric identities",
        "Graphs",
        "Radians",
        "Sine rule / Cosine rule",
        "Unit Circle",
        "Pytharagos Theorem",
        "Angles of Elevation and Depression",
        "Reference Angles",
        "Trigonometric Equations",
        "Trigonometric Functions"
    ],
    "Algebra": [
        "Quadratics",
        "Functions",
        "Logs",
        "Sequences & series",
        "Inequalities",
        "Sum and Difference of 2 Cubes",
        "Algebraic Fractions",
        "Simultaneous Equations in 2 Variables",
        "Simultaneous Equations in 3 Variables",
        "Simultaneous Equations with linear and non-linear Equations",
        "Manipulation of Formulae",
        "Surds"
    ],
    "Geometry of the Circle": [
        "Center (0,0) and radius r",
        "Center (h,k) and radius r",
        "Equations of the form x^2 +y^2 + 2gx + 2gy + c = 0",
        "Points outside, inside or on the Circle",
        "Intersection of a Line and Circle",
        "Equation of Tangent to a point on the Circle",
        "Equtaion of Tangents from point outside the Circle",
        "Touching Circles",
        "Problems in g,f and c"
    ],    
    "Geometry of the Line": [
        "Area of a Triangle",
        "Perpendicular Distance from a point to a Line",
        "Angle between 2 Lines"
    ],    
    "Integration": [
        "Trigonometric Integrals",
        "Algrabric Integrals",
        "Distance, Velocity, Acceleration",
        "Area under curves"
        
    ],
    "Statistics": [
        "Scatter Graphs",
        "Correlation Coefficient",
        "Mean, Mode, Median",
        "Range , Quartiles and Interquatile Range",
        "Standard Deviation",
        "z-scores",
        "Emperical Rule",
        "Central Limit Theroem",
        "Confidence Interval",
        "Hypothesis Testing"
    ],
    "Enlargements": [
        "Translation",
        "Central Symmetry",
        "Rotations",
        "Enlargement"
    ],
    "Complex Numbers": [
        "Addition and Subtraction of Complex Numbers",
        "Multiplication of Complex Numbers",
        "Division of Complex Numbers",
        "Roots of complex equations",
        "Polar Form of Complex Numbers",
        "De Moivres Theorem"
    ],
    "Differentation": [
        "Differentation From first Principles",
        "Chain Rule",
        "Product Rule",
        "Quotient Rule",
        "Natural Log Functions",
        "Trigonometric Functions",
        "Inverse Trigonometric Functions",
        "Second Derivative",
        "Local Maximum and Minimum",
        "Rates Of Change",
        "First and Second Order Differential Equations"
    ],
    
}

# -----------------------------
# SUBTOPIC SCOPE RULES
# Keeps a subtopic from drifting into a neighbouring one the student
# hasn't selected. If the student DOES select the avoided subtopic too
# (or uses Lucky Dip), the restriction is lifted automatically.
# To add more: add an entry to SUBTOPIC_RULES, describe the avoided
# subtopic in AVOID_DESCRIPTIONS, and list template keywords in
# TEMPLATE_BLOCKLIST.
# -----------------------------
SUBTOPIC_RULES = {
    "Polar Form of Complex Numbers": {
        "scope": ("converting between $a+bi$ and $r(\\cos\\theta + i\\sin\\theta)$, "
                  "finding modulus and argument (correct quadrant), "
                  "multiplying and dividing numbers already in polar form, "
                  "and representing them on an Argand diagram"),
        "avoid": ["De Moivres Theorem"],
    },
}

# What each "avoided" subtopic means, for the prompt
AVOID_DESCRIPTIONS = {
    "De Moivres Theorem": ("De Moivre's theorem, raising a complex number to a power "
                           "$n \\geq 3$, finding nth roots of a complex number, "
                           "or proof by induction"),
}

# Words that mark a past-paper template as belonging to that subtopic
TEMPLATE_BLOCKLIST = {
    "De Moivres Theorem": ["moivre", "nth root", "cube root", "induction"],
}


# -----------------------------
# SUBTOPIC EXAMPLES / STYLE STEERING
# For subtopics where the generic prompt drifts off the LC style, give the
# AI an explicit instruction plus worked example questions to copy the STYLE of.
# When such a subtopic is selected, this text is injected into the prompt.
# To steer another subtopic: add an entry {subtopic name: guidance string}.
# -----------------------------
SUBTOPIC_EXAMPLES = {
    "First and Second Order Differential Equations": (
        "For 'First and Second Order Differential Equations', generate ONLY "
        "Leaving Cert 'show that' verification questions of this exact type: the student is "
        "GIVEN a function $y = f(x)$, and must differentiate it (first and, where needed, "
        "second derivative), substitute into a GIVEN differential equation, and show it "
        "equals zero. Do NOT ask students to solve differential equations, and do NOT ask "
        "them to merely 'differentiate' a function. Every question MUST follow the form: "
        "'Given $y = f(x)$, show that [differential equation] $= 0$.' "
        "Choose $f(x)$ so the differential equation genuinely holds (verify it yourself "
        "before writing the question). Use realistic LC-style functions such as $e^{kx}$, "
        "$x e^{kx}$, $\\sin kx$, $\\cos kx$, $e^{kx}\\sin kx$, or combinations. "
        "Follow the STYLE of these real examples exactly, but create NEW ones (do not copy): "
        "(1) Given $y = x e^{-2x}$, show that $\\frac{d^2y}{dx^2} + 4\\frac{dy}{dx} + 4y = 0$. "
        "(2) Given $y = \\sin 2x$, show that $\\frac{d^2y}{dx^2} + 4y = 0$. "
        "(3) Given $y = e^{3x}$, show that $\\frac{d^2y}{dx^2} - 9y = 0$."
    ),
}


def subtopic_examples(subtopics):
    """Return any style-steering guidance for the selected subtopics."""
    parts = [SUBTOPIC_EXAMPLES[s] for s in (subtopics or []) if s in SUBTOPIC_EXAMPLES]
    return "\n\n".join(parts)


def add_subtopic_examples(system_prompt, guidance):
    """Append subtopic style guidance AFTER everything else so it takes priority."""
    if guidance:
        system_prompt += (
            "\n\nSUBTOPIC STYLE REQUIREMENTS (these take priority over the "
            "general instructions and examples above):\n" + guidance
        )
    return system_prompt


def scope_rules(subtopics):
    """Returns (prompt text, list of blocked template keywords)."""
    lines, blocked = [], []
    for s in subtopics:
        rule = SUBTOPIC_RULES.get(s)
        if not rule:
            continue
        lines.append(f"- For '{s}': only test {rule['scope']}.")
        for a in rule["avoid"]:
            if a in subtopics:  # student selected it too, so allow it
                continue
            lines.append(
                f"- Do NOT write any question, or any part of a question, involving "
                f"{AVOID_DESCRIPTIONS[a]}. That is a separate subsection the student has "
                f"not selected. If a question would naturally lead there, stop before that step."
            )
            blocked += TEMPLATE_BLOCKLIST.get(a, [])
    return "\n".join(lines), blocked


def add_scope_rules(system_prompt, rules):
    """Append scope rules AFTER the examples so they take priority."""
    if rules:
        system_prompt += f"\n\nSCOPE RULES (these override the examples above):\n{rules}"
    return system_prompt

# -----------------------------
# EXAM INDEX HELPERS
# -----------------------------
def find_template_questions(topic, difficulty=None, blocked=()):
    """Find relevant template questions from the exam index"""
    if not EXAM_INDEX:
        return []

    matching = []
    for q in EXAM_INDEX.get('questions', []):
        # Check if any topic matches
        if not any(topic.lower() in t.lower() for t in q.get('topics', [])):
            continue

        # Skip templates that belong to a subtopic the student hasn't selected
        if blocked:
            text = " ".join([q.get('description', ''),
                             *q.get('topics', []),
                             *q.get('concepts', [])]).lower()
            if any(b in text for b in blocked):
                continue

        if difficulty and q.get('difficulty', '').lower() != difficulty.lower():
            continue

        matching.append(q)

    return matching[:5]  # Return up to 5 templates


@st.cache_data(ttl=300)
def load_shared_worksheets(n=20):
    """Latest worksheets the admin has sent to all students.
    Errors are raised (not cached) so the tab can show what went wrong."""
    return _auth_supabase.rpc("get_shared_worksheets", {"n": n}).execute().data or []


@st.cache_data(ttl=300)
def load_shared_worksheet(ws_id):
    """One worksheet by id (used by the direct link in the email).
    Returns None if it doesn't exist; raises on a database error (not cached)."""
    rows = _auth_supabase.rpc("get_shared_worksheet", {"ws_id": int(ws_id)}).execute().data or []
    return rows[0] if rows else None


def show_shared_worksheet(ws, key_prefix):
    """Render a shared worksheet with Show Answer buttons."""
    st.caption(f"{ws['topic']} · {ws['difficulty']}")
    _tag = html.escape(str(ws.get("difficulty") or "").upper())
    for i, q in enumerate(ws.get("questions") or []):
        k = f"{key_prefix}_{ws['id']}_{i}"
        st.markdown(
            f"""
            <div class="aim-qhead">
              <div class="num">
                <div class="badge">{i+1}</div>
                <div class="label">Question</div>
              </div>
              <span class="tag">{_tag}</span>
            </div>
            <div class="aim-qbody">
            """,
            unsafe_allow_html=True,
        )
        st.markdown(q)   # separate call so LaTeX ($...$) renders
        st.markdown('</div>', unsafe_allow_html=True)

        st.markdown('<div class="aim-actions">', unsafe_allow_html=True)
        b1, b2 = st.columns(2)
        with b1:
            show_ans = st.button("Show Answer", key=f"{k}_ans", use_container_width=True, type="primary")
        with b2:
            more = st.button("More Like This", key=f"{k}_more", use_container_width=True)
        st.markdown('</div>', unsafe_allow_html=True)

        if show_ans:
            with st.spinner("Working it out..."):
                render_answer(generate_answer(q, ws["topic"], ws["difficulty"]))

        # keep the extra question on screen so its answer can be shown too
        if more:
            hist = similar_history(k)
            with st.spinner("Writing another question..."):
                new_q = generate_similar_question(
                    q, ws["topic"], ws["difficulty"], ws.get("subtopics") or [], avoid=hist
                )
            hist.append(new_q)
            st.session_state[f"{k}_sim"] = new_q
        sim = st.session_state.get(f"{k}_sim")
        if sim:
            st.markdown(
                "<div style='background:#f7f9fc;padding:10px 14px;border-radius:8px;"
                "border:1px solid #e3e6eb;margin-top:6px;'><b>Another question like this:</b></div>",
                unsafe_allow_html=True,
            )
            st.markdown(sim)
            if st.button("Show Answer to this one", key=f"{k}_sim_ans"):
                with st.spinner("Working it out..."):
                    render_answer(generate_answer(sim, ws["topic"], ws["difficulty"]))

def format_template_for_prompt(templates):
    """Format template questions for inclusion in AI prompt"""
    if not templates:
        return ""
    
    formatted = "\n\nREAL LEAVING CERT EXAM EXAMPLES (for style reference only):\n"
    for i, t in enumerate(templates, 1):
        formatted += f"\nExample {i}:\n"
        formatted += f"Question: {t.get('questionNumber', 'N/A')}\n"
        formatted += f"Topics: {', '.join(t.get('topics', []))}\n"
        formatted += f"Difficulty: {t.get('difficulty', 'N/A')}\n"
        formatted += f"Description: {t.get('description', 'N/A')}\n"
        formatted += f"Year/Paper: {t.get('paper', {}).get('year', 'N/A')} {t.get('paper', {}).get('paper', '')}\n"
    
    formatted += "\n⚠️ DO NOT copy these questions. Use them ONLY as style references to create NEW, ORIGINAL questions.\n"
    return formatted

# -----------------------------
# Claude CALL
# -----------------------------
class BusyError(Exception):
    """Raised when the AI service is rate-limited/overloaded after retries."""
    pass


def call_claude(system_prompt, user_prompt, _max_retries=4):
    """Call the model with retry + exponential backoff for transient errors
    (rate limits, overloaded, timeouts). Raises BusyError if it keeps failing,
    so the UI can show a friendly 'try again' message instead of crashing."""
    delay = 1.5
    last_err = None
    for _attempt in range(_max_retries):
        try:
            response = client.messages.create(
                model="claude-sonnet-5",
                max_tokens=8192,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}],
            )
            return "".join(
                block.text for block in response.content
                if block.type == "text"
            )
        except Exception as e:
            last_err = e
            msg = str(e).lower()
            transient = any(s in msg for s in (
                "429", "rate", "overloaded", "529", "timeout", "timed out",
                "connection", "temporarily", "503", "502"
            ))
            if transient and _attempt < _max_retries - 1:
                time.sleep(delay)
                delay *= 2  # exponential backoff: 1.5s, 3s, 6s...
                continue
            # not transient, or out of retries
            if transient:
                raise BusyError(
                    "The question generator is very busy right now. "
                    "Please wait a few seconds and try again."
                ) from e
            raise
    raise BusyError("The question generator is very busy right now. Please try again.") from last_err


# -----------------------------
# LUCKY DIP HELPERS
# -----------------------------
def get_subtopics(topic):
    """Return subtopics with Lucky Dip always at the top."""
    return ["🎲 Lucky Dip"] + SUBTOPICS.get(topic, [])

def resolve_subtopics(topic, subtopics):
    """If Lucky Dip selected, return all real subtopics for this topic only."""
    if "🎲 Lucky Dip" in subtopics:
        return SUBTOPICS.get(topic, [])
    return subtopics

# -----------------------------
# SHARED FORMATTING RULE
# Put every sub-question on its own line so i), ii), iii) and (a), (b), (c)
# don't run together. The double-backslash-n is a literal \n in the output,
# plus two trailing spaces, which Streamlit markdown renders as a hard break.
# -----------------------------
_SUBPART_FORMAT = (
    "FORMATTING: If a question has sub-parts, put EACH sub-part on its OWN separate line. "
    "Start each sub-part line with its label — (i), (ii), (iii), (iv) or (a), (b), (c), (d) — "
    "then the text of that part. Put a line break before every sub-part so none of them run "
    "together on the same line. Any introductory stem or context sentence goes on its own line "
    "ABOVE the sub-parts. Do not number the sub-parts as separate whole questions."
)


# -----------------------------
# ENHANCED WORKSHEET GENERATORS
# -----------------------------
def parse_numbered_questions(text):
    """
    Turn Claude's raw output into a clean list of questions.
    Skips a title/header line, keeps numbered questions, joins multi-line ones.
    """
    if not text:
        return []
    lines = text.split("\n")
    questions = []
    current = None
    start_re = re.compile(r'^\s*(?:question\s*)?(\d+)\s*[\.\):-]\s*(.*)', re.IGNORECASE)
    # a sub-part label like (i), ii), (a), b. — keep these on their own line
    subpart_re = re.compile(r'^\(?\s*(?:[ivx]+|[a-d])\s*[\.\)]', re.IGNORECASE)
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        m = start_re.match(stripped)
        if m:
            if current is not None:
                questions.append(current.strip())
            current = m.group(2).strip()
        else:
            if current is not None:
                if subpart_re.match(stripped):
                    # start this sub-part on a new line (two trailing spaces =
                    # a hard line break in Streamlit markdown)
                    current += "  \n" + stripped
                else:
                    current += " " + stripped
    if current is not None:
        questions.append(current.strip())
    if not questions:
        cleaned = [l.strip() for l in lines if l.strip()]
        cleaned = [l for l in cleaned
                   if "worksheet" not in l.lower() and "difficulty" not in l.lower()]
        questions = cleaned
    return questions


def generate_worksheet(topic, subtopics, difficulty):
    subtopics = resolve_subtopics(topic, subtopics)
    chosen = ", ".join(subtopics)
    rules, blocked = scope_rules(subtopics)
    
    # Get template questions from exam index
    templates = find_template_questions(topic, difficulty, blocked)
    template_context = format_template_for_prompt(templates)

    system_prompt = (
        "You are a Leaving Cert Higher Level Maths tutor. "
        "Generate exactly 10 unique exam‑style questions that match REAL Leaving Cert exam style. "
        f"Difficulty level: {difficulty}. "
        f"Focus ONLY on these subtopics: {chosen}. "
        "Use LaTeX formatting for ALL mathematical expressions. "
        "Use ONLY inline LaTeX with single dollar signs: $ ... $. "
        "Never use $$ ... $$ under any circumstances. "
        "Never output plain text maths such as x^2, 1/6, sqrt(x), etc. "
        "Every mathematical expression must be inside $ ... $. "
        "Return the questions as a numbered list, one per line, no solutions. "
        f"{_SUBPART_FORMAT} "
        "\n"
        "IMPORTANT: The examples below are from REAL LC papers. "
        "Study their style, structure, and difficulty level, then create NEW questions inspired by this format."
        f"{template_context}"
    )
    system_prompt = add_scope_rules(system_prompt, rules)
    system_prompt = add_subtopic_examples(system_prompt, subtopic_examples(subtopics))

    user_prompt = (
        f"Create a {difficulty} worksheet on {topic}. "
        f"Subtopics: {chosen}. "
        "Generate 10 NEW questions that match the LC exam style shown in the examples. "
        "Ensure ALL maths is in LaTeX wrapped in $ ... $."
    )

    text = call_claude(system_prompt, user_prompt)
    return parse_numbered_questions(text)


def generate_balanced_worksheet(topic, subtopics):
    subtopics = resolve_subtopics(topic, subtopics)
    chosen = ", ".join(subtopics)
    rules, blocked = scope_rules(subtopics)
    
    # Get mixed difficulty templates
    templates = find_template_questions(topic, blocked=blocked)
    template_context = format_template_for_prompt(templates)

    system_prompt = (
        "You are a Leaving Cert Higher Level Maths tutor. "
        "Generate ONE exam‑style question for EACH selected subtopic. "
        "Match the authentic LC exam style shown in the reference examples. "
        "Use LaTeX formatting wrapped in $ ... $. "
        "Use ONLY inline LaTeX with single dollar signs: $ ... $. "
        "Never use $$ ... $$ under any circumstances. "
        "Never output plain text maths such as x^2, 1/6, sqrt(x), etc. "
        "Every mathematical expression must be inside $ ... $. "
        "Return a numbered list, no solutions. "
        f"{_SUBPART_FORMAT}"
        f"{template_context}"
    )
    system_prompt = add_scope_rules(system_prompt, rules)
    system_prompt = add_subtopic_examples(system_prompt, subtopic_examples(subtopics))

    user_prompt = f"Topic: {topic}\nSubtopics: {chosen}\n\nCreate NEW questions matching LC exam style."

    text = call_claude(system_prompt, user_prompt)
    return parse_numbered_questions(text)


def generate_answer(question, topic, difficulty):
    system_prompt = (
        "You are a patient Leaving Cert Higher Level Maths tutor explaining to a student "
        "who is STUCK and does not yet know how to do this question. Your job is to TEACH, "
        "not just to show the working. Assume the student does not know which method to use "
        "or why.\n"
        "Write a clear, step-by-step explanation that a confused student could follow on their "
        "own. For EVERY step:\n"
        "1. Say WHAT you are doing.\n"
        "2. Explain WHY you are doing it — the reason this step is the right move, in plain "
        "English a struggling student understands.\n"
        "3. Name the rule, formula or method being used (e.g. 'using the product rule', "
        "'because the derivative of sin is cos', 'to clear the fraction we multiply across').\n"
        "Start by briefly stating HOW to recognise this type of question and WHICH method it "
        "needs, so the student learns what to look for next time. Do not skip algebra steps — "
        "show the in-between working a stuck student would otherwise get lost on. Where a step "
        "is commonly gotten wrong, add a short note pointing out the mistake to avoid. "
        "Keep the tone encouraging and clear, not terse.\n"
        "METHOD NOTE for circle questions: when a circle is given in the general form "
        "$x^2 + y^2 + 2gx + 2fy + c = 0$, do NOT complete the square to find the centre "
        "and radius. Instead read them directly from the standard Leaving Cert formulae: "
        "the centre is $(-g, -f)$ and the radius is $\\sqrt{g^2 + f^2 - c}$. Identify $g$, "
        "$f$ and $c$ by comparing with $x^2 + y^2 + 2gx + 2fy + c = 0$ (so $2g$ is the "
        "coefficient of $x$, giving $g$ as half of it, and likewise for $f$), then apply "
        "the formulae. This is the expected LC method.\n"
        "Use LaTeX formatting wrapped in $ ... $. "
        "Use ONLY inline LaTeX with single dollar signs: $ ... $. "
        "Never use $$ ... $$ under any circumstances. "
        "Never output plain text maths such as x^2, 1/6, sqrt(x), etc. "
        "Every mathematical expression must be inside $ ... $. "
        f"Match the difficulty level of the question: {difficulty}."
    )

    user_prompt = f"Topic: {topic}\nQuestion: {question}"

    return call_claude(system_prompt, user_prompt)


def similar_history(key):
    """Questions already given for one 'More Like This' button (per student session)."""
    return st.session_state.setdefault(f"{key}_hist", [])


def generate_similar_question(question, topic, difficulty, subtopics=None, avoid=None):
    """Same question, same wording and parts: only the numbers change."""
    # Scope rules only apply when we know which subtopics were selected
    rules, _ = scope_rules(resolve_subtopics(topic, subtopics or []))

    system_prompt = (
        "You are a Leaving Cert Higher Level Maths tutor. "
        "Rewrite the student's question with NEW NUMERICAL VALUES ONLY. "
        "Keep everything else the same: the same wording, the same parts (a), (b), (c) "
        "in the same order, the same structure and the same instructions. "
        "Change only the numbers (coefficients, constants, lengths, angles, data values), "
        "but change them SUBSTANTIALLY so the new question is clearly different from the "
        "original — do not reuse the same numbers and do not make only a tiny change. "
        "Choose values that keep the question working the same way: the same type of "
        "answer and the same case (for example the same quadrant, the same type of roots, "
        "the same sign of the result), with answers that come out cleanly at the same "
        "difficulty. Check that every part can still be answered with the new values. "
        "Use LaTeX for ALL maths, inline with single dollar signs: $ ... $. "
        "Never use $$ ... $$ or plain text maths such as x^2, 1/6, sqrt(x). "
        "Output ONLY the rewritten question: no solution, no heading, no commentary."
    )
    system_prompt = add_scope_rules(system_prompt, rules)
    system_prompt = add_subtopic_examples(system_prompt, subtopic_examples(subtopics))

    user_prompt = f"Topic: {topic}\nDifficulty: {difficulty}\n\nOriginal question:\n{question}"
    if avoid:
        previous = "\n".join(f"- {a}" for a in avoid[-5:])
        user_prompt += (
            "\n\nThe student has ALREADY been given these versions, so use a different "
            f"set of numbers from all of them:\n{previous}"
        )

    return call_claude(system_prompt, user_prompt)


def generate_exam_style_worksheet(topic, subtopics):
    subtopics = resolve_subtopics(topic, subtopics)
    chosen = ", ".join(subtopics)
    rules, blocked = scope_rules(subtopics)
    
    # Get exam templates
    templates = find_template_questions(topic, blocked=blocked)
    template_context = format_template_for_prompt(templates)

    system_prompt = (
        "You are a Leaving Cert Higher Level Maths examiner. "
        "Generate questions that EXACTLY match the style, structure, tone, and difficulty "
        "of REAL LC Higher Level exam papers (see examples below). "
        "Base your style on typical LC question formats, multi‑part structure, "
        "the level of mathematical rigor expected. "
        "You may include multi‑part questions (a), (b), (c). "
        f"{_SUBPART_FORMAT} "
        "You may include diagrams described in words. "
        "Do NOT quote or reproduce any past exam paper. "
        "Only create new, original questions inspired by the LC style shown in examples. "
        "Use LaTeX formatting for ALL mathematical expressions, wrapped in $ ... $. "
        "Use ONLY inline LaTeX with single dollar signs: $ ... $. "
        "Never use $$ ... $$ under any circumstances. "
        "Never output plain text maths such as x^2, 1/6, sqrt(x), etc. "
        "Every mathematical expression must be inside $ ... $. "
        "Return exactly 3 exam‑style questions, each possibly multi‑part, no solutions."
        f"{template_context}"
    )
    system_prompt = add_scope_rules(system_prompt, rules)
    system_prompt = add_subtopic_examples(system_prompt, subtopic_examples(subtopics))

    user_prompt = (
        f"Topic: {topic}\n"
        f"Subtopics: {chosen}\n"
        "Generate 3 NEW exam‑style questions matching the LC format shown in examples."
    )

    text = call_claude(system_prompt, user_prompt)
    return parse_numbered_questions(text)


def generate_examPaper(topic, subtopics):
    subtopics = resolve_subtopics(topic, subtopics)
    chosen = ", ".join(subtopics)
    rules, blocked = scope_rules(subtopics)
    
    # Get exam templates for authentic style
    templates = find_template_questions(topic, blocked=blocked)
    template_context = format_template_for_prompt(templates)

    system_prompt = (
        "You are a Leaving Certificate Higher Level Maths examiner. "
        "Generate NEW, original exam‑style questions that EXACTLY match the tone, structure, "
        "difficulty and progression of REAL LC Higher Level Maths papers (see examples below). "
        "Follow these rules strictly: "
        "- Match the authentic LC exam style shown in the reference examples "
        "- Use multi‑part structure (a), (b), (c) where appropriate "
        f"- {_SUBPART_FORMAT} "
        "- Include realistic LC‑style contexts and mathematical reasoning "
        "- Do NOT include marks for any part "
        "- ALL mathematical expressions must use LaTeX with $ ... $ delimiters "
        "- Never output plain‑text maths such as x^2, 1/6, sqrt(x) "
        "- Always use LaTeX forms such as $x^2$, $\\frac{1}{6}$, $\\sqrt{x}$ "
        "- Never copy, quote, or paraphrase any past exam paper "
        "- Create only NEW, original questions inspired by LC exam format "
        "- Return EXACTLY 3 exam‑style questions "
        "- Do NOT include solutions "
        f"{template_context}"
    )
    system_prompt = add_scope_rules(system_prompt, rules)
    system_prompt = add_subtopic_examples(system_prompt, subtopic_examples(subtopics))

    user_prompt = (
        f"Topic: {topic}\n"
        f"Subtopics: {chosen}\n"
        "Generate exactly 3 Higher Level exam‑style questions matching REAL LC exam format. "
        "Each question may contain multiple parts. "
        "Use LaTeX with $ ... $ for all maths. "
        "Return the questions separated by blank lines."
    )

    text = call_claude(system_prompt, user_prompt)

    questions = [q.strip() for q in text.split("\n\n") if q.strip()]
    # turn each single newline into a hard break so sub-parts stay on their own lines
    questions = [re.sub(r"(?<! )\n", "  \n", q) for q in questions]
    return questions[:3]


def generate_from_descriptions(topic, descriptions, difficulty):
    """Write exactly one exam-style question for each description the admin typed."""
    numbered = "\n".join(f"{i}. {d}" for i, d in enumerate(descriptions, 1))
    system_prompt = (
        "You are a Leaving Certificate Higher Level Maths examiner. "
        "You will be given a numbered list of descriptions. For EACH description, write "
        "exactly ONE new, original exam-style question that tests exactly what it describes, "
        "in the same order. "
        f"Difficulty: {difficulty}. "
        f"{_SUBPART_FORMAT} "
        "Use LaTeX for ALL maths, inline with single dollar signs: $ ... $. "
        "Never use $$ ... $$ or plain-text maths such as x^2 or sqrt(x). "
        "Do NOT include solutions, marks, titles or the description itself. "
        "Separate the questions ONLY with the exact text: ---QUESTION BREAK---"
    )
    user_prompt = f"Topic: {topic}\n\nDescriptions:\n{numbered}"
    text = call_claude(system_prompt, user_prompt)
    qs = [q.strip() for q in text.split("---QUESTION BREAK---") if q.strip()]
    # collapse blank lines WITHIN a question to single lines, but turn each
    # single newline into a hard break so sub-parts stay on their own lines
    out = []
    for q in qs:
        q = re.sub(r"\n\s*\n", "\n", q)          # drop blank lines inside the block
        q = re.sub(r"(?<! )\n", "  \n", q)        # hard line break for every newline
        out.append(q)
    return out


# -----------------------------
# MULTI-PART QUESTION GENERATOR
# -----------------------------
def generate_multipart_questions(topic, subtopics):
    subtopics = resolve_subtopics(topic, subtopics)
    chosen = ", ".join(subtopics)
    rules, blocked = scope_rules(subtopics)

    templates = find_template_questions(topic, blocked=blocked)
    template_context = format_template_for_prompt(templates)

    system_prompt = (
        "You are a Leaving Certificate Higher Level Maths examiner. "
        "Generate exactly 2 multi-part exam questions in the style of REAL LC Higher Level papers. "
        "Each question MUST follow this structure: "
        "- A real-world or mathematical context introduced at the start "
        "- Parts (a), (b), (c), (d) that build progressively in difficulty "
        "- Do NOT include marks for any part "
        "- Part (a) should be straightforward, parts (c) and (d) should be challenging "
        "- Parts should be connected — later parts may use results from earlier parts "
        f"- {_SUBPART_FORMAT} "
        "- ALL mathematical expressions must use LaTeX with $ ... $ delimiters "
        "- Never use $$ ... $$ or plain text maths like x^2, sqrt(x) "
        "- Do NOT include solutions "
        "CRITICAL: Separate the two questions ONLY with the exact text: ---QUESTION BREAK--- "
        "Do not use any other separator. Each question must be complete with all its parts intact."
        f"{template_context}"
    )
    system_prompt = add_scope_rules(system_prompt, rules)
    system_prompt = add_subtopic_examples(system_prompt, subtopic_examples(subtopics))

    user_prompt = (
        f"Topic: {topic}\n"
        f"Subtopics: {chosen}\n"
        "Generate 2 multi-part LC Higher Level exam questions. "
        "Each must have parts (a) through (c) or (d), building in difficulty. "
        "Use LaTeX with $ ... $ for all maths. "
        "Separate the two questions with exactly: ---QUESTION BREAK---"
    )

    text = call_claude(system_prompt, user_prompt)
    questions = [q.strip() for q in text.split("---QUESTION BREAK---") if q.strip()]
    # turn each single newline into a hard break so sub-parts stay on their own lines
    questions = [re.sub(r"(?<! )\n", "  \n", q) for q in questions]
    return questions[:2]


# -----------------------------
# PAST PAPER BROWSER
# -----------------------------
def show_past_paper_questions(topic):
    """Display real past paper questions from the exam index"""
    if not EXAM_INDEX:
        st.warning("📚 Exam index not loaded. Upload exam-index.json to see past paper questions.")
        return
    
    # Get all questions for this topic
    matching = []
    for q in EXAM_INDEX.get('questions', []):
        if any(topic.lower() in t.lower() for t in q.get('topics', [])):
            matching.append(q)
    
    if not matching:
        st.info(f"No past paper questions found for {topic}. Try generating new questions!")
        return
    
    st.markdown(f"### 📖 Real LC Past Paper Questions - {topic}")
    st.caption(f"Found {len(matching)} questions from past papers")
    
    # Group by difficulty
    easy = [q for q in matching if q.get('difficulty') == 'Easy']
    medium = [q for q in matching if q.get('difficulty') == 'Medium']
    hard = [q for q in matching if q.get('difficulty') == 'Hard']
    
    # Show in tabs
    tab1, tab2, tab3 = st.tabs([f"Easy ({len(easy)})", f"Medium ({len(medium)})", f"Hard ({len(hard)})"])
    
    with tab1:
        display_past_paper_list(easy)
    
    with tab2:
        display_past_paper_list(medium)
    
    with tab3:
        display_past_paper_list(hard)

def display_past_paper_list(questions):
    """Display a list of past paper questions"""
    if not questions:
        st.info("No questions at this difficulty level")
        return
    
    for q in questions:
        # Build a unique key from the question's own data — guaranteed no clashes
        q_number = q.get('questionNumber', 'N/A')
        q_year = q.get('paper', {}).get('year', 'N/A')
        q_paper = q.get('paper', {}).get('paper', 'N/A').replace(' ', '')
        unique_key = f"past_{q_year}_{q_paper}_{q_number}"

        with st.expander(f"Q{q_number} - {q.get('description', 'No description')[:60]}..."):
            st.markdown(f"**Question:** {q_number}")
            st.markdown(f"**Paper:** {q_year} {q.get('paper', {}).get('paper', '')}")
            st.markdown(f"**Topics:** {', '.join(q.get('topics', []))}")
            st.markdown(f"**Difficulty:** {q.get('difficulty', 'N/A')}")
            st.markdown(f"**Concepts:** {', '.join(q.get('concepts', []))}")
            st.markdown(f"\n**Description:**")
            st.info(q.get('description', 'No description available'))
            
            # Generate similar button — unique key derived from question data
            if st.button(f"Generate Similar Question", key=unique_key):
                similar = generate_similar_question(
                    q.get('description', ''),
                    ', '.join(q.get('topics', [])),
                    q.get('difficulty', 'Medium')
                )
                st.markdown("**✨ New Question (Similar Style):**")
                st.markdown(similar)


# -----------------------------
# PAGE CONFIG
# -----------------------------
#st.set_page_config(page_title="LC Maths Tutor", layout="centered")

# REMOVE LEFT SIDEBAR COMPLETELY
st.markdown("""
    <style>
        /* Hide the entire sidebar */
        section[data-testid="stSidebar"] {
            display: none !important;
        }

        /* Expand main content to full width */
        div[data-testid="stAppViewBlockContainer"] {
            padding-left: 2rem !important;
            padding-right: 2rem !important;
        }

        /* Optional: remove the blank space where the sidebar used to be */
        div[data-testid="stAppViewContainer"] > div:first-child {
            padding-left: 0 !important;
        }
    </style>
""", unsafe_allow_html=True)


# -----------------------------
# QUESTION-CARD STYLING (student view)
# A coloured gradient header bar + a clean question body. Streamlit renders
# the question text and buttons as separate components, so the header is an
# HTML block and the body/buttons are styled globally to sit right under it.
# -----------------------------
st.markdown("""
<style>
  /* the gradient header bar that sits above each question */
  .aim-qhead{
    background:linear-gradient(120deg,#12324f 0%,#0074d4 100%);
    border-radius:16px 16px 0 0; padding:15px 20px;
    display:flex; align-items:center; justify-content:space-between;
    margin-top:26px;
  }
  .aim-qhead .num{display:flex; align-items:center; gap:12px; color:#fff;}
  .aim-qhead .badge{
    width:38px; height:38px; border-radius:11px; background:rgba(255,255,255,.18);
    border:1.5px solid rgba(255,255,255,.35);
    display:flex; align-items:center; justify-content:center; font-weight:800; font-size:17px;
  }
  .aim-qhead .label{font-weight:700; font-size:16px; letter-spacing:.3px;}
  .aim-qhead .tag{
    background:#ffd23f; color:#12324f; font-weight:800; font-size:11px;
    letter-spacing:1px; padding:5px 11px; border-radius:999px;
  }
  /* the question body wrapper (we emit this div ourselves around the text) */
  .aim-qbody{
    background:#ffffff; border:1px solid #eef2f7; border-top:none;
    border-radius:0 0 16px 16px; padding:16px 22px 18px 22px;
    font-size:17px; line-height:1.7; margin:0 0 12px 0;
    box-shadow:0 8px 24px rgba(18,50,79,.08);
  }
  .aim-qbody p:last-child{margin-bottom:0;}
  /* make the Show Answer / More Like This buttons match the brand */
  .aim-actions div[data-testid="stButton"] button{
    font-weight:800 !important; border-radius:12px !important;
    padding:12px 16px !important; border:none !important;
  }
  /* answer: green 'solution' header bar + white body */
  .aim-anshead{
    background:#e9f8f1; border:1px solid #d7efe4; border-bottom:none;
    border-radius:14px 14px 0 0; padding:12px 18px; margin-top:12px;
    display:flex; align-items:center; gap:10px;
  }
  .aim-anshead .tick{
    width:24px; height:24px; border-radius:50%; background:#1f9d6b; color:#fff;
    display:flex; align-items:center; justify-content:center; font-weight:800; font-size:14px;
  }
  .aim-anshead .t{font-weight:800; color:#14704d; letter-spacing:.5px; font-size:12.5px; text-transform:uppercase;}
  .aim-ansbody{
    background:#ffffff; border:1px solid #eef2f7; border-top:none;
    border-radius:0 0 14px 14px; padding:14px 20px 16px 20px;
    font-size:16px; line-height:1.72; margin-bottom:10px;
    box-shadow:0 8px 24px rgba(18,50,79,.07);
  }
  .aim-ansbody p:last-child{margin-bottom:0;}

  /* ---- TOPIC TILES + SUBTOPIC PILLS ----
     Scoped by Streamlit's per-key wrapper class (.st-key-<key>), which is
     reliable, instead of an ancestor <div> that Streamlit auto-closes. Topic
     buttons are keyed tile_*, subtopic buttons pill_*. */
  div[class*="st-key-tile_"] button{
    height:108px !important; width:100% !important;
    border-radius:16px !important; border:1.5px solid #eef2f7 !important;
    background:#ffffff !important; color:#12324f !important;
    font-weight:700 !important; font-size:13.5px !important; line-height:1.35 !important;
    white-space:normal !important; box-shadow:0 6px 18px rgba(18,50,79,.07) !important;
    padding:10px 8px !important;
  }
  div[class*="st-key-tile_"] button:hover{
    border-color:#0074d4 !important; transform:translateY(-2px);
    box-shadow:0 12px 26px rgba(18,50,79,.12) !important;
  }
  div[class*="st-key-tile_"] button[kind="primary"]{
    border-color:#0074d4 !important;
    box-shadow:0 0 0 3px rgba(0,116,212,.18),0 12px 26px rgba(18,50,79,.12) !important;
    background:linear-gradient(135deg,#eaf1fb,#ffffff) !important; color:#12324f !important;
  }
  /* make the bold symbol on a tile larger than the name below it */
  div[class*="st-key-tile_"] button p strong{ font-size:24px; }

  div[class*="st-key-pill_"] button{
    border-radius:999px !important; border:1.5px solid #dbe6f2 !important;
    background:#f5f9fd !important; color:#12324f !important;
    font-weight:600 !important; font-size:14px !important; padding:9px 15px !important;
    width:100% !important; min-height:0 !important;
  }
  div[class*="st-key-pill_"] button:hover{border-color:#0074d4 !important;}
  div[class*="st-key-pill_"] button[kind="primary"]{
    background:#0074d4 !important; border-color:#0074d4 !important; color:#fff !important;
  }
</style>
""", unsafe_allow_html=True)


def render_answer(answer_md):
    """Show an AI solution inside the styled green-header 'Solution' card.
    The answer text is rendered by st.markdown (separate call) so its $...$
    LaTeX still renders; we only wrap it in the styled container."""
    st.markdown(
        '<div class="aim-anshead"><div class="tick">✓</div>'
        '<div class="t">Step-by-step solution</div></div>'
        '<div class="aim-ansbody">',
        unsafe_allow_html=True,
    )
    st.markdown(answer_md)
    st.markdown('</div>', unsafe_allow_html=True)


# -----------------------------
# BRAND HEADER
# -----------------------------
if not _FREE_MODE:  # the free taster page has its own shorter header
  st.markdown(
    """
    <div style="text-align:center; padding: 10px 0 20px 0;">
        <h1 style="margin-bottom:0;">📘 Leaving Certificate Honours Maths</h1>
        <p style="color:#4a4a4a; font-size:18px; margin-top:5px;">
            Adaptive, exam‑style practice — built for students.
        </p>
    </div>
    """,
    unsafe_allow_html=True
)

# Show index status
if _FREE_MODE:
    pass
elif EXAM_INDEX:
    st.success(f"✅ Questions Loaded: {EXAM_INDEX.get('total_questions', 0)}")
else:
    st.warning("⚠️ Exam index not loaded - questions will be generated without LC past paper templates")

# -----------------------------
# MAIN NAVIGATION TABS
# -----------------------------

# -----------------------------
# WORKSHEET OPENED FROM AN EMAIL LINK (?worksheet=<id>)
# The link survives the login screen, so it opens straight after logging in.
# -----------------------------
# Shows ONLY that worksheet (no tabs), with a button back to the full site.
# -----------------------------
# -----------------------------
# FREE TASTER PAGE (?free)
# Questions are visible to everyone; an email unlocks the step-by-step
# solutions. Answers are cached, so each question costs one AI call in total,
# not one per visitor. "More Like This" is replaced by the sign-up offer.
# -----------------------------
_FREE_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Bump this whenever the answer prompts or maths formatting change. It is part
# of every cached answer's key, so increasing it throws away ALL old cached
# answers and forces them to regenerate under the new code. (Old answer keys
# are cached with ttl=None, so without this a fix to the prompt or rendering
# would not show on worksheets whose answers were already generated.)
_CACHE_VERSION = 2


@st.cache_data(ttl=None, show_spinner=False)
def _free_answer(question, topic, difficulty, _v=_CACHE_VERSION):
    return generate_answer(question, topic, difficulty)


def generate_final_answer(question, topic, difficulty):
    """Final answer(s) ONLY — no working, no steps, no methodology. Teacher marking key."""
    system_prompt = (
        "You are a Leaving Cert Higher Level Maths tutor producing a MARKING KEY. "
        "Give ONLY the final answer(s) to the question. Do NOT show any working, steps, "
        "method, reasoning or explanation of any kind. Output just the result. "
        "If the question has parts (i), (ii), (a), (b) etc., give the final answer for "
        "EVERY part, labelled, one per line, and NEVER leave a part blank — if you are "
        "unsure of a part, still give your best final answer for it. Keep it short. "
        "CRITICAL FORMATTING: wrap EVERY mathematical expression in single dollar signs "
        "$ ... $, including the ENTIRE answer line. Each whole answer must sit inside one "
        "$ ... $ pair, e.g. $P(\\text{all miss}) = \\left(\\dfrac{1}{3}\\right)^7 = "
        "\\dfrac{1}{2187}$. Do NOT output any LaTeX command (\\dfrac, \\binom, \\left, "
        "\\right, \\sqrt, \\text, ^ etc.) outside a $ ... $ pair. "
        "Never use $$ ... $$. Never output plain-text maths such as x^2, 1/6, sqrt(x). "
        "Keep money as plain text OUTSIDE maths (write €5, never $€5$)."
    )
    user_prompt = f"Topic: {topic}\nQuestion: {question}"
    return call_claude(system_prompt, user_prompt)


@st.cache_data(ttl=None, show_spinner=False)
def _final_answer(question, topic, difficulty, _v=_CACHE_VERSION):
    return generate_final_answer(question, topic, difficulty)


@st.cache_data(ttl=None, show_spinner=False)
def _free_similar(question, topic, difficulty, subtopics):
    # One "More Like This" question per free question, shared by all visitors,
    # so the demo costs one AI call per question in total.
    return generate_similar_question(question, topic, difficulty, list(subtopics))


def _save_free_signup(email, source, ws_id):
    """Store the lead (needs the add_free_signup function in Supabase) and
    tell the admin. Never blocks the visitor if either step fails."""
    try:
        _auth_supabase.rpc("add_free_signup", {
            "p_email": email, "p_source": source, "p_ws": int(ws_id),
        }).execute()
    except Exception:
        pass
    if _RESEND_API_KEY and _ADMIN_NOTIFY_EMAIL:
        try:
            requests.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {_RESEND_API_KEY}"},
                json={
                    "from": f"aiMATHS <{_WORKSHEET_FROM}>",
                    "to": [_ADMIN_NOTIFY_EMAIL],
                    "subject": f"New free taster sign-up: {email}",
                    "text": (f"{email} unlocked the free taster worksheet #{ws_id}.\n"
                             f"Source: {source or 'not tagged'}"),
                },
                timeout=10,
            )
        except Exception:
            pass


def _free_offer_box(email=None, key="offer"):
    st.markdown(
        """
        <div style="background:#12324f;color:#fff;padding:20px 22px;border-radius:14px;margin:18px 0 8px 0;">
          <div style="font-size:20px;font-weight:bold;margin-bottom:6px;">Want more like this?</div>
          <div style="font-size:16px;line-height:1.5;opacity:.92;">
            Members get <b>unlimited fresh questions</b> on every topic, each with a full
            step-by-step solution, and a fresh question every time they tap <b>More Like This</b>.
            <b>&euro;49 once</b>, no subscription.
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    _url = _STRIPE_PAYMENT_LINK or _APP_URL
    if email and _STRIPE_PAYMENT_LINK:
        _url = f"{_STRIPE_PAYMENT_LINK}?prefilled_email={requests.utils.quote(email)}"
    st.link_button("Get full access for €49 →", _url, use_container_width=True, type="primary")
    st.caption("After paying, log in on this site with the same email address.")


if _FREE_MODE:
    _req = str(st.query_params.get("free") or "")
    _free_id = _req if _req in _FREE_IDS else _FREE_IDS[0]
    _free_src = (st.query_params.get("src") or "").strip()[:30]
    try:
        _free_ws = load_shared_worksheet(int(_free_id))
    except Exception:
        _free_ws = None

    _giveaway_banner()

    st.markdown(
        """
        <div style="text-align:center;margin:0 0 14px 0;">
          <div style="display:inline-block;background:#ffd23f;color:#12324f;font-weight:bold;
                      padding:6px 14px;border-radius:999px;font-size:14px;letter-spacing:1px;">
            FREE · NO CARD NEEDED
          </div>
          <h2 style="margin:12px 0 4px 0;">Try aiMATHS free</h2>
          <p style="color:#4a4a4a;font-size:17px;margin:0;">
            Real exam-style questions with full step-by-step solutions.
          </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not _free_ws:
        st.warning("The free worksheet isn't available right now. Please check back soon.")
        _free_offer_box(key="offer_none")
        st.stop()

    _free_email = st.session_state.get("free_email") or st.session_state.get("email")

    st.markdown(f"### {html.escape(_free_ws['title'])}")
    st.caption(f"{_free_ws['topic']} · {_free_ws['difficulty']}")

    if not _free_email:
        with st.container(border=True):
            st.markdown("**Enter your email to unlock the step-by-step solutions "
                        "and More Like This (free).**")
            with st.form("free_unlock"):
                _fe = st.text_input("Email address", placeholder="you@example.com")
                _go = st.form_submit_button("Unlock solutions", use_container_width=True)
            st.caption("We'll also send you a free practice question now and then. "
                       "Reply 'unsubscribe' to any email to stop.")
            if _go:
                _fe = (_fe or "").strip().lower()
                if not _FREE_EMAIL_RE.match(_fe):
                    st.error("Please enter a valid email address.")
                else:
                    st.session_state["free_email"] = _fe
                    _save_free_signup(_fe, _free_src, _free_id)
                    st.rerun()
    else:
        st.success("Solutions unlocked. Tap **Show Answer** under any question.")

    _ftag = html.escape(str(_free_ws.get("difficulty") or "").upper())
    for _i, _q in enumerate(_free_ws.get("questions") or []):
        st.markdown(
            f"""
            <div class="aim-qhead">
              <div class="num">
                <div class="badge">{_i+1}</div>
                <div class="label">Question</div>
              </div>
              <span class="tag">{_ftag}</span>
            </div>
            <div class="aim-qbody">
            """,
            unsafe_allow_html=True,
        )
        st.markdown(_q)   # separate call so LaTeX ($...$) renders
        st.markdown('</div>', unsafe_allow_html=True)
        _k = f"free_{_free_ws['id']}_{_i}"
        _topic, _diff = _free_ws["topic"], _free_ws["difficulty"]
        if _free_email:
            _b1, _b2 = st.columns(2)
            with _b1:
                if st.button("Show Answer", key=f"{_k}_ans", use_container_width=True):
                    st.session_state[f"{_k}_open"] = True
            with _b2:
                if st.button("More Like This", key=f"{_k}_more", use_container_width=True):
                    st.session_state[f"{_k}_sim"] = True
            if st.session_state.get(f"{_k}_open"):
                with st.spinner("Working it out..."):
                    render_answer(_free_answer(_q, _topic, _diff))
            if st.session_state.get(f"{_k}_sim"):
                with st.spinner("Writing another question..."):
                    _sim = _free_similar(_q, _topic, _diff, tuple(_free_ws.get("subtopics") or []))
                st.markdown(
                    "<div style='background:#f7f9fc;padding:10px 14px;border-radius:8px;"
                    "border:1px solid #e3e6eb;margin-top:6px;'><b>Another question like this:</b></div>",
                    unsafe_allow_html=True,
                )
                st.markdown(_sim)
                if st.button("Show Answer to this one", key=f"{_k}_sim_ans"):
                    st.session_state[f"{_k}_sim_open"] = True
                if st.session_state.get(f"{_k}_sim_open"):
                    with st.spinner("Working it out..."):
                        render_answer(_free_answer(_sim, _topic, _diff))
                st.caption("🔓 Members get a brand-new question every time they tap More Like This.")
        else:
            _b1, _b2 = st.columns(2)
            with _b1:
                st.button("🔒 Show Answer", key=f"{_k}_locked",
                          disabled=True, use_container_width=True)
            with _b2:
                st.button("🔒 More Like This", key=f"{_k}_more_locked",
                          disabled=True, use_container_width=True)
        st.markdown("---")

    _free_offer_box(_free_email, key="offer_bottom")
    st.stop()


def _leave_linked_worksheet():
    if "worksheet" in st.query_params:
        del st.query_params["worksheet"]


_linked_id = st.query_params.get("worksheet") or st.session_state.pop("pending_worksheet", None)
if _linked_id:
    try:
        _linked = load_shared_worksheet(int(_linked_id)) if str(_linked_id).isdigit() else None
        _link_error = None
    except Exception as e:
        _linked, _link_error = None, e

    st.button("← Back to all questions", key="back_from_ws_top",
              on_click=_leave_linked_worksheet)

    if _linked:
        st.markdown(
            f"""
            <div style="background:#eef7ee;padding:16px;border-radius:10px;
                        border:1px solid #b9dcb9;margin:10px 0;">
                <h3 style="margin:0;">📬 {html.escape(_linked['title'])}</h3>
            </div>
            """,
            unsafe_allow_html=True,
        )
        show_shared_worksheet(_linked, "link_ans")
        st.markdown("---")
        st.button("← Back to all questions", key="back_from_ws_bottom",
                  on_click=_leave_linked_worksheet)
    elif _link_error and st.session_state.get("email") == _ADMIN_EMAIL:
        st.error(f"Couldn't load worksheet #{_linked_id} (only you see this): {_link_error}")
    else:
        st.warning("Sorry, that worksheet couldn't be found. It may have been removed. "
                   "You'll find all current worksheets in the 📬 Shared Worksheets tab.")

    # worksheet view only: don't draw the rest of the page underneath
    st.stop()

# ===========================================================================
# ROLE PICKER  (teacher vs student) — only for the normal paid app
# ===========================================================================
def _printable_page(ws, with_answers, answers=None):
    """Build a clean printable HTML page (MathJax-rendered) for a worksheet.
    with_answers=False -> questions only. True -> questions + worked solutions.
    answers: optional list of pre-generated solution strings (one per question)."""
    import html as _h
    title = _h.escape(ws.get("title") or "Worksheet")
    topic = _h.escape(ws.get("topic") or "")
    diff = _h.escape(ws.get("difficulty") or "")
    questions = ws.get("questions") or []
    answers = answers or []

    def _mathsafe(text):
        """Minimal, surgical fix: ONLY pull a euro amount out of a $...$ maths
        block, because € is not valid inline LaTeX and makes MathJax error.
        Everything else is left EXACTLY as the generator produced it, so valid
        maths renders just as it did before — we do not wrap, re-label, or
        rewrite any other content.

        For each $...$ block that contains a €, we close the maths before the
        euro amount, print the amount as plain text, and reopen the maths after
        it. Blocks with no € are returned untouched."""
        if not text:
            return ""
        s = str(text)

        def _lift_euro_in_block(m):
            inner = m.group(1)
            if "€" not in inner:
                return m.group(0)  # leave normal maths completely alone
            inner = re.sub(r"\s*€\s*([0-9][0-9.,]*)\s*",
                           lambda e: "$ €" + e.group(1) + " $", inner)
            rebuilt = "$" + inner + "$"
            return rebuilt.replace("$$", "").replace("$ $", " ")

        return re.sub(r"\$([^$]*)\$", _lift_euro_in_block, s)

    def _br(text):
        """Turn line breaks into HTML <br> so sub-parts (i), (ii)... print on
        their own lines, matching the student view. Leaves balanced LaTeX
        ($...$) untouched for MathJax. Collapses the markdown hard-break (two
        spaces + newline) and any plain newline into a single <br>. Also turns
        markdown bold (**like this**) into <b>…</b>, because the model sometimes
        labels parts as **(i)** and this page is raw HTML, so the asterisks
        would otherwise print literally."""
        s = _mathsafe(text)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)   # **bold** -> <b>bold</b>
        return re.sub(r" *\n", "<br>", s)

    blocks = ""
    for i, q in enumerate(questions):
        blocks += f'<div class="q"><div class="qn">Question {i+1}</div><div class="qt">{_br(q)}</div>'
        if with_answers:
            ans = answers[i] if i < len(answers) else ""
            blocks += f'<div class="an"><div class="al">Answer</div><div class="at">{_br(ans)}</div></div>'
        blocks += "</div>"

    kind = "Answer Key" if with_answers else "Questions"
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<script>
MathJax = {{ tex: {{ inlineMath: [['$','$']] }}, svg: {{ fontCache: 'global' }} }};
</script>
<script src="https://cdnjs.cloudflare.com/ajax/libs/mathjax/3.2.2/es5/tex-mml-chtml.min.js"></script>
<style>
  body {{ font-family: Georgia, 'Times New Roman', serif; color:#111; max-width:800px; margin:0 auto; padding:24px; }}
  .head {{ border-bottom:3px solid #12324f; padding-bottom:12px; margin-bottom:20px; }}
  .brand {{ color:#12324f; font-weight:bold; font-size:20px; }}
  .title {{ font-size:24px; font-weight:bold; margin:6px 0 2px 0; }}
  .meta {{ color:#555; font-size:14px; }}
  .kind {{ display:inline-block; background:#12324f; color:#fff; font-size:12px; padding:3px 10px; border-radius:12px; margin-top:6px; }}
  .q {{ margin:0 0 22px 0; padding-bottom:14px; border-bottom:1px solid #eee; }}
  .qn {{ font-weight:bold; color:#12324f; margin-bottom:6px; }}
  .qt {{ font-size:16px; line-height:1.6; }}
  .an {{ margin-top:12px; background:#f6f8fb; border-left:3px solid #0074d4; padding:10px 14px; border-radius:0 8px 8px 0; }}
  .al {{ font-weight:bold; color:#0074d4; font-size:13px; text-transform:uppercase; letter-spacing:1px; margin-bottom:6px; }}
  .at {{ font-size:15px; line-height:1.6; }}
  .printbar {{ position:sticky; top:0; z-index:1000; background:#ffffff; padding:14px 0; margin-bottom:10px; text-align:center; box-shadow:0 2px 8px rgba(0,0,0,0.12); }}
  .printbtn {{ background:#ffd23f; color:#12324f; border:none; font-weight:bold; font-size:16px; padding:12px 28px; border-radius:8px; cursor:pointer; }}
  @media print {{ .printbar {{ display:none; }} body {{ padding:0; }} }}
</style>
</head>
<body>
  <div class="printbar"><button class="printbtn" onclick="window.print()">🖨️ Print / Save as PDF</button></div>
  <div class="head">
    <div class="brand">aiMATHS</div>
    <div class="title">{title}</div>
    <div class="meta">{topic} · {diff}</div>
    <div class="kind">{kind}</div>
  </div>
  {blocks}
  <div style="margin-top:30px;color:#999;font-size:12px;text-align:center;">aimaths.ie</div>
</body>
</html>"""


if not _FREE_MODE:
    st.session_state.setdefault("role", None)

    if st.session_state.role is None:
        st.markdown("""
        <style>
          .role-hero {
            text-align:center; padding:28px 16px 10px 16px;
          }
          .role-hero h1 {
            font-size:2.4rem; color:#12324f; margin:0 0 6px 0; letter-spacing:1px;
          }
          .role-hero p { color:#5b6b7c; font-size:1.15rem; margin:0; }
          .role-card {
            background:#ffffff; border-radius:18px; padding:30px 24px;
            box-shadow:0 6px 22px rgba(18,50,79,0.10);
            text-align:center; border:1px solid #eef2f7; margin-bottom:8px;
            height:260px;
            display:flex; flex-direction:column; align-items:center; justify-content:center;
          }
          .role-card .emoji { font-size:3.4rem; line-height:1; }
          .role-card.teacher { background:linear-gradient(160deg,#eaf1fb 0%,#ffffff 60%); }
          .role-card.student { background:linear-gradient(160deg,#fff6e0 0%,#ffffff 60%); }
          .role-card h2 { color:#12324f; font-size:1.5rem; margin:14px 0 8px 0; }
          .role-card p { color:#5b6b7c; font-size:1rem; margin:0; line-height:1.5; }
          /* make the Streamlit buttons under the cards big and bold */
          div[data-testid="stButton"] button {
            font-size:1.15rem !important; font-weight:700 !important;
            padding:0.85rem 1rem !important; border-radius:10px !important;
            width:100% !important;
          }
          .block-container { max-width: 820px; }
        </style>
        <div class="role-hero">
          <h1>aiMATHS</h1>
          <p>Welcome! How are you using aiMATHS today?</p>
        </div>
        """, unsafe_allow_html=True)

        _rc1, _rc2 = st.columns(2)
        with _rc1:
            st.markdown("""
            <div class="role-card teacher">
              <div class="emoji">👩‍🏫</div>
              <h2>I'm a Teacher</h2>
              <p>Browse worksheets and download them as printable PDFs — questions, or a full answer key with worked solutions.</p>
            </div>
            """, unsafe_allow_html=True)
            if st.button("Continue as Teacher →", use_container_width=True, key="role_teacher"):
                st.session_state.role = "teacher"
                st.rerun()
        with _rc2:
            st.markdown("""
            <div class="role-card student">
              <div class="emoji">🎓</div>
              <h2>I'm a Student</h2>
              <p>Practise unlimited exam-style questions and worksheets, each with a full step-by-step solution.</p>
            </div>
            """, unsafe_allow_html=True)
            if st.button("Continue as Student →", use_container_width=True, key="role_student"):
                st.session_state.role = "student"
                st.rerun()

        st.markdown("<p style='text-align:center;color:#9aa7b4;margin-top:18px;'>You can switch between Teacher and Student at any time.</p>", unsafe_allow_html=True)
        st.stop()

    # a small bar to switch role
    _rsw1, _rsw2 = st.columns([4, 1])
    with _rsw2:
        if st.button("Switch role"):
            st.session_state.role = None
            st.rerun()

    # -----------------------------------------------------------------------
    # TEACHER SECTION — browse worksheets, download Questions / Answer Key PDF
    # -----------------------------------------------------------------------
    if st.session_state.role == "teacher":
        st.title("👩‍🏫 Teacher — Worksheets")
        st.write("Pick a worksheet, then open the printable page and use your browser's "
                 "**Print → Save as PDF**. One version has questions only; the other has "
                 "questions with full worked solutions.")
        try:
            _tsheets = load_shared_worksheets(n=50)
        except Exception as e:
            _tsheets = []
            st.error(f"Couldn't load worksheets: {e}")

        if not _tsheets:
            st.info("No worksheets available yet.")
        else:
            _opts = {f"{w.get('title','Worksheet')}  ·  {w.get('topic','')} ({w.get('difficulty','')})": w
                     for w in _tsheets}
            _choice = st.selectbox("Choose a worksheet", list(_opts.keys()))
            _ws = _opts[_choice]

            # If the teacher generated a parallel version of THIS worksheet, use it.
            _gen = st.session_state.get("teacher_generated")
            _active = _ws
            if _gen and _gen.get("_source_id") == _ws["id"]:
                _active = _gen
                st.success("Showing a new version of this worksheet (same questions, new numbers). "
                           "The downloads below are for this new version.")

            _d1, _d2 = st.columns(2)
            with _d1:
                _show_q = st.button("📄 Open Questions (print / save PDF)", use_container_width=True)
            with _d2:
                _show_a = st.button("📝 Open Answer Key (answers only)", use_container_width=True)

            # Generate-another button
            if st.button("🔄 Generate another like this (same questions, new numbers)",
                         use_container_width=True):
                _src_qs = _ws.get("questions") or []
                _newq = []
                _gp = st.progress(0.0, text="Generating a new version...")
                try:
                    for _gi, _gq in enumerate(_src_qs):
                        _newq.append(generate_similar_question(
                            _gq, _ws.get("topic", ""), _ws.get("difficulty", ""),
                            _ws.get("subtopics"), avoid=[_gq]
                        ))
                        _gp.progress((_gi + 1) / max(len(_src_qs), 1),
                                     text=f"Generating a new version... ({_gi + 1} of {len(_src_qs)})")
                    _gp.empty()
                except BusyError:
                    _gp.empty()
                    st.warning("⏳ Very busy right now. Please wait a few seconds and try again.")
                    st.stop()
                st.session_state["teacher_generated"] = {
                    "_source_id": _ws["id"],
                    "id": f"gen_{_ws['id']}",
                    "title": (_ws.get("title") or "Worksheet") + " (new version)",
                    "topic": _ws.get("topic", ""),
                    "difficulty": _ws.get("difficulty", ""),
                    "subtopics": _ws.get("subtopics"),
                    "questions": _newq,
                }
                st.session_state.pop("teacher_render", None)
                st.rerun()

            if _show_q:
                st.session_state["teacher_render"] = ("q", _active["id"])
            if _show_a:
                st.session_state["teacher_render"] = ("a", _active["id"])

            _render = st.session_state.get("teacher_render")
            if _render and _render[1] == _active["id"]:
                _want_answers = (_render[0] == "a")
                _answers = []
                if _want_answers:
                    _qs = _active.get("questions") or []
                    _prog = st.progress(0.0, text="Preparing the answer key...")
                    try:
                        for _qi, _qq in enumerate(_qs):
                            _answers.append(_final_answer(_qq, _active.get("topic", ""), _active.get("difficulty", "")))
                            _prog.progress((_qi + 1) / max(len(_qs), 1),
                                           text=f"Preparing the answer key... ({_qi + 1} of {len(_qs)})")
                        _prog.empty()
                    except BusyError:
                        _prog.empty()
                        st.warning("⏳ Very busy right now. Please wait a few seconds and try again.")
                        st.stop()
                _page = _printable_page(_active, with_answers=_want_answers, answers=_answers)
                components.html(_page, height=900, scrolling=True)
                st.caption("Use the 🖨️ button at the top of the page above, then choose "
                           "'Save as PDF' in the print dialog.")

        st.stop()  # teachers don't see the student app below



main_tab1, main_tab2 = st.tabs(["🎯 Generate New Questions", "📬 Shared Worksheets"])

with main_tab1:
    # -----------------------------
    # TOPIC + SUBTOPICS  (tile picker + subtopic pills)
    # -----------------------------
    st.session_state.setdefault("gen_topic", TOPICS[0])
    st.session_state.setdefault("gen_subtopics", [])

    st.markdown("#### 1 · Choose a topic")

    # --- topic tiles: a grid of styled buttons (4 per row, reflows on mobile) ---
    # Styling is scoped by each button's st-key-tile_* wrapper (see CSS), so no
    # wrapper div is needed here.
    _per_row = 4
    for _r in range(0, len(TOPICS), _per_row):
        _cols = st.columns(_per_row)
        for _c, _t in zip(_cols, TOPICS[_r:_r + _per_row]):
            with _c:
                _sym = TOPIC_SYMBOLS.get(_t, "•")
                _is_sel = (st.session_state.gen_topic == _t)
                # Label: bold symbol, a line break, then the topic name. Bold and
                # line breaks render reliably in Streamlit button labels; if a
                # build collapses the break it still reads "symbol  name".
                _lbl = f"**{_sym}**\n\n{_t}"
                if st.button(_lbl, key=f"tile_{_t}",
                             use_container_width=True,
                             type="primary" if _is_sel else "secondary"):
                    if st.session_state.gen_topic != _t:
                        st.session_state.gen_topic = _t
                        st.session_state.gen_subtopics = []  # reset on topic change
                        st.rerun()

    topic = st.session_state.gen_topic

    # --- subtopic pills for the chosen topic ---
    st.markdown(
        f'<div class="aim-anshead" style="background:#eaf1fb;border-color:#d4e4fa;'
        f'border-radius:14px;margin-top:22px;">'
        f'<div class="t" style="color:#0074d4;">2 · {html.escape(topic)} — pick subtopics</div></div>',
        unsafe_allow_html=True,
    )
    _subs = get_subtopics(topic)  # includes "🎲 Lucky Dip" at the top
    _pcols = st.columns(3)
    for _idx, _s in enumerate(_subs):
        with _pcols[_idx % 3]:
            _sel = _s in st.session_state.gen_subtopics
            if st.button(_s, key=f"pill_{topic}_{_s}", use_container_width=True,
                         type="primary" if _sel else "secondary"):
                _cur = list(st.session_state.gen_subtopics)
                if _s in _cur:
                    _cur.remove(_s)
                else:
                    _cur.append(_s)
                st.session_state.gen_subtopics = _cur
                st.rerun()

    subtopics = list(st.session_state.gen_subtopics)
    if subtopics:
        st.caption("Selected: " + ", ".join(subtopics))

    st.markdown("---")

    # -----------------------------
    # SESSION STATE
    # -----------------------------
    if "questions" not in st.session_state:
        st.session_state.questions = []
    if "difficulty" not in st.session_state:
        st.session_state.difficulty = []
    if "similar_questions" not in st.session_state:
        st.session_state.similar_questions = {}

    # -----------------------------
    # WORKSHEET BUTTONS (MOBILE‑FIRST)
    # -----------------------------
    st.markdown("### Generate Exam Questions")

    # Row 1 — Difficulty
    c1, c2, c3 = st.columns(3)

    def _safe_generate(diff):
        try:
            with st.spinner("Generating your questions..."):
                st.session_state.questions = generate_worksheet(topic, subtopics, diff)
                st.session_state.difficulty = diff
        except BusyError:
            st.warning("⏳ The question generator is very busy right now. "
                       "Please wait a few seconds and tap the button again.")
        except Exception:
            st.error("Something went wrong generating the questions. Please try again.")

    with c1:
        if st.button("Easy", use_container_width=True):
            _safe_generate("Easy")

    with c2:
        if st.button("Medium", use_container_width=True):
            _safe_generate("Medium")

    with c3:
        if st.button("Hard", use_container_width=True):
            _safe_generate("Hard")

    # Row 2 — Exam Style
    c4, = st.columns(1)

    with c4:
        if st.button("📝 Multi-Part Exam Questions", use_container_width=True):
            st.session_state.difficulty = "Exam Style"
            st.session_state.questions = generate_multipart_questions(topic, subtopics)

    st.markdown("---")

    # -----------------------------
    # DISPLAY WORKSHEET
    # -----------------------------
    questions = st.session_state.questions
    difficulty = st.session_state.difficulty

    if questions:
        st.markdown(
            f"""
            <h2 style="margin-bottom:0;">{topic} Exam Paper Questions</h2>
            <p style="color:#6a6a6a; margin-top:0;">
                Mode: <strong>{difficulty}</strong>
            </p>
            """,
            unsafe_allow_html=True
        )

        if subtopics:
            st.caption("Subtopics: " + ", ".join(subtopics))

        _tag = (difficulty if difficulty and difficulty != "Exam Style" else "EXAM STYLE")
        _tag = html.escape(str(_tag).upper())
        for i, q in enumerate(questions):
            st.markdown(
                f"""
                <div class="aim-qhead">
                  <div class="num">
                    <div class="badge">{i+1}</div>
                    <div class="label">Question</div>
                  </div>
                  <span class="tag">{_tag}</span>
                </div>
                <div class="aim-qbody">
                """,
                unsafe_allow_html=True,
            )

            st.markdown(q)   # rendered separately so LaTeX ($...$) still works
            st.markdown('</div>', unsafe_allow_html=True)  # close aim-qbody

            st.markdown('<div class="aim-actions">', unsafe_allow_html=True)
            b1, b2 = st.columns(2)

            with b1:
                show_ans = st.button(f"Show Answer", key=f"ans_{i}", use_container_width=True, type="primary")
            with b2:
                show_sim = st.button(f"More Like This", key=f"more_{i}", use_container_width=True)
            st.markdown('</div>', unsafe_allow_html=True)

            if show_ans:
                with st.spinner("Working it out..."):
                    ans = generate_answer(q, topic, difficulty)
                render_answer(ans)

            # stable per-question key so the similar question persists across reruns
            _qkey = "main_" + hashlib.md5(q.encode()).hexdigest()

            if show_sim:
                _hist = similar_history(_qkey)
                with st.spinner("Writing another question..."):
                    sim = generate_similar_question(q, topic, difficulty, subtopics, avoid=_hist)
                _hist.append(sim)
                st.session_state[f"{_qkey}_sim"] = sim

            # keep the extra question (and its own Show Answer button) on screen
            _sim = st.session_state.get(f"{_qkey}_sim")
            if _sim:
                st.markdown(
                    "<div style='background:#f7f9fc;padding:10px 14px;border-radius:8px;"
                    "border:1px solid #e3e6eb;margin-top:6px;'><b>Another question like this:</b></div>",
                    unsafe_allow_html=True,
                )
                st.markdown(_sim)
                if st.button("Show Answer to this one", key=f"{_qkey}_sim_ans"):
                    with st.spinner("Working it out..."):
                        render_answer(generate_answer(_sim, topic, difficulty))

    else:
        st.info("Choose a topic, pick subtopics, and select mode to begin.")

# -----------------------------
# SHARED WORKSHEETS (sent to all students from the admin panel)
# -----------------------------
with main_tab2:
    try:
        _sheets = load_shared_worksheets()
    except Exception as e:
        _sheets = []
        if st.session_state.get("email") == _ADMIN_EMAIL:
            st.error(f"Couldn't load shared worksheets (only you see this): {e}")
        else:
            st.warning("Shared worksheets are unavailable right now. Please try again later.")
    if not _sheets:
        st.info("No shared worksheets yet. Check back soon!")
    for _n, _ws in enumerate(_sheets):
        _when = str(_ws.get("created_at", ""))[:10]
        with st.expander(f"📄 {_ws['title']} ({_when})", expanded=False):
            show_shared_worksheet(_ws, "ws_ans")

# ===========================================================================
# ADMIN DASHBOARD  (two-factor: logged in as ADMIN_EMAIL + magic code to
# ADMIN_NOTIFY_EMAIL). Uses the service-role key, created ONLY inside the
# unlocked block. Provides: waitlist, user lookup, grant/revoke free access,
# stats, and GDPR delete.
# ===========================================================================
import random as _admin_random
from collections import Counter as _AdminCounter

def _admin_service_client():
    return create_client(_SUPABASE_URL, os.getenv("SUPABASE_SERVICE_KEY"))

def _email_worksheet_to_all(db, ws_id, title, levels=None):
    """Email a saved worksheet to students who haven't opted out.
    levels: a set/list of levels (e.g. {'LCH'}) to target. If None/empty, emails
    EVERY student (including those with no level set yet). If given, only students
    whose level is in that set are emailed (students with no level are skipped)."""
    _all = db.table("paid_users").select("*").execute().data or []
    _want = set(levels) if levels else None
    _to = sorted({u["email"] for u in _all
                  if u.get("email") and not u.get("email_opt_out")
                  and (_want is None or u.get("level") in _want)})
    if not _to:
        st.warning("No matching students to email.")
        return
    _scope = ("all levels" if _want is None else ", ".join(sorted(_want)))
    with st.spinner(f"Emailing {len(_to)} students ({_scope})..."):
        _ok, _bad = _send_worksheet_emails(_to, title, ws_id)
    st.success(f"Emailed '{title}' to {_ok} of {len(_to)} students ({_scope}).")
    if _bad:
        st.warning(f"{len(_bad)} emails failed:")
        st.text_area("Failed addresses", "\n".join(_bad), height=120,
                     key=f"failed_{ws_id}")

if st.session_state.get("email") == _ADMIN_EMAIL:
    st.divider()
    st.subheader("🔒 Admin")

    st.session_state.setdefault("admin_unlocked", False)
    st.session_state.setdefault("admin_code_sent", False)

    # ---- two-factor unlock ----
    if not st.session_state.admin_unlocked:
        if not st.session_state.admin_code_sent:
            if st.button("Unlock admin (send me a code)"):
                _c = f"{_admin_random.randint(0, 999999):06d}"
                if _send_admin_code(_c):
                    st.session_state.admin_code = _c
                    st.session_state.admin_code_sent = True
                    st.rerun()
                else:
                    st.error("Couldn't send the admin code. Check Resend settings.")
        else:
            st.info("An unlock code was sent to your admin email.")
            _entered = st.text_input("Enter admin code", key="admin_code_entry")
            if st.button("Unlock"):
                if _entered.strip() == st.session_state.get("admin_code"):
                    st.session_state.admin_unlocked = True
                    st.session_state.admin_code_sent = False
                    st.session_state.pop("admin_code", None)
                    st.rerun()
                else:
                    st.error("Incorrect code.")
            if st.button("Resend / start over"):
                st.session_state.admin_code_sent = False
                st.session_state.pop("admin_code", None)
                st.rerun()

    # ---- unlocked: the five panels ----
    else:
        _db = _admin_service_client()

        if st.button("Lock admin"):
            st.session_state.admin_unlocked = False
            st.rerun()

        _tabs = st.tabs([
            "📊 Stats", "🔎 Look up user", "🎁 Free access",
            "📝 Waitlist", "🗑️ Delete user", "📤 Send worksheet",
            "🗂️ Manage worksheets"
        ])

        # ---------- 1) STATS ----------
        with _tabs[0]:
            st.markdown("#### Overview")
            try:
                _users = _db.table("paid_users").select("*").execute().data or []
                _events = _db.table("login_events").select("*").execute().data or []
                _paid = sum(1 for u in _users if u.get("access_type", "paid") == "paid")
                _free = sum(1 for u in _users if u.get("access_type") == "free")
                c1, c2, c3, c4 = st.columns(4)
                c1.metric("Total users", len(_users))
                c2.metric("Paid", _paid)
                c3.metric("Free", _free)
                c4.metric("Total logins", len(_events))

                # breakdown by level (so you can see who's tagged for targeting)
                _by_level = _AdminCounter(u.get("level") or "— not set" for u in _users)
                st.write("**By level:** " + ", ".join(
                    f"{k}: {v}" for k, v in sorted(_by_level.items())))

                # signups in last 7 days (by paid_at)
                from datetime import datetime as _dt, timezone as _tz, timedelta as _td
                _week_ago = _dt.now(_tz.utc) - _td(days=7)
                _recent = 0
                for u in _users:
                    ts = u.get("paid_at")
                    if ts:
                        try:
                            if _dt.fromisoformat(str(ts).replace("Z", "+00:00")) >= _week_ago:
                                _recent += 1
                        except Exception:
                            pass
                st.metric("New users (last 7 days)", _recent)
            except Exception as e:
                st.error(f"Couldn't load stats: {e}")

        # ---------- 2) LOOK UP USER ----------
        with _tabs[1]:
            st.markdown("#### Look up a user by email")
            _q = st.text_input("Email", key="lookup_email")
            if st.button("Look up"):
                _e = _q.strip().lower()
                if _e:
                    try:
                        _u = _db.table("paid_users").select("*").eq("email", _e).execute().data
                        if _u:
                            row = _u[0]
                            st.success(f"✅ {_e} has access ({row.get('access_type','paid')})")
                            st.write(f"Since: {row.get('paid_at','—')}")
                        else:
                            st.warning(f"❌ {_e} has NOT paid / no access.")
                        _logs = _db.table("login_events").select("*").eq("email", _e).execute().data or []
                        st.write(f"Login count: {len(_logs)}")
                        if _logs:
                            _last = max(l.get("logged_in_at","") for l in _logs)
                            st.write(f"Last login: {_last}")
                    except Exception as e:
                        st.error(f"Lookup failed: {e}")
                else:
                    st.error("Enter an email.")

        # ---------- 3) GRANT / REVOKE FREE ACCESS ----------
        with _tabs[2]:
            st.markdown("#### Grant free access")
            _fe = st.text_input("Email to grant free access", key="grant_email")
            _send_welcome = st.checkbox("Send them the welcome email", value=True,
                                        key="grant_send_welcome")
            if st.button("Grant free access"):
                _e = _fe.strip().lower()
                if _e:
                    try:
                        _db.table("paid_users").upsert(
                            {"email": _e, "access_type": "free"}
                        ).execute()
                        st.success(f"Granted free access to {_e}")
                    except Exception as e:
                        st.error(f"Failed: {e}")
                    else:
                        if _send_welcome:
                            if _send_welcome_email(_e):
                                st.success(f"Welcome email sent to {_e}")
                            else:
                                st.warning("Access granted, but the welcome email failed to send. "
                                           "Check RESEND_API_KEY and WORKSHEET_FROM, then use the "
                                           "button below to try again.")
                else:
                    st.error("Enter an email.")

            st.markdown("#### Send the welcome email only")
            st.caption("For someone who already has access, e.g. a paying customer.")
            _we = st.text_input("Email to send the welcome email to", key="welcome_only_email")
            if st.button("Send welcome email", key="welcome_only_btn"):
                _e = (_we or "").strip().lower()
                if not _e or "@" not in _e:
                    st.error("Enter a valid email address.")
                elif _send_welcome_email(_e):
                    st.success(f"Welcome email sent to {_e}")
                else:
                    st.error("Sending failed. Check RESEND_API_KEY and WORKSHEET_FROM.")

            st.markdown("#### Revoke access")
            _re = st.text_input("Email to revoke access", key="revoke_email")
            if st.button("Revoke access"):
                _e = _re.strip().lower()
                if _e:
                    try:
                        _db.table("paid_users").delete().eq("email", _e).execute()
                        st.success(f"Revoked access for {_e}")
                    except Exception as e:
                        st.error(f"Failed: {e}")
                else:
                    st.error("Enter an email.")

        # ---------- 4) WAITLIST ----------
        with _tabs[3]:
            st.markdown("#### Waitlist signups")
            try:
                _wl = _db.table("waitlist").select("*").order("created_at", desc=True).execute().data or []
                if _wl:
                    # breakdown by level
                    _by_level = _AdminCounter(w.get("level","(unknown)") for w in _wl)
                    st.write("**By level:** " + ", ".join(f"{k}: {v}" for k, v in _by_level.items()))
                    st.dataframe(_wl, use_container_width=True)
                    # simple copy-paste export of emails
                    _emails = "\n".join(w.get("email","") for w in _wl)
                    st.text_area("All waitlist emails (copy to clipboard)", _emails, height=150)
                else:
                    st.info("No waitlist signups yet.")
            except Exception as e:
                st.error(f"Couldn't load waitlist: {e}")

        # ---------- 5) DELETE USER (GDPR) ----------
        with _tabs[4]:
            st.markdown("#### Delete a user's data (GDPR)")
            st.caption("Removes the user from paid_users and login_events. This is permanent.")
            _de = st.text_input("Email to delete", key="delete_email")
            _confirm = st.checkbox("I understand this permanently deletes their data")
            if st.button("Delete user data"):
                _e = _de.strip().lower()
                if not _e:
                    st.error("Enter an email.")
                elif not _confirm:
                    st.error("Tick the confirmation box first.")
                else:
                    try:
                        _db.table("paid_users").delete().eq("email", _e).execute()
                        _db.table("login_events").delete().eq("email", _e).execute()
                        _db.table("waitlist").delete().eq("email", _e).execute()
                        st.success(f"Deleted all data for {_e}")
                    except Exception as e:
                        st.error(f"Delete failed: {e}")

        def _nice_title(topic, subtopics):
            name = {'Differentation': 'Differentiation'}.get(topic, topic)
            if any('Lucky Dip' in s for s in (subtopics or [])):
                return f'{name} (Lucky Dip) Worksheet'
            return f'{name} Worksheet'

        # ---------- 6) SEND WORKSHEET TO ALL STUDENTS ----------
        with _tabs[5]:
            st.markdown("#### Send a worksheet to every student")
            st.caption("Generate, edit, then send. Students see it in the 📬 Shared Worksheets "
                       "tab and get an email telling them it's there.")

            _bt = st.selectbox("Topic", TOPICS, key="bc_topic")
            _bs = st.multiselect("Subtopics", get_subtopics(_bt), key="bc_subtopics")
            _bd = st.radio("Difficulty", ["Easy", "Medium", "Hard"],
                           horizontal=True, key="bc_difficulty")

            st.markdown("**Option A:** generate 10 questions from the subtopics above")
            if st.button("Generate worksheet", key="bc_generate"):
                if not _bs:
                    st.error("Pick at least one subtopic (or Lucky Dip).")
                else:
                    with st.spinner("Generating..."):
                        _gen = generate_worksheet(_bt, _bs, _bd)
                    st.session_state.bc_text = "\n\n".join(_gen)
                    st.session_state.bc_title = _nice_title(_bt, _bs)
                    st.session_state.bc_saved_id = None  # new questions = new worksheet

            st.markdown("**Option B:** describe the questions you want, one per line")
            _briefs_text = st.text_area(
                "Descriptions (one question is written for each line)",
                key="bc_briefs", height=150,
                placeholder="Complex number addition and subtraction\n"
                            "Find real and complex roots of a cubic",
            )
            if st.button("Generate from my descriptions", key="bc_generate_briefs"):
                _briefs = [re.sub(r"^\s*\d+\s*[\.\)]\s*", "", l).strip()
                           for l in (_briefs_text or "").splitlines() if l.strip()]
                if not _briefs:
                    st.error("Type at least one description.")
                else:
                    with st.spinner(f"Writing {len(_briefs)} questions..."):
                        _gen = generate_from_descriptions(_bt, _briefs, _bd)
                    st.session_state.bc_text = "\n\n".join(_gen)
                    st.session_state.bc_title = _nice_title(_bt, _bs)
                    st.session_state.bc_saved_id = None  # new questions = new worksheet
                    if len(_gen) != len(_briefs):
                        st.warning(f"Asked for {len(_briefs)} questions but got {len(_gen)}. "
                                   "Check them below before sending.")

            st.markdown("**Then:** check and edit the questions below before sending")

            _title = st.text_input("Worksheet title", key="bc_title")
            _text = st.text_area(
                "Questions: leave a blank line between questions. Edit freely.",
                key="bc_text", height=350,
            )
            _bqs = [q.strip() for q in re.split(r"\n\s*\n", _text or "") if q.strip()]

            if _bqs:
                with st.expander(f"Preview as students will see it ({len(_bqs)} questions)"):
                    for _i, _q in enumerate(_bqs, 1):
                        st.markdown(f"**Question {_i}**")
                        st.markdown(_q)

            if st.button("Send a test email to me first", key="bc_test"):
                if not _ADMIN_NOTIFY_EMAIL:
                    st.error("ADMIN_NOTIFY_EMAIL isn't set.")
                else:
                    _ok, _bad = _send_worksheet_emails([_ADMIN_NOTIFY_EMAIL], _title or "Test worksheet")
                    if _ok:
                        st.success(f"Test sent to {_ADMIN_NOTIFY_EMAIL}")
                    else:
                        st.error("Test email failed. Check RESEND_API_KEY and WORKSHEET_FROM.")

            # Saving twice (or saving then sending) updates the same worksheet
            # instead of creating duplicates. It starts fresh after new questions are generated.
            def _bc_save():
                """Save (or update) this worksheet. Returns its id, or None on failure."""
                _row = {
                    "title": _title.strip(),
                    "topic": _bt,
                    "subtopics": resolve_subtopics(_bt, _bs),
                    "difficulty": _bd,
                    "questions": _bqs,
                }
                _sig = repr(_row)
                _id = st.session_state.get("bc_saved_id")
                try:
                    if _id and st.session_state.get("bc_saved_sig") == _sig:
                        return _id  # already saved, nothing changed
                    if _id:
                        _db.table("shared_worksheets").update(_row).eq("id", _id).execute()
                    else:
                        _id = _db.table("shared_worksheets").insert(_row).execute().data[0]["id"]
                    load_shared_worksheets.clear()  # show it to students straight away
                    load_shared_worksheet.clear()
                except Exception as e:
                    st.error(f"Couldn't save the worksheet: {e}")
                    return None
                st.session_state.bc_saved_id = _id
                st.session_state.bc_saved_sig = _sig
                return _id

            if st.session_state.get("bc_saved_id"):
                st.caption(f"This worksheet is saved as #{st.session_state.bc_saved_id}. "
                           "Saving again updates it rather than making a copy.")

            if st.button("💾 Save worksheet", key="bc_save"):
                if not _bqs or not (_title or "").strip():
                    st.error("Add a title and at least one question first.")
                else:
                    _ws_id = _bc_save()
                    if _ws_id:
                        st.success(f"Saved as worksheet #{_ws_id}. Students can see it in "
                                   "📬 Shared Worksheets. No emails were sent.")
                        st.write(f"Direct link: {_worksheet_link(_ws_id)}")

            st.markdown("---")
            _bc_levels = st.multiselect(
                "Send to which levels? (leave empty = ALL students, including "
                "any not yet tagged with a level)",
                ["LCH", "LCO", "JCH", "JCO"], key="bc_levels",
            )
            _lvl_label = ", ".join(_bc_levels) if _bc_levels else "ALL students"
            _bc_confirm = st.checkbox(
                f"I've checked the questions and want to send this to {_lvl_label}",
                key="bc_confirm",
            )
            if st.button("📧 Send worksheet", key="bc_send", type="primary"):
                if not _bqs or not (_title or "").strip():
                    st.error("Add a title and at least one question first.")
                elif not _bc_confirm:
                    st.error("Tick the confirmation box first.")
                else:
                    _ws_id = _bc_save()  # saves first if needed, so the link works
                    if _ws_id:
                        _email_worksheet_to_all(_db, _ws_id, _title.strip(),
                                                levels=_bc_levels or None)
                        st.write(f"Direct link: {_worksheet_link(_ws_id)}")

        # ---------- 7) MANAGE SHARED WORKSHEETS (share / delete) ----------
        with _tabs[6]:
            st.markdown("#### Shared worksheets")
            st.caption("Every saved worksheet is listed here, whether or not it has been emailed. Deleting a worksheet removes it from the 📬 Shared Worksheets tab, and "
                       "its email link will say it can't be found. Emails already sent can't "
                       "be recalled.")
            try:
                _all_ws = (_db.table("shared_worksheets")
                           .select("id, created_at, title, topic, difficulty, questions")
                           .order("created_at", desc=True).execute().data or [])
            except Exception as e:
                _all_ws = []
                st.error(f"Couldn't load worksheets: {e}")

            if not _all_ws:
                st.info("No worksheets saved yet.")
            for _ws in _all_ws:
                _when = str(_ws.get("created_at", ""))[:16].replace("T", " ")
                with st.expander(f"#{_ws['id']} · {_ws['title']} · {_when}"):
                    st.caption(f"{_ws['topic']} · {_ws['difficulty']} · "
                               f"{len(_ws.get('questions') or [])} questions")
                    for _i, _q in enumerate(_ws.get("questions") or [], 1):
                        st.markdown(f"**Q{_i}.** {_q}")
                    # ---- share this worksheet with one student ----
                    st.markdown("**Share this worksheet**")
                    st.caption("Link (the student logs in as normal):")
                    st.code(_worksheet_link(_ws["id"]), language=None)
                    _one = st.text_input("Email it to one student (their email gets a "
                                         "one-click login link)",
                                         key=f"ws_share_to_{_ws['id']}",
                                         placeholder="student@example.com")
                    if st.button("Send to this student", key=f"ws_share_{_ws['id']}"):
                        _addr = (_one or "").strip().lower()
                        if not _addr or "@" not in _addr:
                            st.error("Enter a valid email address.")
                        else:
                            try:
                                _has = _db.table("paid_users").select("email") \
                                          .eq("email", _addr).execute().data
                            except Exception:
                                _has = None
                            if not _has:
                                st.warning(f"{_addr} doesn't have access yet, so the link will "
                                           "take them to the payment page. Grant access in the "
                                           "🎁 Free access tab first if that's not what you want.")
                            _ok, _bad = _send_worksheet_emails([_addr], _ws["title"], _ws["id"])
                            if _ok:
                                st.success(f"Sent '{_ws['title']}' to {_addr}.")
                            else:
                                st.error("Sending failed. Check RESEND_API_KEY and WORKSHEET_FROM.")

                    # ---- email this worksheet to students (optionally by level) ----
                    st.markdown("---")
                    st.markdown("**Send to students**")
                    _ws_levels = st.multiselect(
                        "Levels (empty = all students)",
                        ["LCH", "LCO", "JCH", "JCO"], key=f"ws_lvls_{_ws['id']}",
                    )
                    _lbl = ", ".join(_ws_levels) if _ws_levels else "ALL students"
                    _all_ok = st.checkbox(f"Yes, email this worksheet to {_lbl}",
                                          key=f"ws_all_ok_{_ws['id']}")
                    if st.button("📧 Send worksheet", key=f"ws_all_{_ws['id']}"):
                        if not _all_ok:
                            st.error("Tick the confirmation box first.")
                        else:
                            _email_worksheet_to_all(_db, _ws["id"], _ws["title"],
                                                    levels=_ws_levels or None)

                    st.markdown("---")
                    _sure = st.checkbox("Yes, delete this worksheet permanently",
                                        key=f"ws_del_ok_{_ws['id']}")
                    if st.button("Delete worksheet", key=f"ws_del_{_ws['id']}"):
                        if not _sure:
                            st.error("Tick the confirmation box first.")
                        else:
                            try:
                                _db.table("shared_worksheets").delete().eq("id", _ws["id"]).execute()
                                load_shared_worksheets.clear()  # students stop seeing it at once
                                load_shared_worksheet.clear()
                                st.success(f"Deleted worksheet #{_ws['id']}.")
                                st.rerun()
                            except Exception as e:
                                st.error(f"Delete failed: {e}")