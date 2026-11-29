"""Attachment approval applies to the bytes placed in the MIME message."""

from __future__ import annotations

import email
import email.policy
import hashlib
import smtplib
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.adapters.smtp_mailer import GmailSmtpTransport, MailTransportError, build_email_message
from app.domain.models import (
    AttachmentMatch,
    FileType,
    GmailSettings,
    MailPlan,
    MatchStatus,
    ScannedFile,
    SendErrorKind,
)

APPROVED_PAYLOAD = b"PK\x03\x04approved-vendor-sheet"
REPLACEMENT_PAYLOAD = b"PK\x03\x04unapproved-other-vendor-sheet"
MESSAGE_ID = "<attachment-safety@example.com>"
APP_PASSWORD = "abcdefghijklmnop"


@pytest.fixture
def attachment(tmp_path: Path) -> tuple[Path, MailPlan]:
    file_path = tmp_path / "Bang phi ACE.xlsx"
    file_path.write_bytes(APPROVED_PAYLOAD)
    scanned = ScannedFile(
        file_path,
        file_path.name,
        ".xlsx",
        len(APPROVED_PAYLOAD),
        hashlib.sha256(APPROVED_PAYLOAD).hexdigest().upper(),
    )
    plan = MailPlan(
        1,
        "ACE",
        True,
        ["recipient@example.com"],
        [],
        "Fee report",
        "Please check the attached fee report.",
        attachments=[AttachmentMatch(FileType.EXCEL, file_path.name, MatchStatus.EXACT, file=scanned)],
    )
    return file_path, plan


def test_unapproved_bytes_replacing_file_at_payload_read_are_rejected(
    attachment: tuple[Path, MailPlan], monkeypatch: pytest.MonkeyPatch
) -> None:
    file_path, plan = attachment
    read_bytes = Path.read_bytes

    def replace_before_read(path: Path) -> bytes:
        if path == file_path:
            path.write_bytes(REPLACEMENT_PAYLOAD)
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", replace_before_read)

    with pytest.raises(MailTransportError) as exc_info:
        build_email_message(GmailSettings(sender="sender@example.com"), plan, MESSAGE_ID)

    assert exc_info.value.kind == SendErrorKind.ATTACHMENT_CHANGED


def test_approved_snapshot_is_attached_when_file_changes_after_payload_read(
    attachment: tuple[Path, MailPlan], monkeypatch: pytest.MonkeyPatch
) -> None:
    file_path, plan = attachment
    read_bytes = Path.read_bytes

    def replace_after_read(path: Path) -> bytes:
        payload = read_bytes(path)
        if path == file_path:
            path.write_bytes(REPLACEMENT_PAYLOAD)
        return payload

    monkeypatch.setattr(Path, "read_bytes", replace_after_read)

    message = build_email_message(GmailSettings(sender="sender@example.com"), plan, MESSAGE_ID)

    parsed = email.message_from_bytes(message.as_bytes(), policy=email.policy.default)
    parts = list(parsed.iter_attachments())
    assert len(parts) == 1
    assert parts[0].get_payload(decode=True) == APPROVED_PAYLOAD
    assert read_bytes(file_path) == REPLACEMENT_PAYLOAD


def test_disabled_toctou_verification_attaches_current_payload(
    attachment: tuple[Path, MailPlan],
) -> None:
    file_path, plan = attachment
    file_path.write_bytes(REPLACEMENT_PAYLOAD)

    message = build_email_message(
        GmailSettings(sender="sender@example.com"), plan, MESSAGE_ID, verify_toctou=False
    )

    parsed = email.message_from_bytes(message.as_bytes(), policy=email.policy.default)
    parts = list(parsed.iter_attachments())
    assert len(parts) == 1
    assert parts[0].get_payload(decode=True) == REPLACEMENT_PAYLOAD


def test_attachment_without_pinned_hash_attaches_current_payload(
    attachment: tuple[Path, MailPlan],
) -> None:
    file_path, plan = attachment
    scanned = plan.attachments[0].file
    assert scanned is not None
    plan.attachments[0].file = replace(scanned, sha256="")
    file_path.write_bytes(REPLACEMENT_PAYLOAD)

    message = build_email_message(GmailSettings(sender="sender@example.com"), plan, MESSAGE_ID)

    parsed = email.message_from_bytes(message.as_bytes(), policy=email.policy.default)
    parts = list(parsed.iter_attachments())
    assert len(parts) == 1
    assert parts[0].get_payload(decode=True) == REPLACEMENT_PAYLOAD


