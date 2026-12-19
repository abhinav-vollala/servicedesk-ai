"""Remove personal information from text before it is shown to someone who may not own it.

Used for "similar resolved tickets": an agent may see how a *similar* problem was fixed, but must
never learn who reported it. Redaction is applied on the SERVER, to the response, so no client can
bypass it. It is deliberately aggressive: a missed name is worse than an over-redacted word.

What it removes: email addresses, phone numbers, IP addresses, URLs with embedded credentials,
long digit runs (card, account or employee numbers), "password is ..." style secrets, and the
names of the people on the platform (full names, first names, and email local parts).
It cannot recognise a name of someone who is not a user (e.g. "my manager Dave"). That limit is
documented in docs/AGENT_ASSIST.md.
"""
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.textutil import STOPWORDS
from app.models import User

EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
URL_WITH_CREDENTIALS = re.compile(r"\b[a-z][a-z0-9+.\-]*://[^\s/@:]+:[^\s/@]+@\S+", re.IGNORECASE)
IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
# Groups of 2-4 digits joined by ONE space, dot or hyphen, with an optional "+cc" prefix and "(area)" part.
# Deliberately narrow: slashes and colons never join groups, so dates and times are not swallowed.
PHONE = re.compile(
    r"(?<![\w.])(?:\+\d{1,3}[\s.\-]?)?(?:\(\d{2,4}\)[\s.\-]?)?\d{2,4}(?:[\s.\-]\d{2,4}){1,4}(?![\w])"
)
MIN_PHONE_DIGITS = 7  # "10-15 minutes" has 4 digits: not a phone number
DOTTED_PHONE = re.compile(r"^\d{3}\.\d{3}\.\d{4}$")  # 555.123.4567 is a phone number, not a version
YEAR_RANGE = re.compile(r"^\d{4}\s*-\s*\d{4}$")
LONG_DIGITS = re.compile(r"\b\d{6,}\b")
SECRET_PHRASE = re.compile(
    r"\b(password|passwd|pwd|passcode|pin|token|secret|api[ _-]?key)\b(\s*(?:is|was|=|:)\s*)(\S+)", re.IGNORECASE
)
# Minimum length so that very short first names ("Al") do not shred ordinary words.
MIN_NAME_LENGTH = 3
# Parts of a display name that are job titles, roles or ordinary words, not personal names. Seeded and
# real accounts often have names like "Priya Employee" or "Asha Admin"; redacting "employee" everywhere
# would destroy ordinary text ("the employee called"). The FULL display name, the email address and the
# email local part are still always redacted, and so is every part that is not on this list.
NON_NAME_WORDS = frozenset({
    "employee", "employees", "agent", "agents", "admin", "administrator", "administrators", "support",
    "service", "desk", "helpdesk", "user", "users", "manager", "team", "staff", "engineer", "analyst",
    "technician", "operator", "department", "sales", "finance", "intern", "contractor", "guest", "test", "demo",
})
ISO_OR_SLASH_DATE = re.compile(r"^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}$|^\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}$")
DOTTED_VERSION = re.compile(r"^\d+(?:\.\d+){2,}$")

PLACEHOLDER = {
    "email": "[email removed]",
    "phone": "[phone removed]",
    "ip": "[ip removed]",
    "name": "[name removed]",
    "secret": "[secret removed]",
    "number": "[number removed]",
    "url": "[link removed]",
}


def _is_common_word(part: str) -> bool:
    lowered = part.lower()
    return lowered in NON_NAME_WORDS or lowered in STOPWORDS


def _phone_or_keep(match: re.Match) -> str:
    """Dates ("2026-12-19") and dotted versions ("10.0.19045.1234") look like phone numbers; keep them."""
    text = match.group(0).strip()
    digits = sum(ch.isdigit() for ch in text)
    if DOTTED_PHONE.match(text):
        return PLACEHOLDER["phone"]
    if digits < MIN_PHONE_DIGITS or ISO_OR_SLASH_DATE.match(text) or DOTTED_VERSION.match(text) or YEAR_RANGE.match(text):
        return match.group(0)
    return PLACEHOLDER["phone"]


def known_names(db: Session) -> list[str]:
    """Every full name, first name and email local part on the platform, longest first."""
    names: set[str] = set()
    for full_name, email in db.execute(select(User.full_name, User.email)):
        parts = re.split(r"\s+", full_name.strip())
        names.add(full_name.strip())
        names.update(p for p in parts if len(p) >= MIN_NAME_LENGTH and not _is_common_word(p))
        local = email.split("@")[0]
        # The address itself is always redacted by the EMAIL pattern; the bare local part is added only when
        # it is not an ordinary word ("the@..." must not make us delete every "the").
        if len(local) >= MIN_NAME_LENGTH and not _is_common_word(local):
            names.add(local)
    return sorted((n for n in names if len(n) >= MIN_NAME_LENGTH), key=len, reverse=True)


def redact(text: str | None, names: list[str] | None = None) -> str:
    if not text:
        return ""
    out = URL_WITH_CREDENTIALS.sub(PLACEHOLDER["url"], text)
    out = EMAIL.sub(PLACEHOLDER["email"], out)
    out = SECRET_PHRASE.sub(lambda m: f"{m.group(1)}{m.group(2)}{PLACEHOLDER['secret']}", out)
    out = IPV4.sub(PLACEHOLDER["ip"], out)
    out = PHONE.sub(_phone_or_keep, out)
    out = LONG_DIGITS.sub(PLACEHOLDER["number"], out)
    for name in names or []:
        out = re.sub(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", PLACEHOLDER["name"], out, flags=re.IGNORECASE)
    return out
