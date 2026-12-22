# Local remediation history

The first commit records the baseline and priorities. Changes are isolated on **audit/defensive-review**. No GitHub push, external deployment, database cleanup or credential rotation occurred.

| Commit | Scope | Verification |
| --- | --- | --- |
| caa25f3 | [Initial findings](INITIAL_FINDINGS.md) before implementation | 39 blob matches, baseline tests and scans |
| 0e6d46a | Patch MCP, lock packages, reduce container inputs, pin Actions and harden Compose | Original 14 tests passed after the SDK change, package consistency and advisory checks passed. Container execution remains manual. |
| 907c4bd | Per-session approvals, volatile chat state, bounded request and password work, protected streams | 21 tests passed at this stage |
| 410d47a | Strict JSON dispatch, catalogue validation, raw argument checking, search ranking, typed responses and thread offload | Six targeted checks passed, then the combined suite |
| 355539f | Full cancellation intent, question handling, revision-bound choices, stricter follow-up limits and HTTPS search-only model adapter | 33 tests passed including five parser/provider unit checks |
| 28a8fb2 | Partial active index, guarded updates, health checks, event revocation and reproducible benchmark | Five targeted lifecycle and storage checks passed. See [paired timings](PERFORMANCE_REPORT.md). |
| 909096d | Browser expiry recovery and cleanup, voice fallbacks, SDK smoke test, browser check and CI step | Real local SDK and Chromium checks passed. Remote CI remains unrun. |
| 39b2a8a | Universal lock including conditional pywin32, shared context cleanup and lint fixes | Identical Linux runtime freeze on new hash install. Full unittest and pytest passed. |

## Observable changes

- Use the same active bearer for preview and placement. Old unbound previews and prompts from a previous process need a fresh review. Existing users and orders keep their rows. A new preview still supersedes the prior one for an account.
- Ambiguous cancellation, questions that resemble approval and edited repeat requests can prompt clarification. Unknown profile exclusions continue to block eligibility. The agent recognizes a limited set of explicitly stated exclusions.
- REST bodies now require JSON when nonempty and are limited to 65,536 bytes. The SDK has its own 65,536 byte bound. Extra or mistyped tool arguments can fail where earlier code silently ignored them. Query strings retain normal FastAPI conversion. Use dish_only and sort_by as optional refinements.
- The model root must use HTTPS. The event stream ends on the next failed session poll. An expired browser session returns to a fresh guest. Health includes simulator freshness. Step values below 0.1 seconds or non-finite values fail startup.
- Compose publishes only on 127.0.0.1. Put a configured TLS proxy in front for remote clients. The Docker command disables access logs. A deployment still needs its own redacted access metrics.

## Review and rollback

The accompanying release archive contains a snapshot, a local Git bundle and a series of mail-format patches. Clone the bundle into a new directory for the tested history. Alternatively create a local review branch from the stated upstream source and apply the numbered patches with git am. Do not merge the independent baseline as unrelated history. Review executable modes on run.command and scripts/inspector.sh after a web upload.

```bash
git clone twiggy-audit.bundle review
cd review
git log --oneline --reverse c800251..HEAD
git diff --stat c800251 HEAD
git switch -c original-review c800251
```

The last command opens the original code on another local branch. Use a different disposable database for each version. The migration adds previews.session_digest and the active_orders index. The older positional INSERT is incompatible with the new preview table width. Git does not roll back a database. Before any real upgrade, test a consistent SQLite backup and restore, including the WAL. Reverting an environment with new orders requires a reviewed data migration or reconciliation. No destructive downgrade is included.

See [file inventory](FILE_CHANGES.md) and [remaining manual work](REMAINING_RISKS.md).
