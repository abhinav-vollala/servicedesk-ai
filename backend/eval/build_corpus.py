"""Build the PDF documents of the evaluation corpus.

The PDFs are committed to the repository, so you only need to run this if you edit the text below:
    python -m eval.build_corpus

Each entry is a list of pages. The pages are exactly what `dataset.json` refers to when it names
an expected page number, so keep the two in sync.
"""
from pathlib import Path

from fpdf import FPDF

CORPUS = Path(__file__).parent / "corpus"

PDF_DOCUMENTS: dict[str, list[str]] = {
    "vpn_troubleshooting_guide.pdf": [
        # page 1
        "The Acme VPN uses the GlobalConnect client, version 5.2. You must be enrolled in multi-factor "
        "authentication before you can connect. The VPN is available 24 hours a day. Corporate laptops "
        "connect to the gateway vpn.acme-corp.example.\n\n"
        "Supported platforms are Windows 10 and 11, and macOS 13 and later. Linux and mobile devices are "
        "not supported.",
        # page 2
        "If the VPN disconnects or drops every few minutes, first check your Wi-Fi signal strength. Then "
        "follow these steps:\n"
        "1. Close GlobalConnect completely from the system tray.\n"
        "2. Switch from Wi-Fi to a wired connection if possible.\n"
        "3. Disable any third-party VPN or firewall software.\n"
        "4. Reconnect and note the error code if the problem returns.\n\n"
        "A VPN session times out after 12 hours of use, and you must sign in again.",
        # page 3
        "Error 691 means your username or password was rejected. Reset your password at the self-service "
        "portal and try again. Error 800 means the gateway could not be reached. Check your internet "
        "connection and make sure no firewall blocks port 443. Error 812 means your MFA code expired. Open "
        "the Authenticator app and enter a fresh code.\n\n"
        "To reinstall the client, uninstall GlobalConnect from Apps and Features, restart your computer, and "
        "download the latest installer from the Software Portal. Reinstalling fixes most profile "
        "corruption problems.",
    ],
    "outlook_and_email_guide.pdf": [
        # page 1
        "Every employee has a 50 GB mailbox. Attachments larger than 25 MB are blocked, so share large files "
        "with a OneDrive link instead. A mailbox that reaches 100 percent of its quota stops receiving new "
        "mail. Empty the Deleted Items folder and use Online Archive to free space.",
        # page 2
        "If Outlook repeatedly asks for your password, close Outlook, open Credential Manager in Windows, "
        "remove every entry that begins with MicrosoftOffice16, and start Outlook again. If Outlook is stuck "
        "on Trying to connect, check that Work Offline is not enabled on the Send/Receive tab.\n\n"
        "To recover a deleted email, open the Deleted Items folder. Items that were removed from Deleted "
        "Items can be recovered for 14 days by choosing Recover Deleted Items.",
        # page 3
        "To use a shared mailbox, request access through the Access Portal. The mailbox appears in Outlook "
        "within 60 minutes of approval.\n\n"
        "Report suspicious emails with the Report Phishing button on the Outlook ribbon. Never click links in "
        "unexpected emails that ask for your password. To set an out of office message, choose File and then "
        "Automatic Replies.",
    ],
    "software_and_licensing_policy.pdf": [
        # page 1
        "Approved software is listed in the Software Portal and can be installed without a ticket. Examples "
        "include Adobe Acrobat Reader, Zoom, Slack and 7-Zip.\n\n"
        "Software that is not in the portal needs a request with a business justification and manager "
        "approval. The security review takes up to 5 business days. Local administrator rights are not "
        "granted to standard users. Developers can request temporary admin rights for 8 hours through the "
        "Privileged Access form.",
        # page 2
        "Each employee gets one Microsoft 365 license covering Word, Excel, PowerPoint, Teams and OneDrive. "
        "If an Office application shows Unlicensed Product, sign out and sign back in with your Acme email "
        "address. Licenses are reclaimed after 90 days of inactivity.\n\n"
        "Windows updates install automatically on the second Tuesday of each month and may need a restart. "
        "You can postpone updates for at most 7 days.",
    ],
}


def build() -> None:
    CORPUS.mkdir(parents=True, exist_ok=True)
    for filename, pages in PDF_DOCUMENTS.items():
        pdf = FPDF()
        pdf.set_auto_page_break(auto=False)
        pdf.set_creator("ServiceDesk AI evaluation corpus")
        for page_text in pages:
            pdf.add_page()
            pdf.set_font("Helvetica", size=11)
            pdf.set_margins(20, 20, 20)
            pdf.set_y(20)
            for paragraph in page_text.split("\n\n"):
                pdf.multi_cell(0, 6, paragraph)
                pdf.ln(4)
        pdf.output(str(CORPUS / filename))
        print(f"wrote {filename} ({len(pages)} pages)")


if __name__ == "__main__":
    build()