@pytest.mark.parametrize("missing_match", [False, True], ids=["deleted-file", "missing-match"])
def test_missing_attachment_reports_io_error(
    attachment: tuple[Path, MailPlan], missing_match: bool
) -> None:
    file_path, plan = attachment
    if missing_match:
        plan.attachments[0].file = None
    else:
        file_path.unlink()

    with pytest.raises(MailTransportError) as exc_info:
        build_email_message(GmailSettings(sender="sender@example.com"), plan, MESSAGE_ID)

    assert exc_info.value.kind == SendErrorKind.ATTACHMENT_IO


def test_file_deleted_at_payload_read_reports_io_error(
    attachment: tuple[Path, MailPlan], monkeypatch: pytest.MonkeyPatch
) -> None:
    file_path, plan = attachment
    read_bytes = Path.read_bytes

    def delete_before_read(path: Path) -> bytes:
        if path == file_path:
            path.unlink()
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", delete_before_read)

    with pytest.raises(MailTransportError) as exc_info:
        build_email_message(GmailSettings(sender="sender@example.com"), plan, MESSAGE_ID)

    assert exc_info.value.kind == SendErrorKind.ATTACHMENT_IO
    assert isinstance(exc_info.value.__cause__, FileNotFoundError)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows mandatory file locking")
def test_locked_attachment_reports_io_error(attachment: tuple[Path, MailPlan]) -> None:
    import msvcrt

    file_path, plan = attachment
    with file_path.open("r+b") as locked_file:
        msvcrt.locking(locked_file.fileno(), msvcrt.LK_NBLCK, len(APPROVED_PAYLOAD))
        try:
            with pytest.raises(MailTransportError) as exc_info:
                build_email_message(GmailSettings(sender="sender@example.com"), plan, MESSAGE_ID)
        finally:
            locked_file.seek(0)
            msvcrt.locking(locked_file.fileno(), msvcrt.LK_UNLCK, len(APPROVED_PAYLOAD))

    assert exc_info.value.kind == SendErrorKind.ATTACHMENT_IO
    assert isinstance(exc_info.value.__cause__, PermissionError)


@pytest.mark.parametrize(
    "send_error",
    [
        smtplib.SMTPServerDisconnected(f"Connection lost: {APP_PASSWORD}"),
        TimeoutError(f"Response timed out: {APP_PASSWORD}"),
        ConnectionResetError(f"Connection reset: {APP_PASSWORD}"),
        OSError(f"Socket failed: {APP_PASSWORD}"),
    ],
    ids=["disconnect", "timeout", "connection-reset", "socket-error"],
)
def test_network_failure_during_submission_requires_delivery_reconciliation(
    attachment: tuple[Path, MailPlan], send_error: Exception
) -> None:
    _, plan = attachment
    server = MagicMock(spec=smtplib.SMTP)
    server.noop.return_value = (250, b"OK")
    server.send_message.side_effect = send_error

    with patch("smtplib.SMTP_SSL", return_value=server):
        with pytest.raises(MailTransportError) as exc_info:
            with GmailSmtpTransport().open_session(
                GmailSettings(sender="sender@example.com"), APP_PASSWORD
            ) as session:
                session.send(plan, MESSAGE_ID)

    assert exc_info.value.kind.value == "delivery_uncertain"
    message = str(exc_info.value).lower()
    assert "chưa xác định" in message
    assert "đối soát" in message
    assert "không tự gửi lại" in message
    assert APP_PASSWORD not in message


