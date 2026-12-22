# Twiggy Genie · final assessment

**22 December 2026 · Local review of Gagan0916/twiggy-genie**

**Recommendation** Proceed with an isolated demo. Keep real transactions disabled. The reviewed code enforces one-time, session-bound checkout with snapshot validation. The web agent waits for an affirmative turn and requests a second approval above ₹2,000. A third-party client can still claim a customer said yes. Independent evidence of human approval and verified ingredient data are release blockers for real purchases.

| Evidence | Outcome |
| --- | --- |
| Original source | 39 of 39 Git blobs matched the public source at 3a04db9 |
| Automated coverage | 14 original tests passed. All 37 reviewed tests passed under unittest and pytest. One deprecation warning remains. |
| MCP | All eight tools exercised over loopback HTTP with the official client. Logout closed the event stream. |
| Browser | Two Chromium widths completed simulated orders and cancellation. Speech APIs were mocked. |
| Evaluation | 35/40 before and after. Zero detected constraint violations. Five exact-match or budget misses remain. |
| Dependency audit | Five MCP advisories initially, zero reported for the revised 31-package Linux environment. The Windows-only pin was checked separately. |
| Performance | Idle simulator median fell from 4.6092 ms to 0.1842 ms in a controlled history-heavy fixture. Peak process RSS was slightly higher. No sustained-load capacity was measured. |
| Deployment | Local launch passed. The container, live provider, public TLS proxy, Render volume and hosted CI changes remain unverified. |

The most consequential verified corrections were preventing uncertain replies and another login from approving checkout, preserving follow-up food and budget limits and rejecting ambiguous cancellation. The original transaction already handled same-ID replay, and regression coverage confirms this behavior remains intact.

## Review order

1. [Security register and dependency assessment](SECURITY_AUDIT.md)
2. [Functional bugs and five sample misses](BUG_REPORT.md)
3. [Architecture, endpoints and data flow](ARCHITECTURE_REVIEW.md)
4. [Performance measurements](PERFORMANCE_REPORT.md)
5. [Automated verification and evidence](TEST_RESULTS.md)
6. [Local commits and rollback](FIXES_IMPLEMENTED.md)
7. [Modified and added files](FILE_CHANGES.md)
8. [Prioritized checklist](REMEDIATION_CHECKLIST.md) and [remaining risks](REMAINING_RISKS.md)
9. [Findings recorded before edits](INITIAL_FINDINGS.md)

The local branch is audit/defensive-review. No changes were pushed or deployed. Use the supplied Git bundle to inspect the history or apply the enclosed patches to a new review branch of the original source. No administrator action has been taken on a live database.
