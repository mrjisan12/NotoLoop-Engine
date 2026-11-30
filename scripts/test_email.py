"""Send a quick test email using the configured SMTP settings in .env."""

import argparse
import asyncio

from app.core.config import settings
from app.services.email import SMTPEmailSender


async def send_test_email(to_email: str) -> None:
    if not settings.EMAIL_ENABLED:
        raise RuntimeError("EMAIL_ENABLED is false in .env. Set EMAIL_ENABLED=true first.")
    sender = SMTPEmailSender()
    await sender.send(
        to_email=to_email,
        subject="NotoLoop SMTP Test Email",
        text_body="Your NotoLoop Engine Google SMTP configuration is working!",
        html_body="<p>Your <strong>NotoLoop Engine</strong> Google SMTP configuration is working!</p>",
    )
    print(f"Test email sent successfully to {to_email} via {settings.SMTP_HOST}:{settings.SMTP_PORT}.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Test NotoLoop SMTP email delivery")
    parser.add_argument("to_email", help="Recipient email address")
    args = parser.parse_args()
    asyncio.run(send_test_email(args.to_email))


if __name__ == "__main__":
    main()
