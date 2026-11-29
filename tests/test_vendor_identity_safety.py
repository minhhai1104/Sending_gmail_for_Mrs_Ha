"""Vendor identities must remain unambiguous across names and aliases."""

from __future__ import annotations

import unicodedata
from pathlib import Path

import pytest

from app.adapters.sqlite_store import SqliteAppStore
from app.application.app_service import AppService
from app.domain.matching import match_files_for_suppliers
from app.domain.models import (
    DEFAULT_EXCEL_TEMPLATE,
    DEFAULT_PDF_TEMPLATE,
    MatchStatus,
    ScannedFile,
    SendKind,
    Supplier,
)
from tests.conftest import FakeMailTransport, FakeSecretStore


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "left_name,left_aliases,right_name,right_aliases,filename",
    [
        ("ACE", ["COMMON"], "AHC", ["common"], "Report 09.2026 COMMON.xlsx"),
        ("COMMON", [], "AHC", ["common"], "Report 09.2026 COMMON.xlsx"),
        ("Common", [], " common ", [], "Report 09.2026 COMMON.xlsx"),
        (
            "ACE",
            ["Hòa Phát"],
            "AHC",
            [unicodedata.normalize("NFD", " HÒA   PHÁT ")],
            "Report 09.2026 Hòa Phát.xlsx",
        ),
        (
            "COMMON",
            [],
            "AHC",
            ["common"],
            "Bảng phí kiểm tra, phân loại hàng hóa 09.2026 COMMON.xlsx",
        ),
    ],
)
def test_shared_vendor_identity_blocks_every_owner_in_either_order(
    tmp_path: Path,
    reverse: bool,
    left_name: str,
    left_aliases: list[str],
    right_name: str,
    right_aliases: list[str],
    filename: str,
) -> None:
    suppliers = [
        Supplier(1, left_name, ["left@example.com"], aliases=left_aliases),
        Supplier(2, right_name, ["right@example.com"], aliases=right_aliases),
    ]
    if reverse:
        suppliers.reverse()
    file = ScannedFile(tmp_path / filename, filename, ".xlsx", 2048, "shared-file")

    matches, discovered = match_files_for_suppliers(
        suppliers, [file], 9, 2026, SendKind.DRAFT, DEFAULT_EXCEL_TEMPLATE, DEFAULT_PDF_TEMPLATE
    )

    for attachments in matches.values():
        assert attachments[0].status == MatchStatus.CONFLICT
        assert attachments[0].is_ready is False
        assert attachments[0].candidates == [file]
    assert discovered == []


def test_shared_alias_blocks_all_three_owners_for_excel_and_pdf(tmp_path: Path) -> None:
    suppliers = [
        Supplier(idx, name, [f"vendor{idx}@example.com"], aliases=["COMMON", " common "])
        for idx, name in enumerate(["ACE", "AHC", "Mansa"], start=1)
    ]
    files = [
        ScannedFile(tmp_path / name, name, ext, 2048, f"hash{ext}")
        for name, ext in [("Report 09.2026 COMMON.xlsx", ".xlsx"), ("PO COMMON 09.2026.pdf", ".pdf")]
    ]

    matches, discovered = match_files_for_suppliers(
        suppliers, files, 9, 2026, SendKind.FINAL, DEFAULT_EXCEL_TEMPLATE, DEFAULT_PDF_TEMPLATE
    )

    assert len(matches) == 3
    for attachments in matches.values():
        assert [attachment.status for attachment in attachments] == [MatchStatus.CONFLICT] * 2
    assert discovered == []


@pytest.mark.parametrize("reverse", [False, True])
def test_longer_vendor_term_still_wins_over_shared_shorter_terms(tmp_path: Path, reverse: bool) -> None:
    suppliers = [
        Supplier(1, "T&T", ["short@example.com"], aliases=["t&t"]),
        Supplier(2, "T&T Logistics", ["long@example.com"]),
        Supplier(3, "AHC", ["ahc@example.com"], aliases=["T&T"]),
    ]
    if reverse:
        suppliers.reverse()
    filename = "Report 09.2026 T&T Logistics.xlsx"
    file = ScannedFile(tmp_path / filename, filename, ".xlsx", 2048, "longer-vendor")

    matches, _ = match_files_for_suppliers(
        suppliers, [file], 9, 2026, SendKind.DRAFT, DEFAULT_EXCEL_TEMPLATE, DEFAULT_PDF_TEMPLATE
    )

    for idx, supplier in enumerate(suppliers):
        expected = MatchStatus.AUTO_MATCHED if supplier.id == 2 else MatchStatus.MISSING
        assert matches[idx][0].status == expected


