"""Notification dispatcher (Home Assistant Push, HA Email service, or direct SMTP)."""

from __future__ import annotations

from email.message import EmailMessage
import logging
import smtplib
import ssl
from typing import Any

from homeassistant.core import HomeAssistant

from .const import (
    CONF_EMAIL_DELIVERY_METHOD,
    CONF_EMAIL_RECIPIENTS,
    CONF_EMAIL_SETTINGS,
    CONF_HA_EMAIL_SERVICE,
    CONF_NOTIFICATION_MODE,
    CONF_PUSH_TARGETS,
    CONF_SMTP_HOST,
    CONF_SMTP_PASSWORD,
    CONF_SMTP_PORT,
    CONF_SMTP_SECURITY,
    CONF_SMTP_SENDER,
    CONF_SMTP_USERNAME,
    DEFAULT_SMTP_PORT,
    EMAIL_METHOD_HA_SERVICE,
    EMAIL_METHOD_SMTP,
    EVENT_NEW_MATCH,
    NOTIFICATION_MODE_BOTH,
    NOTIFICATION_MODE_EMAIL,
    NOTIFICATION_MODE_PUSH,
    SMTP_SECURITY_SSL,
    SMTP_SECURITY_STARTTLS,
)
from .matcher import ParsedMatch, format_email_notification, format_push_notification

_LOGGER = logging.getLogger(__name__)


def _split_notify_service(service_id: str) -> tuple[str, str]:
    cleaned = service_id.strip()
    if "." in cleaned:
        domain, service = cleaned.split(".", 1)
        return domain, service
    return "notify", cleaned


def _send_smtp_sync(
    *,
    host: str,
    port: int,
    security: str,
    username: str,
    password: str,
    sender: str,
    recipients: list[str],
    subject: str,
    plain_body: str,
    html_body: str,
) -> None:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg.set_content(plain_body)
    msg.add_alternative(html_body, subtype="html")

    if security == SMTP_SECURITY_SSL:
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL(host, port, timeout=20, context=context) as server:
            if username:
                server.login(username, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=20) as server:
            if security == SMTP_SECURITY_STARTTLS:
                context = ssl.create_default_context()
                server.starttls(context=context)
            if username:
                server.login(username, password)
            server.send_message(msg)


async def async_dispatch_notifications(
    hass: HomeAssistant,
    settings: dict[str, Any],
    matches: list[ParsedMatch],
    *,
    is_test: bool = False,
) -> None:
    """Send Push and/or Email notifications for newly discovered matches."""
    if not matches:
        return

    mode = str(settings.get(CONF_NOTIFICATION_MODE, NOTIFICATION_MODE_PUSH))

    if not is_test:
        for match in matches:
            hass.bus.async_fire(EVENT_NEW_MATCH, match.to_attribute_dict())

    if mode in (NOTIFICATION_MODE_PUSH, NOTIFICATION_MODE_BOTH):
        await _async_send_push(hass, settings, matches, is_test=is_test)

    if mode in (NOTIFICATION_MODE_EMAIL, NOTIFICATION_MODE_BOTH):
        await _async_send_email(hass, settings, matches, is_test=is_test)


