# Mail safety fixes v3.1.2

The user approved fixing the findings from the v3.1.1 analysis and pushing the result to the GitHub branch `OpenCode`. Preserve the existing PyWebView UI, Windows DPAPI secrets and RFC 2047 attachment filenames. Do not send real mail, publish a release, tag, or push master.

Use localized fixes in the existing layers rather than rewriting the dispatcher. A durable send intent in SQLite is necessary: rejecting only a failed history write after SMTP would still lose the delivery state on restart. Store a message ID and per-recipient outcomes, create the intent before sending, and leave an unresolved intent blocked if the result cannot be committed. Stop the batch and report the storage error instead of treating it as success.

Retry plans must be rebuilt from the current validated workspace and current-period history; never launch a cached plan from another period. Subtract recipients already accepted in that period, including CC, and retain outcomes across restarts. Unresolved send intents require reconciliation rather than automatic resend.

Treat identical vendor names/aliases as ambiguous even when they occupy the same filename span. Hash the actual byte payload that will be attached. Activate CI from `.github/workflows`, enforce coverage with `--cov`, and make the documented package installation reproducible through explicit package discovery/resources.

Verification uses fake SMTP, temporary SQLite databases and files; regression tests must fail before the fixes. Run the complete test suite with coverage, Ruff, mypy, JavaScript syntax, package installation/resource checks and available build checks. Bump the patch version, update the architecture contract/changelog/memory, review the diff, and push only `OpenCode` after all required checks pass.
