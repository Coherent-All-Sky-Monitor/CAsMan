"""Who is making a change.

Every scan (connect / disconnect event) and every part note records the
person who made it, in ``assembly.scanned_by`` and ``part_notes.author``.

CAsMan has no user accounts. On the server it sits behind Cloudflare
Access, which has already signed the person in and tells the application
who they are on every request: in the ``Cf-Access-Authenticated-User-Email``
header, or inside the ``Cf-Access-Jwt-Assertion`` token. CAsMan reads that.
From the command line it uses the operating-system user name.

The name stored is short: the part of the email before the ``@`` unless
``config.yaml`` maps the email to a name::

    users:
      someone@example.org: Someone

Database snapshots are published on GitHub, so full email addresses are
deliberately not stored.

The name for the work in progress is held here and picked up by the
functions that write to the database, so they do not each need a "who"
argument.
"""

import base64
import contextvars
import json
from typing import Mapping, Optional

from casman.config import get_config

_actor: contextvars.ContextVar = contextvars.ContextVar("casman_actor", default=None)

EMAIL_HEADER = "Cf-Access-Authenticated-User-Email"
JWT_HEADER = "Cf-Access-Jwt-Assertion"


def set_actor(name: Optional[str]) -> None:
    """Set who is making changes from here on (None for unknown)."""
    _actor.set((name or "").strip() or None)


def get_actor() -> Optional[str]:
    """Who is making changes now, or None if not known."""
    return _actor.get()


def display_name(email: Optional[str]) -> Optional[str]:
    """Short name stored for an email address (config ``users``, else the part before '@')."""
    email = (email or "").strip()
    if not email:
        return None
    names = get_config("users", None) or {}
    for known, name in names.items():
        if str(known).strip().lower() == email.lower():
            return str(name).strip() or None
    return email.split("@", 1)[0] or None


def _email_from_token(token: str) -> Optional[str]:
    """The email claim of a Cloudflare Access token.

    The signature is not checked here: the application is only reachable
    through the Cloudflare tunnel, which adds the token itself.
    """
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
        email = claims.get("email")
        return str(email) if email else None
    except (IndexError, ValueError, TypeError, AttributeError):
        return None


def actor_from_headers(headers: Mapping[str, str]) -> Optional[str]:
    """The signed-in person's short name from a web request's headers, or None."""
    email = headers.get(EMAIL_HEADER)
    if not email and headers.get(JWT_HEADER):
        email = _email_from_token(headers.get(JWT_HEADER))
    return display_name(email)


def command_line_actor() -> Optional[str]:
    """Name recorded for changes made from the command line: ``cli:<os user>``."""
    try:
        import getpass

        return f"cli:{getpass.getuser()}"
    except Exception:
        return "cli"


__all__ = [
    "set_actor",
    "get_actor",
    "display_name",
    "actor_from_headers",
    "command_line_actor",
]