async def _async_send_push(
    hass: HomeAssistant,
    settings: dict[str, Any],
    matches: list[ParsedMatch],
    *,
    is_test: bool,
) -> None:
    targets = settings.get(CONF_PUSH_TARGETS) or []
    if not targets:
        _LOGGER.warning("Push-Benachrichtigung aktiviert, aber kein Ziel konfiguriert.")
        return

    for match in matches:
        title, message = format_push_notification(match)
        if is_test:
            title = f"[TEST] {title}"
        data_payload = {
            "url": match.join_url,
            "clickAction": match.join_url,
            "tag": f"padelradar_match_{match.match_id}",
            "actions": [
                {
                    "action": "URI",
                    "title": "Match öffnen",
                    "uri": match.join_url,
                }
            ],
        }
        for target in targets:
            domain, service = _split_notify_service(str(target))
            if not hass.services.has_service(domain, service):
                _LOGGER.warning("Notify-Dienst %s.%s nicht gefunden.", domain, service)
                continue
            try:
                await hass.services.async_call(
                    domain,
                    service,
                    {
                        "title": title,
                        "message": message,
                        "data": data_payload,
                    },
                    blocking=True,
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.error(
                    "Fehler beim Senden der Push-Nachricht an %s.%s: %s",
                    domain,
                    service,
                    err,
                )


async def _async_send_email(
    hass: HomeAssistant,
    settings: dict[str, Any],
    matches: list[ParsedMatch],
    *,
    is_test: bool,
) -> None:
    email_cfg = settings.get(CONF_EMAIL_SETTINGS) or {}
    method = str(
        email_cfg.get(CONF_EMAIL_DELIVERY_METHOD)
        or settings.get(CONF_EMAIL_DELIVERY_METHOD)
        or EMAIL_METHOD_SMTP
    )

    subject, plain_body, html_body = format_email_notification(matches, is_test=is_test)

    if method == EMAIL_METHOD_HA_SERVICE:
        service_id = str(
            email_cfg.get(CONF_HA_EMAIL_SERVICE)
            or settings.get(CONF_HA_EMAIL_SERVICE)
            or ""
        ).strip()
        if not service_id:
            _LOGGER.warning("E-Mail über HA-Dienst gewählt, aber kein Dienst angegeben.")
            return
        domain, service = _split_notify_service(service_id)
        if not hass.services.has_service(domain, service):
            _LOGGER.warning("E-Mail-Dienst %s.%s nicht gefunden.", domain, service)
            return
        recipients_raw = str(
            email_cfg.get(CONF_EMAIL_RECIPIENTS)
            or settings.get(CONF_EMAIL_RECIPIENTS)
            or ""
        )
        recipients = [r.strip() for r in recipients_raw.split(",") if r.strip()]
        payload: dict[str, Any] = {
            "title": subject,
            "message": plain_body,
            "data": {"html": html_body},
        }
        if recipients:
            payload["target"] = recipients
        try:
            await hass.services.async_call(domain, service, payload, blocking=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.error(
                "Fehler beim Senden der E-Mail über %s.%s: %s", domain, service, err
            )
        return

    host = str(
        email_cfg.get(CONF_SMTP_HOST) or settings.get(CONF_SMTP_HOST) or ""
    ).strip()
    recipients_raw = str(
        email_cfg.get(CONF_EMAIL_RECIPIENTS)
        or settings.get(CONF_EMAIL_RECIPIENTS)
        or ""
    )
    recipients = [r.strip() for r in recipients_raw.split(",") if r.strip()]
    if not host or not recipients:
        _LOGGER.warning(
            "SMTP-E-Mail-Versand aktiviert, aber SMTP-Host oder Empfänger fehlt."
        )
        return

    port = int(
        email_cfg.get(CONF_SMTP_PORT)
        or settings.get(CONF_SMTP_PORT)
        or DEFAULT_SMTP_PORT
    )
    security = str(
        email_cfg.get(CONF_SMTP_SECURITY)
        or settings.get(CONF_SMTP_SECURITY)
        or SMTP_SECURITY_STARTTLS
    )
    username = str(
        email_cfg.get(CONF_SMTP_USERNAME) or settings.get(CONF_SMTP_USERNAME) or ""
    ).strip()
    password = str(
        email_cfg.get(CONF_SMTP_PASSWORD) or settings.get(CONF_SMTP_PASSWORD) or ""
    )
    sender = (
        str(
            email_cfg.get(CONF_SMTP_SENDER) or settings.get(CONF_SMTP_SENDER) or ""
        ).strip()
        or username
        or "padelradar@homeassistant.local"
    )

    try:
        await hass.async_add_executor_job(
            lambda: _send_smtp_sync(
                host=host,
                port=port,
                security=security,
                username=username,
                password=password,
                sender=sender,
                recipients=recipients,
                subject=subject,
                plain_body=plain_body,
                html_body=html_body,
            )
        )
    except Exception as err:  # noqa: BLE001
        _LOGGER.error("Fehler beim direkten SMTP-E-Mail-Versand: %s", err)
