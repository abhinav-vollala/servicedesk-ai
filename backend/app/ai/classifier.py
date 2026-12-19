"""Rule-based ticket classification (category and priority).

This is the deterministic half of the hybrid design from Phase 1. It needs no model and no
credentials, it is fast, and every decision can be explained by listing the phrases that matched.
In Phase 6/7 an LLM can refine the result; these rules remain the fallback and the baseline the
evaluation compares against.
"""
import re
from dataclasses import dataclass, field

from app.enums import Category, Priority

# (phrase, weight). Phrases match on word boundaries. Weight 3 = strongly indicative, 1 = weak hint.
CATEGORY_RULES: dict[Category, list[tuple[str, int]]] = {
    Category.network: [
        ("vpn", 3), ("wifi", 3), ("wi-fi", 3), ("wireless", 2), ("internet", 2), ("network", 2),
        ("ethernet", 3), ("dns", 3), ("ip address", 3), ("router", 2), ("firewall", 2), ("proxy", 2),
        ("bandwidth", 2), ("latency", 2), ("packet loss", 3), ("lan", 2), ("remote access", 2),
        ("cannot connect", 1), ("can't connect", 1), ("connection drops", 2), ("slow connection", 2),
        ("no connection", 1), ("disconnects", 1), ("disconnecting", 1),
    ],
    Category.hardware: [
        ("laptop", 2), ("monitor", 3), ("keyboard", 3), ("mouse", 3), ("printer", 3), ("charger", 3),
        ("battery", 3), ("screen", 2), ("docking station", 3), ("dock", 1), ("headset", 3), ("webcam", 3),
        ("usb", 2), ("hard drive", 3), ("ssd", 3), ("fan", 1), ("overheating", 3), ("won't turn on", 3),
        ("wont turn on", 3), ("will not turn on", 3), ("projector", 3), ("scanner", 3), ("speaker", 2),
        ("microphone", 3), ("cable", 2), ("toner", 3), ("paper jam", 3), ("touchpad", 3), ("trackpad", 3),
    ],
    Category.software: [
        ("install", 3), ("installation", 3), ("software", 3), ("application", 2), ("app", 1), ("excel", 3),
        ("word", 1), ("powerpoint", 3), ("teams", 2), ("zoom", 3), ("license", 3), ("licence", 3),
        ("update", 2), ("upgrade", 2), ("crash", 3), ("crashes", 3), ("crashing", 3), ("freezes", 3),
        ("freezing", 3), ("adobe", 3), ("browser", 2), ("chrome", 3), ("firefox", 3), ("plugin", 2),
        ("error message", 2), ("not responding", 3), ("slack", 3), ("visual studio", 3), ("sharepoint", 2),
    ],
    Category.account_access: [
        ("password", 3), ("login", 3), ("log in", 3), ("sign in", 3), ("signin", 3), ("locked out", 3),
        ("account locked", 3), ("account is locked", 3), ("mfa", 3), ("2fa", 3), ("authenticator", 3),
        ("permission", 3), ("permissions", 3), ("access denied", 3), ("unlock", 3), ("credentials", 3),
        ("sso", 3), ("single sign-on", 3), ("access to", 2), ("can't access", 2), ("cannot access", 2),
        ("unable to access", 2), ("new starter", 2), ("onboarding", 2), ("verification code", 3),
    ],
    Category.email: [
        ("email", 3), ("e-mail", 3), ("emails", 3), ("outlook", 4), ("inbox", 3), ("mailbox", 4),
        ("spam", 3), ("phishing", 3), ("calendar invite", 3), ("attachment", 2), ("shared mailbox", 4),
        ("distribution list", 3), ("smtp", 3), ("imap", 3), ("send and receive", 3), ("out of office", 3),
        ("auto-reply", 3), ("meeting invite", 2),
    ],
}

CATEGORY_TIE_ORDER = [Category.email, Category.account_access, Category.network, Category.hardware, Category.software]

PRIORITY_RULES: list[tuple[Priority, list[str]]] = [
    (Priority.critical, [
        "everyone", "all users", "whole team", "entire team", "whole office", "entire office", "whole department",
        "all staff", "company-wide", "server down", "servers are down", "outage", "production", "data loss",
        "lost all", "ransomware", "breach", "hacked", "compromised", "security incident", "cannot reach the crm",
        "nobody can", "no one can",
    ]),
    (Priority.high, [
        "urgent", "urgently", "asap", "deadline", "locked out", "cannot work", "can't work", "unable to work",
        "blocked", "blocking", "right now", "client meeting", "customer", "presentation", "payroll",
        "can't log in", "cannot log in", "unable to log in", "need it today", "emergency",
    ]),
    (Priority.low, [
        "how do i", "how can i", "when possible", "no rush", "not urgent", "whenever", "nice to have",
        "minor", "cosmetic", "would like", "could i get", "can i get", "request for", "please install",
        "feature request", "question about", "just wondering",
    ]),
]


@dataclass
class Classification:
    category: Category
    category_confidence: float  # 0..1, how dominant the winning category was
    priority: Priority
    category_matches: list[str] = field(default_factory=list)
    priority_matches: list[str] = field(default_factory=list)


def _contains(text: str, phrase: str) -> bool:
    pattern = r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])"
    return re.search(pattern, text) is not None


def classify(text: str) -> Classification:
    lowered = text.lower().replace("’", "'")

    scores: dict[Category, int] = {}
    matches: dict[Category, list[str]] = {}
    for category, rules in CATEGORY_RULES.items():
        for phrase, weight in rules:
            if _contains(lowered, phrase):
                scores[category] = scores.get(category, 0) + weight
                matches.setdefault(category, []).append(phrase)

    if scores:
        best = max(scores.values())
        winners = [c for c in CATEGORY_TIE_ORDER if scores.get(c) == best]
        category = winners[0]
        confidence = round(best / sum(scores.values()), 2)
    else:
        category, confidence = Category.other, 0.0

    priority = Priority.medium
    priority_matches: list[str] = []
    for level, phrases in PRIORITY_RULES:
        hits = [p for p in phrases if _contains(lowered, p)]
        if hits:
            priority, priority_matches = level, hits
            break

    return Classification(
        category=category,
        category_confidence=confidence,
        priority=priority,
        category_matches=matches.get(category, []),
        priority_matches=priority_matches,
    )
