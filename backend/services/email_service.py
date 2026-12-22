import smtplib
from email.headerregistry import Address
from email.message import EmailMessage
from datetime import datetime
import html
import logging
import re
from typing import Optional
from zoneinfo import ZoneInfo

from config import settings
from utils import as_utc, is_placeholder_email, mask_email

logger = logging.getLogger(__name__)

def _header_value(value: str) -> str:
    """Strip line breaks so user data cannot add mail headers."""
    return " ".join((value or "").splitlines()).strip()


class EmailService:
    def __init__(self):
        self.server = settings.smtp_server
        self.port = settings.smtp_port
        self.username = settings.smtp_username
        self.password = settings.smtp_password
        self.from_email = settings.smtp_from_email or "noreply@manager-copilot.com"
        self.from_name = settings.smtp_from_name or "Manager Copilot"

    def send_email(
        self,
        to_email: str,
        subject: str,
        html_content: str,
        *,
        from_name: Optional[str] = None,
        reply_to: Optional[str] = None,
    ) -> bool:
        """Send an email using configured SMTP or mock if not fully configured.

        Returns True only after a successful SMTP send.
        """
        masked_email = mask_email(to_email)
        if not self.server or not self.port or not self.username or not self.password:
            logger.warning(
                "SMTP not fully configured. Mock sending email to %s (subject_len=%s, content_len=%s)",
                masked_email,
                len(subject),
                len(html_content),
            )
            return False

        msg = EmailMessage()
        msg['Subject'] = subject
        if from_name is None:
            msg['From'] = f"{self.from_name} <{self.from_email}>"
        else:
            # Not formataddr: its output is parsed again, and a name with both a
            # comma and a non-ASCII letter then splits into two broken addresses.
            msg['From'] = Address(display_name=_header_value(from_name), addr_spec=self.from_email)
        msg['To'] = to_email
        if reply_to:
            msg['Reply-To'] = _header_value(reply_to)
        msg.set_content(html_content, subtype='html')

        try:
            logger.info("Attempting to send email to %s via %s:%s", masked_email, self.server, self.port)
            # We use SMTP (with STARTTLS) or SMTP_SSL depending on port, 
            # port 465 requires SMTP_SSL
            if self.port == 465:
                with smtplib.SMTP_SSL(self.server, self.port, timeout=10) as server:
                    server.login(self.username, self.password)
                    server.send_message(msg)
            else:
                with smtplib.SMTP(self.server, self.port, timeout=10) as server:
                    server.starttls()
                    server.login(self.username, self.password)
                    server.send_message(msg)
            logger.info("Email sent successfully to %s", masked_email)
            return True
        except Exception as e:
            cleaned_email = (to_email or "").strip()
            error_msg = (
                re.sub(re.escape(cleaned_email), lambda _: masked_email, str(e), flags=re.IGNORECASE)
                if cleaned_email
                else str(e)
            )
            logger.error("Failed to send email to %s via %s:%s: %s", masked_email, self.server, self.port, error_msg)
            # Nie rzucamy błędu dalej żeby nie zablokować API, ale zalogujemy to
            return False


# Globalna instancja
email_service = EmailService()

