
import json
import logging
import os
from email.utils import getaddresses, parseaddr
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.core.mail.backends.base import BaseEmailBackend


logger = logging.getLogger(__name__)


class BrevoEmailBackend(BaseEmailBackend):
    """
    Django email backend using Brevo's transactional HTTPS API.

    Supports plain-text and HTML emails, To, Cc, Bcc,
    Reply-To, and Django's send_mail() interface.
    """

    API_URL = "https://api.brevo.com/v3/smtp/email"

    def __init__(self, fail_silently=False, timeout=20, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.timeout = float(timeout)
        self.api_key = os.environ.get("BREVO_API_KEY", "").strip()

        if not self.api_key:
            raise ValueError("BREVO_API_KEY is not configured.")

    @staticmethod
    def _addresses(values):
        result = []

        for name, email in getaddresses(values or []):
            if email:
                item = {"email": email}
                if name:
                    item["name"] = name
                result.append(item)

        return result

    def _send_one(self, message):
        if message.attachments:
            raise ValueError(
                "Brevo backend does not support attachments yet."
            )

        sender_name, sender_email = parseaddr(message.from_email or "")

        if not sender_email:
            raise ValueError("A valid sender email is required.")

        recipients = self._addresses(message.to)

        if not recipients:
            return False

        payload = {
            "sender": {"email": sender_email},
            "to": recipients,
            "subject": message.subject,
            "textContent": message.body or " ",
        }

        if sender_name:
            payload["sender"]["name"] = sender_name

        if message.cc:
            payload["cc"] = self._addresses(message.cc)

        if message.bcc:
            payload["bcc"] = self._addresses(message.bcc)

        if message.reply_to:
            payload["replyTo"] = self._addresses(message.reply_to)[0]

        for alternative in getattr(message, "alternatives", []):
            content = getattr(alternative, "content", alternative[0])
            mimetype = getattr(alternative, "mimetype", alternative[1])

            if mimetype == "text/html":
                payload["htmlContent"] = content
                break

        request = Request(
            self.API_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "api-key": self.api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )

        try:
            with urlopen(request, timeout=self.timeout) as response:
                if response.status not in (200, 201, 202):
                    raise RuntimeError(
                        f"Brevo returned HTTP {response.status}."
                    )

            return True

        except HTTPError as exc:
            logger.error(
                "Brevo email API rejected a request: HTTP %s",
                exc.code,
            )
            raise RuntimeError(
                f"Brevo email API failed: HTTP {exc.code}"
            ) from exc

        except URLError as exc:
            logger.error("Brevo email API connection failed.")
            raise RuntimeError(
                "Brevo email API connection failed."
            ) from exc

    def send_messages(self, email_messages):
        if not email_messages:
            return 0

        sent = 0

        for message in email_messages:
            try:
                if self._send_one(message):
                    sent += 1
            except Exception:
                if not self.fail_silently:
                    raise

        return sent
