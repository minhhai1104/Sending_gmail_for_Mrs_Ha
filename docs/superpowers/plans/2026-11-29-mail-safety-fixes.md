# Mail Safety Fixes Implementation Plan

> **For agentic workers:** Use test-driven-development for each task. Independent matching, MIME and packaging tasks can run in parallel; the lead owns shared delivery models/storage/runner/bridge and final integration.

**Goal:** Fix the analyzed v3.1.1 safety and delivery problems, then push verified v3.1.2 source to `origin/OpenCode`.

**Architecture:** Keep existing layers and APIs where possible. Add backward-compatible SQLite migrations for durable attempt identity and per-recipient outcomes. Rebuild retry plans from current validated state.

**Tech Stack:** Python >=3.10, pytest, SQLite, PyWebView, existing MIME builder, PyInstaller/Inno Setup where available.

**Spec:** `docs/superpowers/specs/2026-11-29-mail-safety-fixes-design.md`.

## Global Constraints

- Preserve Windows DPAPI, UI structure, native drag/drop boundary and RFC 2047 filenames.
- No live SMTP, secrets, or force pushes. Release publication and master changes were initially excluded; the user authorized a test release on 2026-11-29 and integration into the primary branch with a production update on 2026-12-01. The repository's primary branch is `master`; no `main` branch exists.
- New attempts must be persisted before SMTP; unresolved delivery must not auto-retry.
- Keep the existing 85% coverage gate effective, not merely specified.

## Review Focus

- Shared aliases, reversed vendor order, and identical aliases versus legitimate longest-prefix matches.
- Period/source/recipient changes between a failure and retry; restart after a partial delivery.
- CC-only retries, case-insensitive recipient identities, repeated partial outcomes.
- Database failure before sending, after SMTP acceptance, and application restart with an unresolved attempt.
- Wheel resources and CI running on OpenCode without triggering a release.

## Task 1: Vendor identity collisions

- [x] Add failing tests for duplicate alias/name tokens and order-independent conflicts.
- [x] Fix `app/domain/matching.py` and supplier validation in `app/application/app_service.py` as needed; retain longest-match behavior.
- [x] Run matching/validation tests and report modified files.

## Task 2: Attachment payload pinning

- [x] Add a failing regression simulating file mutation at the old hash/read boundary.
- [x] Read the payload once in `app/adapters/smtp_mailer.py`, hash those exact bytes, and attach them.
- [x] Run adapter/MIME tests, preserving existing RFC 2047 headers and error classifications.

## Task 3: Durable sending and safe retries

- [x] Add failing integration tests in `tests/test_delivery_safety.py` for the Review Focus delivery cases.
- [x] Extend `models.py`, `protocols.py`, `sqlite_store.py`, `batch_runner.py`, `dispatch_service.py`, and `bridge.py` coherently.
- [x] Persist attempts before SMTP, update results by message ID, block unresolved intents and stop on history-write errors.
- [x] Rebuild retry plans for the current period and exclude accepted To/CC recipients using persisted outcomes.
- [x] Run integration tests and the existing application/bridge tests.

## Task 4: CI and installation

- [x] Reproduce package-discovery failure and add appropriate installation/resource and quality-gate regression checks.
- [x] Fix explicit package discovery/resources in `pyproject.toml`, release coverage invocation and `.github/workflows`.
- [x] Verify clean wheel/editable installation and workflow validity; avoid publishing or invoking `publish_release.main()`.

## Task 5: Integration and version

- [x] Review changes together; run full pytest/coverage, Ruff, mypy and JavaScript syntax checks.
- [x] Validate available executable packaging checks and report any unavailable Windows build dependency.
- [x] Synchronize version 3.1.2 in app metadata, pyproject, README, changelog, architecture contract and sprint memory.

## Task 6: Push authorized branch

- [x] Inspect final diff and repository status; prepare explicit intended files for commit on `OpenCode`.
- [x] Push `OpenCode` with upstream tracking, without force or tags.
- [x] Verify `refs/heads/OpenCode` on origin equals local HEAD and report commit/check evidence.

## Verification / Publication Complete (updated 2026-12-01)

- Full suite after review fixes: 157 passed; branch-enabled coverage 87.82% (gate 85%). Ruff, mypy (24 source files), JavaScript syntax and whitespace checks pass. Clean wheel/editable installations read all five UI/icon resources outside the source checkout. Final gate logs: `C:\Users\minhh\AppData\Local\Temp\opencode\opencode-v3.1.2-final-quality-huxxcn8w`.
- Independent review reproduced four additional gaps. Added RED/GREEN regressions and fixed normal Send filtering, cross-period unresolved rename protection, CC-only SMTP envelopes, and atomic migration rollback/restart. Follow-up review confirmed the three dispatcher/storage findings; real stdlib SMTP tests and the full suite cover the envelope fix. History also retains CC targets for reconciliation when To is empty.
- PyInstaller rebuilt the final main app and updater; valid archives, Windows FileVersion `3.1.2.0`, all four packaged web/icon resources and updater `--help` execution confirmed. Build-source app bytes match the final checkout. Log: `C:\Users\minhh\AppData\Local\Temp\opencode\opencode-v3.1.2-final-build-w57_l_1n\build.log`. Subsequently installed a signature-verified official Inno Setup compiler and successfully built Setup.exe. No live Gmail or GUI end-to-end verification.
- Resolved the HTTPS identity blocker by authenticating as the user-requested account `minhhai1104` and setting a repository-local credential preference. Pushed source commit `9d9a50523f46183692572820bec415a0edfe1c5b` to `origin/OpenCode`; master remained unchanged.
- User then authorized a test release. Published `v3.1.2` as a GitHub Pre-release (ID `462216985`) at the verified source commit, with installer, OTA ZIP and SHA-256 metadata. Downloaded all three public assets and verified their hashes against the local build and GitHub digests. Re-ran all 157 tests (87.82% coverage), Ruff and mypy before publication. At trial publication time, v3.1.1 remained the latest stable release.
- The tag triggered the automatic release workflow; cancelled only run `46245568401` and verified its completed/cancelled status, preserving the manually verified prerelease assets. Evidence: `C:\Users\minhh\AppData\Local\Temp\opencode\opencode-v3.1.2-prerelease-0hhr7jw1\publication-verified.json`.

## Primary Branch Integration / Stable Update (2026-12-01)

- User requested merging into the primary branch and publishing the update. Confirmed GitHub default branch is `master` and `main` is absent; fast-forwarded `master` to include all `OpenCode` commits and pushed without force.
- Re-ran 157 tests on the merged result (87.82% coverage), Ruff and mypy; all passed. Runtime/build inputs match the existing v3.1.2 tag, so preserved the tested installer and ZIP.
- Promoted existing release `462216985` to the latest stable v3.1.2, preserving its tag and three assets. Added the explicit OTA ZIP SHA256 line required by the existing updater parser.
- Called the real update checker as version 3.1.1, received 3.1.2, downloaded the OTA ZIP through the application downloader and verified its SHA-256. Version 3.1.2 reports no further update. Downloaded and verified installer/metadata and checked ZIP contents against metadata. No real SMTP or installation into user data.
- Stable verification evidence and fresh gate logs: `C:\Users\minhh\AppData\Local\Temp\opencode\opencode-v3.1.2-stable-og1zkniu\stable-verified.json`. Updated README/CHANGELOG and sprint memory to reflect stable publication.