@pytest.mark.parametrize(
    ("send_error", "expected_kind"),
    [
        (smtplib.SMTPDataError(451, b"Try again later"), SendErrorKind.TRANSIENT_NETWORK),
        (smtplib.SMTPAuthenticationError(535, b"Bad credentials"), SendErrorKind.AUTH),
        (
            smtplib.SMTPRecipientsRefused({"recipient@example.com": (550, b"User unknown")}),
            SendErrorKind.RECIPIENT_REFUSED,
        ),
        (smtplib.SMTPException("Known SMTP failure"), SendErrorKind.TRANSIENT_NETWORK),
    ],
    ids=["data-rejected", "authentication-rejected", "recipients-rejected", "smtp-error"],
)
def test_explicit_smtp_failures_keep_existing_classification(
    attachment: tuple[Path, MailPlan], send_error: Exception, expected_kind: SendErrorKind
) -> None:
    _, plan = attachment
    server = MagicMock(spec=smtplib.SMTP)
    server.noop.return_value = (250, b"OK")
    server.send_message.side_effect = send_error

    with patch("smtplib.SMTP_SSL", return_value=server):
        with pytest.raises(MailTransportError) as exc_info:
            with GmailSmtpTransport().open_session(
                GmailSettings(sender="sender@example.com"), APP_PASSWORD
            ) as session:
                session.send(plan, MESSAGE_ID)

    assert exc_info.value.kind == expected_kind


@pytest.mark.parametrize("reconnect", [False, True], ids=["initial-connect", "noop-reconnect"])
def test_connection_failure_before_submission_remains_transient(
    attachment: tuple[Path, MailPlan], reconnect: bool
) -> None:
    _, plan = attachment
    server = MagicMock(spec=smtplib.SMTP)
    server.noop.side_effect = smtplib.SMTPServerDisconnected("Connection expired")
    connection_error = ConnectionError("Connection unavailable")
    ssl_effect = [server, connection_error] if reconnect else [connection_error]

    with (
        patch("smtplib.SMTP_SSL", side_effect=ssl_effect),
        patch("smtplib.SMTP", side_effect=TimeoutError("Connection timed out")),
    ):
        with pytest.raises(MailTransportError) as exc_info:
            with GmailSmtpTransport().open_session(
                GmailSettings(sender="sender@example.com"), APP_PASSWORD
            ) as session:
                session.send(plan, MESSAGE_ID)

    assert exc_info.value.kind == SendErrorKind.TRANSIENT_NETWORK


@pytest.mark.parametrize(
    ("recipients", "cc"),
    [
        ([], ["cc-only@example.com"]),
        (["to-only@example.com"], []),
        (["to@example.com"], ["cc@example.com"]),
    ],
    ids=["cc-only", "to-only", "to-and-cc"],
)
def test_real_smtp_envelope_contains_only_planned_recipients(
    attachment: tuple[Path, MailPlan], recipients: list[str], cc: list[str]
) -> None:
    _, plan = attachment
    plan.recipients = recipients
    plan.cc = cc
    server = smtplib.SMTP()
    server.helo_resp = b"Ready"
    envelope_recipients: list[str] = []
    submitted_messages: list[bytes] = []
    reply = (250, b"OK")

    def receive_command(command: str, arguments: str = "") -> None:
        nonlocal reply
        reply = (250, b"OK")
        if command.lower() == "rcpt":
            address = arguments.partition(":")[2].strip().strip("<>")
            envelope_recipients.append(address)
            if not address:
                reply = (501, b"Empty recipient is invalid")

    def accept_data(payload: bytes) -> tuple[int, bytes]:
        submitted_messages.append(payload)
        return 250, b"Accepted"

    with (
        patch("smtplib.SMTP_SSL", return_value=server),
        patch.object(server, "login", return_value=(235, b"Authenticated")),
        patch.object(server, "putcmd", side_effect=receive_command),
        patch.object(server, "getreply", side_effect=lambda: reply),
        patch.object(server, "data", side_effect=accept_data),
    ):
        with GmailSmtpTransport().open_session(
            GmailSettings(sender="sender@example.com"), APP_PASSWORD
        ) as session:
            result = session.send(plan, MESSAGE_ID)

    assert result.ok, result
    assert result.error_kind == SendErrorKind.NONE
    assert result.accepted_recipients == tuple(recipients + cc)
    assert result.refused_recipients == ()
    assert envelope_recipients == recipients + cc
    assert len(submitted_messages) == 1
    parsed = email.message_from_bytes(submitted_messages[0], policy=email.policy.default)
    parts = list(parsed.iter_attachments())
    assert len(parts) == 1
    assert parts[0].get_payload(decode=True) == APPROVED_PAYLOAD
