"""Regression checks at the real SQLite/dispatcher/worker boundary; SMTP stays fake."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from app.adapters.sqlite_store import SqliteAppStore
from app.application.app_service import AppService
from app.application.batch_runner import BatchRunner
from app.application.dispatch_service import DispatchService
from app.domain.models import (
    GmailSettings,
    MailPlan,
    ScannedFile,
    SendErrorKind,
    SendKind,
    SendResult,
    Supplier,
)
from app.ui.bridge import UiBridge
from tests.conftest import FakeClock, FakeMailTransport, FakeSecretStore, InMemoryFileScanner


def _workspace(tmp_path: Path, transport: FakeMailTransport):
    store = SqliteAppStore(tmp_path / "delivery.db", seed_defaults=False)
    if not store.load_config().suppliers:
        store.save_settings(GmailSettings(sender="sender@example.com", pacing_seconds=0, max_retries=0))
        store.upsert_supplier(Supplier(None, "ACE", ["accepted@example.com", "refused@example.com"]))
    secrets = FakeSecretStore()
    secrets.save_password("sender@example.com", "abcd1234efgh5678")
    scanned = ScannedFile(tmp_path / "Report 09.2026 ACE.xlsx", "Report 09.2026 ACE.xlsx", ".xlsx", 100, "a" * 64)
    scanner = InMemoryFileScanner([scanned])
    dispatch = DispatchService(store, store, secrets, scanner, transport)
    dispatch.load_from_paths([scanned.path], auto_detect=True)
    runner = BatchRunner(transport, store, FakeClock())
    bridge = UiBridge(AppService(store, store, secrets, transport), dispatch, runner, secrets)
    return store, dispatch, runner, bridge


def _finish(runner: BatchRunner) -> None:
    assert runner._worker is not None
    runner._worker.join(timeout=5)
    assert not runner._worker.is_alive()


def _rejected(plan: MailPlan, message_id: str, attempt: int) -> SendResult:
    return SendResult(plan.supplier, False, "Recipient rejected", SendErrorKind.RECIPIENT_REFUSED, message_id=message_id)


def test_retry_does_not_send_cached_plan_in_another_period(tmp_path: Path) -> None:
    transport = FakeMailTransport(send_handler=_rejected)
    store, dispatch, runner, bridge = _workspace(tmp_path, transport)
    supplier_id = store.load_config().suppliers[0].id
    assert bridge.start_batch_send([supplier_id])["ok"]
    _finish(runner)
    dispatch.set_period_and_kind(10, 2026, "Tạm tính")
    transport.send_handler = None
    assert bridge.retry_failed_batch()["ok"] is False
    assert len(transport.sent_log) == 1
    assert store.query_history(month=10, year=2026) == []


def test_retry_revalidates_supplier_configuration(tmp_path: Path) -> None:
    transport = FakeMailTransport(send_handler=_rejected)
    store, dispatch, runner, bridge = _workspace(tmp_path, transport)
    supplier = store.load_config().suppliers[0]
    assert bridge.start_batch_send([supplier.id])["ok"]
    _finish(runner)
    store.set_supplier_enabled(supplier.id, False)
    assert bridge.retry_failed_batch()["ok"] is False
    assert len(transport.sent_log) == 1


def test_retry_uses_current_source_and_recipients(tmp_path: Path) -> None:
    transport = FakeMailTransport(send_handler=_rejected)
    store, dispatch, runner, bridge = _workspace(tmp_path, transport)
    supplier = store.load_config().suppliers[0]
    assert bridge.start_batch_send([supplier.id])["ok"]
    _finish(runner)
    supplier.recipients = ["corrected@example.com"]
    store.upsert_supplier(supplier)
    transport.send_handler = None
    assert bridge.retry_failed_batch()["ok"]
    _finish(runner)
    assert transport.sent_log[-1][0].recipients == ["corrected@example.com"]


@pytest.mark.parametrize("cc_only", [False, True])
@pytest.mark.parametrize("normal_send", [False, True], ids=["retry", "normal-send"])
def test_partial_retry_excludes_accepted_to_and_cc_after_restart(
    tmp_path: Path, cc_only: bool, normal_send: bool
) -> None:
    def partial(plan: MailPlan, message_id: str, attempt: int) -> SendResult:
        accepted = ("ACCEPTED@example.com", "cc-ok@example.com")
        if cc_only:
            accepted += ("refused@example.com",)
        return SendResult(
            plan.supplier, False, "Partial", SendErrorKind.PARTIAL_REFUSED,
            refused_recipients=("cc-fail@example.com",) if cc_only else ("refused@example.com", "cc-fail@example.com"),
            accepted_recipients=accepted, message_id=message_id,
        )

    transport = FakeMailTransport(send_handler=partial)
    store, dispatch, runner, bridge = _workspace(tmp_path, transport)
    settings = store.load_config().settings
    settings.cc = ["cc-ok@example.com", "cc-fail@example.com"]
    store.save_settings(settings)
    dispatch.refresh_workspace()
    assert bridge.start_batch_send([store.load_config().suppliers[0].id])["ok"]
    _finish(runner)

    retry_transport = FakeMailTransport()
    reopened_store, _, retry_runner, retry_bridge = _workspace(tmp_path, retry_transport)
    if normal_send:
        assert retry_bridge.start_batch_send([reopened_store.load_config().suppliers[0].id])["ok"]
    else:
        assert retry_bridge.retry_failed_batch()["ok"]
    _finish(retry_runner)
    retry_plan = retry_transport.sent_log[0][0]
    assert retry_plan.recipients == ([] if cc_only else ["refused@example.com"])
    assert retry_plan.cc == ["cc-fail@example.com"]


def test_repeated_partial_retries_accumulate_accepted_recipients(tmp_path: Path) -> None:
    def partial(plan: MailPlan, message_id: str, attempt: int) -> SendResult:
        return SendResult(
            plan.supplier, False, "Partial", SendErrorKind.PARTIAL_REFUSED,
            accepted_recipients=(plan.recipients[0],), refused_recipients=tuple(plan.recipients[1:]), message_id=message_id,
        )

    transport = FakeMailTransport(send_handler=partial)
    store, dispatch, runner, bridge = _workspace(tmp_path, transport)
    supplier = store.load_config().suppliers[0]
    supplier.recipients = ["one@example.com", "two@example.com", "three@example.com"]
    store.upsert_supplier(supplier)
    dispatch.refresh_workspace()
    assert bridge.start_batch_send([supplier.id])["ok"]
    _finish(runner)
    assert bridge.retry_failed_batch()["ok"]
    _finish(runner)
    transport.send_handler = None
    assert bridge.retry_failed_batch()["ok"]
    _finish(runner)
    assert [p.recipients for p, _ in transport.sent_log] == [
        ["one@example.com", "two@example.com", "three@example.com"],
        ["two@example.com", "three@example.com"],
        ["three@example.com"],
    ]
    assert bridge.retry_failed_batch()["ok"] is False
    assert bridge.start_batch_send([supplier.id])["ok"] is False


@pytest.mark.parametrize("month", [8, 9])
def test_supplier_rename_cannot_bypass_unresolved_delivery(tmp_path: Path, month: int) -> None:
    transport = FakeMailTransport()
    store, dispatch, _, _ = _workspace(tmp_path, transport)
    plan = dispatch.current_plans[0]
    assert store.record(
        plan, SendResult("ACE", False, "Unknown", SendErrorKind.DELIVERY_UNCERTAIN, message_id="<pending@example.com>"),
        month, 2026, SendKind.DRAFT.value,
    )
    app = AppService(store, store, FakeSecretStore(), transport)
    response = app.upsert_supplier(
        supplier_id=plan.supplier_id, name="ACE Logistics", recipients_raw=plan.recipients, aliases_raw=["ACE"],
    )
    assert response["ok"] is False
    assert "đối soát" in response["message"].lower()
    assert store.load_config().suppliers[0].name == "ACE"
    dispatch.refresh_workspace()
    if month == 9:
        assert not dispatch.current_plans[0].sendable


def test_unresolved_delivery_still_allows_contact_corrections(tmp_path: Path) -> None:
    transport = FakeMailTransport()
    store, dispatch, _, _ = _workspace(tmp_path, transport)
    plan = dispatch.current_plans[0]
    assert store.record(
        plan, SendResult("ACE", False, "Unknown", SendErrorKind.DELIVERY_UNCERTAIN, message_id="<pending@example.com>"),
        9, 2026, SendKind.DRAFT.value,
    )
    app = AppService(store, store, FakeSecretStore(), transport)
    assert app.upsert_supplier(
        supplier_id=plan.supplier_id, name="ace", recipients_raw=["corrected@example.com"], note="Contact corrected",
    )["ok"]
    dispatch.refresh_workspace()
    assert not dispatch.current_plans[0].sendable


def test_history_write_failure_prevents_smtp_and_stops_batch(tmp_path: Path) -> None:
    transport = FakeMailTransport()
    store, _, runner, _ = _workspace(tmp_path, transport)
    with closing(sqlite3.connect(store.db_path)) as conn, conn:
        conn.execute("CREATE TRIGGER fail_insert BEFORE INSERT ON send_history BEGIN SELECT RAISE(ABORT, 'disk write failed'); END")
    summary = runner.run_sync(
        settings=store.load_config().settings, app_password="abcd1234efgh5678",
        plans=[MailPlan(1, "ACE", True, ["ace@example.com"], [], "Report", "Body")],
        month=9, year=2026, kind=SendKind.DRAFT,
    )
    assert transport.sent_log == []
    assert summary.ok_count == 0
    assert summary.fail_count == 1
    assert summary.results[0].error_kind.value == "history_write"
    assert summary.failed_plans == []


def test_failed_result_commit_keeps_unresolved_intent_after_restart(tmp_path: Path) -> None:
    transport = FakeMailTransport()
    store, dispatch, runner, bridge = _workspace(tmp_path, transport)
    with closing(sqlite3.connect(store.db_path)) as conn, conn:
        conn.execute("CREATE TRIGGER fail_update BEFORE UPDATE ON send_history BEGIN SELECT RAISE(ABORT, 'disk write failed'); END")
    supplier_id = store.load_config().suppliers[0].id
    assert bridge.start_batch_send([supplier_id])["ok"]
    _finish(runner)
    assert len(transport.sent_log) == 1
    assert runner.last_summary.ok_count == 0
    assert runner.last_summary.fail_count == 1

    retry_transport = FakeMailTransport()
    reopened_store, reopened_dispatch, _, reopened_bridge = _workspace(tmp_path, retry_transport)
    assert len(reopened_store.query_history()) == 1
    assert reopened_dispatch.current_plans[0].sendable is False
    assert reopened_bridge.retry_failed_batch()["ok"] is False
    assert reopened_bridge.start_batch_send([supplier_id])["ok"] is False
    assert retry_transport.sent_log == []


def test_durable_intent_exists_before_smtp(tmp_path: Path) -> None:
    statuses = []

    def accepted(plan: MailPlan, message_id: str, attempt: int) -> SendResult:
        statuses.extend(row.status for row in store.query_history())
        return SendResult(plan.supplier, True, "250 OK", message_id=message_id)

    transport = FakeMailTransport(send_handler=accepted)
    store, dispatch, runner, bridge = _workspace(tmp_path, transport)
    assert bridge.start_batch_send([store.load_config().suppliers[0].id])["ok"]
    _finish(runner)
    assert statuses == ["Chưa xác định"]
    assert len(store.query_history()) == 1
    assert store.query_history()[0].status == "Thành công"


@pytest.mark.parametrize("ok", [False, True], ids=["pending", "accepted"])
def test_cc_only_attempt_keeps_intended_recipients_in_history(tmp_path: Path, ok: bool) -> None:
    store = SqliteAppStore(tmp_path / "cc-history.db", seed_defaults=False)
    plan = MailPlan(1, "ACE", True, [], ["cc@example.com"], "Report", "Body")
    result = SendResult(
        "ACE", ok, "250 OK" if ok else "Unknown",
        SendErrorKind.NONE if ok else SendErrorKind.DELIVERY_UNCERTAIN, message_id="<cc-only@example.com>",
    )
    assert store.record(plan, result, 9, 2026, SendKind.DRAFT.value)
    assert store.query_history()[0].recipients == "cc@example.com"


def test_intent_migration_preserves_existing_history(tmp_path: Path) -> None:
    db = tmp_path / "legacy.db"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.executescript("""
            CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
            INSERT INTO schema_migrations VALUES (1, '2026-11-21');
            CREATE TABLE send_history (
                id INTEGER PRIMARY KEY, batch_id TEXT NOT NULL, sent_at TEXT NOT NULL,
                month INTEGER NOT NULL, year INTEGER NOT NULL, kind TEXT NOT NULL,
                supplier TEXT NOT NULL, norm_supplier TEXT NOT NULL, recipients TEXT NOT NULL,
                subject TEXT NOT NULL, attachments TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL
            );
            INSERT INTO send_history VALUES (1, 'old', '2026-11-21', 9, 2026, 'Tạm tính',
                'ACE', 'ace', 'old@example.com', 'Original report', 'old.xlsx', 'Thành công', '250 OK');
        """)
    store = SqliteAppStore(db, seed_defaults=False)
    assert store.query_history()[0].subject == "Original report"
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] >= 2


def test_legacy_partial_outcome_requires_reconciliation(tmp_path: Path) -> None:
    store = SqliteAppStore(tmp_path / "legacy-partial.db", seed_defaults=False)
    with closing(sqlite3.connect(store.db_path)) as conn, conn:
        conn.execute("DELETE FROM schema_migrations WHERE version = 2")
        conn.execute("DROP INDEX idx_history_message")
        for name in ("message_id", "error_kind", "accepted_recipients_json", "refused_recipients_json"):
            conn.execute(f"ALTER TABLE send_history DROP COLUMN {name}")
        conn.execute(
            "INSERT INTO send_history (sent_at, month, year, kind, supplier, norm_supplier, recipients, "
            "subject, attachments, status, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("2026-11-21", 9, 2026, "Tạm tính", "ACE", "ace", "a@example.com; b@example.com", "Report", "a.xlsx", "Lỗi",
             "Gửi được 1 phần (1/2). Gmail từ chối: b@example.com"),
        )
    reopened = SqliteAppStore(store.db_path, seed_defaults=False)
    assert reopened.unresolved_supplier_norms(9, 2026, "Tạm tính") == {"ace"}


def test_interrupted_v2_migration_rolls_back_and_can_restart(tmp_path: Path) -> None:
    db = tmp_path / "interrupted-migration.db"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.executescript("""
            CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
            INSERT INTO schema_migrations VALUES (1, '2026-11-21');
            CREATE TABLE send_history (
                id INTEGER PRIMARY KEY, batch_id TEXT NOT NULL, sent_at TEXT NOT NULL,
                month INTEGER NOT NULL, year INTEGER NOT NULL, kind TEXT NOT NULL,
                supplier TEXT NOT NULL, norm_supplier TEXT NOT NULL, recipients TEXT NOT NULL,
                subject TEXT NOT NULL, attachments TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL
            );
            INSERT INTO send_history VALUES (1, 'old', '2026-11-21', 9, 2026, 'Tạm tính',
                'ACE', 'ace', 'old@example.com', 'Original report', 'old.xlsx', 'Lỗi',
                'Gửi được 1 phần (1/2). Gmail từ chối: old@example.com');
            CREATE TRIGGER interrupt_migration BEFORE INSERT ON schema_migrations WHEN NEW.version = 2
                BEGIN SELECT RAISE(ABORT, 'migration interrupted'); END;
        """)
    with pytest.raises(sqlite3.IntegrityError, match="migration interrupted"):
        SqliteAppStore(db, seed_defaults=False)
    with closing(sqlite3.connect(db)) as conn, conn:
        assert conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 1
        assert "message_id" not in {row[1] for row in conn.execute("PRAGMA table_info(send_history)")}
        assert conn.execute("SELECT status FROM send_history").fetchone()[0] == "Lỗi"
        conn.execute("DROP TRIGGER interrupt_migration")
    reopened = SqliteAppStore(db, seed_defaults=False)
    assert reopened.query_history()[0].subject == "Original report"
    assert reopened.query_history()[0].status == "Chưa xác định"