def send_invitation_email(
    to_email: str,
    full_name: str,
    invite_token: str,
    team_name: str,
    org_name: str = "",
    language: str = "pl",
):
    """
    Send invitation email in PL or EN based on organization language setting.
    """
    if is_placeholder_email(to_email):
        logger.info("Skipping invitation email send to placeholder address: %s", mask_email(to_email))
        return

    frontend_url = getattr(settings, "frontend_url", "http://localhost:3000").rstrip("/")
    accept_link = f"{frontend_url}/join?token={invite_token}"

    org_label = org_name or team_name

    subjects = {
        "pl": f"Zaproszenie do {org_label} na TalentPilot",
        "en": f"You're invited to join {org_label} on TalentPilot",
    }

    html_bodies = {
        "pl": f"""
    <html>
        <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333; max-width: 600px; margin: 0 auto; padding: 20px;">
            <div style="text-align: center; margin-bottom: 20px;">
                <h2 style="color: #7c3aed;">TalentPilot</h2>
            </div>
            <p>Witaj, <strong>{full_name}</strong>,</p>
            <p>Zostałeś/aś zaproszony/a do zespołu <strong>{team_name}</strong> w organizacji <strong>{org_label}</strong> w aplikacji <strong>TalentPilot</strong>.</p>
            <p>Kliknij poniższy przycisk, aby aktywować konto i ustawić hasło:</p>
            <p style="text-align: center; margin: 30px 0;">
                <a href="{accept_link}" style="background-color: #7c3aed; color: white; padding: 14px 28px; text-decoration: none; border-radius: 6px; font-weight: bold; display: inline-block;">Aktywuj konto</a>
            </p>
            <p>Jeśli przycisk nie działa, skopiuj poniższy link i wklej go do przeglądarki:</p>
            <p style="word-break: break-all; color: #666; font-size: 14px;"><a href="{accept_link}">{accept_link}</a></p>
            <p style="color: #888; font-size: 13px;">Link jest ważny przez 7 dni.</p>
            <hr style="border: 0; border-top: 1px solid #eee; margin: 30px 0;" />
            <p style="font-size: 12px; color: #999; text-align: center;">Wiadomość została wygenerowana automatycznie. Prosimy na nią nie odpowiadać.</p>
        </body>
    </html>
    """,
        "en": f"""
    <html>
        <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333; max-width: 600px; margin: 0 auto; padding: 20px;">
            <div style="text-align: center; margin-bottom: 20px;">
                <h2 style="color: #7c3aed;">TalentPilot</h2>
            </div>
            <p>Hi, <strong>{full_name}</strong>,</p>
            <p>You've been invited to the team <strong>{team_name}</strong> in <strong>{org_label}</strong> on <strong>TalentPilot</strong>.</p>
            <p>Click the button below to activate your account and set your password:</p>
            <p style="text-align: center; margin: 30px 0;">
                <a href="{accept_link}" style="background-color: #7c3aed; color: white; padding: 14px 28px; text-decoration: none; border-radius: 6px; font-weight: bold; display: inline-block;">Activate account</a>
            </p>
            <p>If the button doesn't work, copy this link into your browser:</p>
            <p style="word-break: break-all; color: #666; font-size: 14px;"><a href="{accept_link}">{accept_link}</a></p>
            <p style="color: #888; font-size: 13px;">This link is valid for 7 days.</p>
            <hr style="border: 0; border-top: 1px solid #eee; margin: 30px 0;" />
            <p style="font-size: 12px; color: #999; text-align: center;">This message was generated automatically. Please do not reply.</p>
        </body>
    </html>
    """,
    }

    if language not in html_bodies:
        logger.warning("Unsupported invitation language %r, falling back to 'pl'", language)
    lang = language if language in html_bodies else "pl"
    email_service.send_email(to_email, subjects[lang], html_bodies[lang])


def send_password_reset_email(to_email: str, reset_token: str):
    """
    Wysyła maila z linkiem do zresetowania hasła.
    """
    frontend_url = getattr(settings, "frontend_url", "http://localhost:3000")
    # Clean up frontend URL just in case
    frontend_url = frontend_url.rstrip("/")
    reset_link = f"{frontend_url}/reset-password?token={reset_token}"
    
    subject = "Manager Copilot - Zresetuj swoje hasło"
    html_content = f"""
    <html>
        <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333; max-width: 600px; margin: 0 auto; padding: 20px;">
            <div style="text-align: center; margin-bottom: 20px;">
                <h2 style="color: #2563eb;">Manager Copilot</h2>
            </div>
            
            <p>Witaj,</p>
            
            <p>Otrzymaliśmy prośbę o zresetowanie hasła dla Twojego konta w aplikacji <strong>Manager Copilot</strong>.</p>
            
            <p>Jeśli to nie Ty prosiłeś o zmianę hasła, możesz bezpiecznie zignorować tę wiadomość.</p>
            
            <p style="text-align: center; margin: 30px 0;">
                <a href="{reset_link}" style="background-color: #2563eb; color: white; padding: 12px 24px; text-decoration: none; border-radius: 6px; font-weight: bold; display: inline-block;">Zresetuj hasło</a>
            </p>
            
            <p>Jeśli przycisk nie działa, skopiuj poniższy link i wklej go do przeglądarki:</p>
            <p style="word-break: break-all; color: #666; font-size: 14px;">
                <a href="{reset_link}">{reset_link}</a>
            </p>
            
            <hr style="border: 0; border-top: 1px solid #eee; margin: 30px 0;" />
            
            <p style="font-size: 12px; color: #999; text-align: center;">
                Wiadomość została wygenerowana automatycznie. Prosimy na nią nie odpowiadać.
            </p>
        </body>
    </html>
    """
    email_service.send_email(to_email, subject, html_content)


def send_team_added_email(to_email: str, full_name: str, team_name: str, org_name: str):
    """
    Wysyła email z informacją o dodaniu użytkownika do nowego zespołu.
    """
    frontend_url = getattr(settings, "frontend_url", "http://localhost:3000").rstrip("/")
    teams_link = f"{frontend_url}/dashboard/teams"

    subject = f"Zostałeś dodany do zespołu {team_name}"
    html_content = f"""
    <html>
        <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333; max-width: 600px; margin: 0 auto; padding: 20px;">
            <div style="text-align: center; margin-bottom: 20px;">
                <h2 style="color: #7c3aed;">TalentPilot</h2>
            </div>

            <p>Witaj, <strong>{full_name}</strong>,</p>

            <p>Zostałeś/aś dodany/a do zespołu <strong>{team_name}</strong> w organizacji <strong>{org_name}</strong> w aplikacji <strong>TalentPilot</strong>.</p>

            <p>Możesz teraz przeglądać profil swojego zespołu i współpracować z innymi członkami.</p>

            <p style="text-align: center; margin: 30px 0;">
                <a href="{teams_link}" style="background-color: #7c3aed; color: white; padding: 14px 28px; text-decoration: none; border-radius: 6px; font-weight: bold; display: inline-block;">Przejdź do zespołów</a>
            </p>

            <hr style="border: 0; border-top: 1px solid #eee; margin: 30px 0;" />

            <p style="font-size: 12px; color: #999; text-align: center;">
                Wiadomość została wygenerowana automatycznie. Prosimy na nią nie odpowiadać.
            </p>
        </body>
    </html>
    """
    email_service.send_email(to_email, subject, html_content)


