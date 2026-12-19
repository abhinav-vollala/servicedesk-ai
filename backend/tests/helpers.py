"""Helpers shared by the AI tests: build small PDFs and TXT files in memory."""
from fpdf import FPDF


def make_pdf(pages: list[str]) -> bytes:
    pdf = FPDF()
    pdf.set_font("Helvetica", size=11)
    for text in pages:
        pdf.add_page()
        pdf.multi_cell(0, 6, text)
    return bytes(pdf.output())


VPN_PAGES = [
    "The Acme VPN uses the GlobalConnect client. You must enrol in multi-factor authentication before you can connect.",
    "If the VPN disconnects or drops every few minutes, first check your Wi-Fi signal strength. "
    "Then close GlobalConnect completely and reconnect using a wired connection.",
    "Error 691 means your username or password was rejected. Reset your password at the self-service portal.",
]
PASSWORD_TXT = (
    "# Password reset\n"
    "You can reset a forgotten password at the self-service portal. Passwords must be at least 12 characters long.\n\n"
    "# Account lockout\n"
    "An account is locked for 15 minutes after 5 failed sign-in attempts. Contact the service desk to unlock it sooner.\n"
).encode()
STAFF_TXT = (
    "# On-call escalation\n"
    "For a Critical outage, page the on-call engineer on 555-0142 within 15 minutes and open a major incident bridge.\n"
).encode()