def test_duplicate_terms_within_one_vendor_remain_auto_matched(tmp_path: Path) -> None:
    supplier = Supplier(1, "ACE", ["ace@example.com"], aliases=["ace", " ACE ", ""])
    filename = "Report 09.2026 ACE.xlsx"
    file = ScannedFile(tmp_path / filename, filename, ".xlsx", 2048, "one-vendor")

    matches, _ = match_files_for_suppliers(
        [supplier], [file], 9, 2026, SendKind.DRAFT, DEFAULT_EXCEL_TEMPLATE, DEFAULT_PDF_TEMPLATE
    )

    assert matches[0][0].status == MatchStatus.AUTO_MATCHED


@pytest.fixture
def identity_store(tmp_path: Path) -> SqliteAppStore:
    return SqliteAppStore(db_path=tmp_path / "identities.db", seed_defaults=False)


@pytest.fixture
def identity_service(identity_store: SqliteAppStore, fake_secrets: FakeSecretStore) -> AppService:
    return AppService(identity_store, identity_store, fake_secrets, FakeMailTransport())


@pytest.mark.parametrize("updating", [False, True])
@pytest.mark.parametrize("other_enabled", [False, True])
@pytest.mark.parametrize(
    "name,aliases",
    [
        (unicodedata.normalize("NFD", " HÒA   PHÁT "), []),
        (" hp ", []),
        ("New Vendor", [unicodedata.normalize("NFD", " HÒA   PHÁT ")]),
        ("New Vendor", [" hp "]),
    ],
)
def test_supplier_save_rejects_cross_vendor_name_and_alias_collisions(
    identity_store: SqliteAppStore,
    identity_service: AppService,
    updating: bool,
    other_enabled: bool,
    name: str,
    aliases: list[str],
) -> None:
    identity_store.upsert_supplier(
        Supplier(None, "Hòa Phát", ["other@example.com"], aliases=["HP"], enabled=other_enabled)
    )
    target_id = None
    if updating:
        target_id = identity_store.upsert_supplier(Supplier(None, "Original", ["target@example.com"])).id
    before = identity_store.load_config().suppliers

    result = identity_service.upsert_supplier(
        supplier_id=target_id, name=name, recipients_raw="target@example.com", aliases_raw=aliases
    )

    assert result["ok"] is False
    assert result["message"]
    assert identity_store.load_config().suppliers == before


@pytest.mark.parametrize("other_enabled", [False, True])
@pytest.mark.parametrize("alias", [unicodedata.normalize("NFD", " HÒA   PHÁT "), " hp "])
def test_adding_alias_rejects_other_vendor_name_or_alias(
    identity_store: SqliteAppStore, identity_service: AppService, other_enabled: bool, alias: str
) -> None:
    identity_store.upsert_supplier(
        Supplier(None, "Hòa Phát", ["other@example.com"], aliases=["HP"], enabled=other_enabled)
    )
    target = identity_store.upsert_supplier(Supplier(None, "ACE", ["ace@example.com"]))
    assert target.id is not None
    before = identity_store.load_config().suppliers

    result = identity_service.add_supplier_alias(target.id, alias)

    assert result["ok"] is False
    assert result["message"]
    assert identity_store.load_config().suppliers == before


@pytest.mark.parametrize("rename_to_alias", [False, True])
def test_supplier_can_edit_own_name_and_reuse_own_terms(
    identity_store: SqliteAppStore, identity_service: AppService, rename_to_alias: bool
) -> None:
    target = identity_store.upsert_supplier(Supplier(None, "Hòa Phát", ["hp@example.com"], aliases=["HP"]))
    name = "HP" if rename_to_alias else unicodedata.normalize("NFD", " HÒA   PHÁT ")

    result = identity_service.upsert_supplier(
        supplier_id=target.id,
        name=name,
        recipients_raw="updated@example.com",
        aliases_raw=["Hòa Phát", "HP", " hp "],
    )

    assert result["ok"] is True
    saved = identity_store.load_config().suppliers[0]
    assert saved.name == name.strip()
    assert saved.recipients == ["updated@example.com"]
    assert saved.aliases == ["Hòa Phát", "HP", "hp"]


@pytest.mark.parametrize("alias", [" HÒA   PHÁT ", " hp "])
def test_adding_existing_own_term_is_a_successful_noop(
    identity_store: SqliteAppStore, identity_service: AppService, alias: str
) -> None:
    target = identity_store.upsert_supplier(Supplier(None, "Hòa Phát", ["hp@example.com"], aliases=["HP"]))
    assert target.id is not None

    result = identity_service.add_supplier_alias(target.id, alias)

    assert result["ok"] is True
    assert identity_store.load_config().suppliers[0].aliases == ["HP"]
