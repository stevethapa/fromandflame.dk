"""
notifier.py - send messages to you by Telegram and/or e-mail.

Set up in .env (either or both; if none are set, messages are only printed
and saved in reports/):
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
  SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, ALERT_EMAIL_TO
"""
import os
import smtplib
from datetime import datetime
from email.message import EmailMessage

import requests

import config


def send(subject: str, text: str):
    print(f"\n=== {subject} ===\n{text}\n")
    os.makedirs(config.REPORT_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    with open(os.path.join(config.REPORT_DIR, f"{stamp}.txt"), "w", encoding="utf-8") as f:
        f.write(f"{subject}\n\n{text}\n")

    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if token and chat:
        try:
            requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json={"chat_id": chat, "text": f"{subject}\n\n{text}"[:4000]}, timeout=15)
        except Exception as e:
            print(f"Telegram failed: {e}")

    host, to = os.getenv("SMTP_HOST"), os.getenv("ALERT_EMAIL_TO")
    if host and to:
        try:
            msg = EmailMessage()
            msg["Subject"], msg["From"], msg["To"] = subject, os.getenv("SMTP_USER"), to
            msg.set_content(text)
            with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=20) as s:
                s.starttls()
                s.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD"))
                s.send_message(msg)
        except Exception as e:
            print(f"E-mail failed: {e}")