_MONTHS = {
    "pl": (
        "stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca",
        "lipca", "sierpnia", "września", "października", "listopada", "grudnia",
    ),
    "en": (
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ),
}

_SESSION_PREP_COPY = {
    "pl": {
        "subject": "Przygotowanie do sesji: {date}",
        "from_name": "{coach} przez TalentPilot",
        "greeting": "Cześć {name},",
        "intro": "{date} o {time} spotykamy się na sesji. Na tej stronie zobaczysz, "
                 "jak to przebiega, i sprawdzisz lub dodasz swój raport.",
        "button": "Otwórz moje przygotowanie",
        "steps_title": "Co cię czeka",
        "steps": (
            "Badanie CliftonStrengths, jeśli jeszcze go nie masz za sobą. "
            "Zarezerwuj 45 minut spokojnego czasu.",
            "Raport i twoje Top 5.",
            "Rozmowa z coachem o tym, co z tego wynika.",
        ),
        "footer": "Link jest osobisty, więc nie przekazuj go dalej. Nie musisz zakładać "
                  "hasła. Udział jest dobrowolny.",
    },
    "en": {
        "subject": "Preparing for your session: {date}",
        "from_name": "{coach} via TalentPilot",
        "greeting": "Hi {name},",
        "intro": "We are meeting for our session on {date} at {time}. On this page you "
                 "will see how it works and check or add your report.",
        "button": "Open my preparation",
        "steps_title": "What happens next",
        "steps": (
            "The CliftonStrengths assessment, if you have not taken it yet. "
            "Set aside 45 quiet minutes.",
            "Your report and your Top 5.",
            "A conversation with your coach about what follows from it.",
        ),
        "footer": "This link is personal, so please do not forward it. You do not need "
                  "to create a password. Taking part is voluntary.",
    },
}


def send_session_prep_email(
    *,
    to_email: str,
    participant_name: str,
    coach_name: str,
    coach_email: Optional[str],
    session_at: datetime,
    timezone_name: str,
    message: Optional[str],
    link: str,
    language: str = "pl",
) -> bool:
    """Send the preparation invite. Returns True only if the mail went out."""
    to_email = _header_value(to_email)
    if is_placeholder_email(to_email):
        logger.info("Skipping session prep email to placeholder address: %s", mask_email(to_email))
        return False

    lang = language if language in _SESSION_PREP_COPY else "pl"
    copy = _SESSION_PREP_COPY[lang]
    local = as_utc(session_at).astimezone(ZoneInfo(timezone_name))
    date = f"{local.day} {_MONTHS[lang][local.month - 1]} {local.year}"
    time = f"{local.hour:02d}:{local.minute:02d}"

    coach_name = _header_value(coach_name)
    first_name = (participant_name or "").split()
    greeting = copy["greeting"].format(name=html.escape(first_name[0] if first_name else ""))
    message_html = ""
    if message:
        message_html = f"<p><em>{'<br>'.join(html.escape(message).splitlines())}</em></p>"
    steps_html = "".join(f"<li>{step}</li>" for step in copy["steps"])
    safe_link = html.escape(link)

    html_content = f"""
    <html>
        <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333; max-width: 600px; margin: 0 auto; padding: 20px;">
            <p>{greeting}</p>
            <p>{copy["intro"].format(date=date, time=time)}</p>
            {message_html}
            <p style="text-align: center; margin: 30px 0;">
                <a href="{safe_link}" style="background-color: #7c3aed; color: white; padding: 14px 28px; text-decoration: none; border-radius: 6px; font-weight: bold; display: inline-block;">{copy["button"]}</a>
            </p>
            <p><strong>{copy["steps_title"]}</strong></p>
            <ol>{steps_html}</ol>
            <p>{copy["footer"]}</p>
            <p>{html.escape(coach_name)}</p>
        </body>
    </html>
    """

    reply_to = None
    if coach_email and not is_placeholder_email(coach_email):
        reply_to = coach_email
    return email_service.send_email(
        to_email,
        copy["subject"].format(date=date),
        html_content,
        from_name=copy["from_name"].format(coach=coach_name),
        reply_to=reply_to,
    )
