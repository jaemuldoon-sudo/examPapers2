"""Emails the site owner when a teacher downloads a PDF.

Uses Resend's HTTPS API (Railway's Hobby plan blocks normal SMTP email).
Set these in Railway -> Variables:
    RESEND_API_KEY   your Resend API key (starts with re_)
    NOTIFY_EMAIL     the address that gets the alerts (your Resend sign-up email)
If either is missing, nothing is sent and the download still works.
"""
import json
import os
import threading
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

# Resend's built-in test sender: can only send to your own Resend account email.
FROM = os.environ.get("NOTIFY_FROM", "Ag Science site <onboarding@resend.dev>")


def _send(subject, text):
    key = os.environ.get("RESEND_API_KEY")
    to = os.environ.get("NOTIFY_EMAIL")
    if not key or not to:
        return
    try:
        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=json.dumps({"from": FROM, "to": [to], "subject": subject, "text": text}).encode(),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                     "User-Agent": "ag-science-site"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=10).close()
    except Exception as e:  # noqa: BLE001 - never break the page over an alert
        print(f"[notify] email failed: {e}")


def notify_download(kind, topic, title):
    """Called by st.download_button(on_click=...). Sends in the background so the page never waits."""
    when = datetime.now(ZoneInfo("Europe/Dublin")).strftime("%a %d %b %Y, %H:%M")
    subject = f"📥 Ag Science PDF downloaded: {kind}"
    text = (
        f"Someone just downloaded a PDF from the Ag Science teacher page.\n\n"
        f"Type:  {kind}\n"
        f"Topic: {topic}\n"
        f"Title: {title}\n"
        f"Time:  {when}\n"
    )
    threading.Thread(target=_send, args=(subject, text), daemon=True).start()