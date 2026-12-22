# Verification record

Tests used synthetic accounts, a local copy of the supplied dataset and temporary SQLite databases. The optional model was disabled except for mocked HTTP responses. Results apply to the source through 39b2a8a. Later report and documentation changes do not change runtime behavior.

| Check | Original | Reviewed |
| --- | ---: | ---: |
| Original unittest cases | 14/14 in 31.531 s | 14/14 within the extended run |
| Extended unittest suite | Not present | 37/37 in 57.275 s |
| Same suite using pytest 9.2.0, clean Linux runtime | Not run | 37 passed in 43.23 s, one deprecation warning |
| Expanded TestClient class with identical assertions on both sources | 16 passed, 7 failed, 3 errors | 26 passed |
| End-to-end tasks | 35/40 | 35/40 |
| Detected constraint violations | 0 | 0 |
| Mean tool calls | 3.775 | 3.775 |
| Mean and p95 elapsed time | 1,232.6 and 2,458.4 ms | 742.3 and 1,252.1 ms |
| External model charges | US$0 | US$0 |
| Ruff 0.17.8 | 21 findings | 0 |
| Bandit 1.9.4 application and scripts | 1 Medium B104 | 0 |
| pip-audit 2.10.1 Linux freeze | 5 advisories in one package | 0 reported across 31 packages |
| uv pip check | 31 compatible | 31 compatible |
| SDK via loopback | No comparable recorded run in this audit | 11 checks passed |
| Chromium 158.0.8127.0 | No paired run | 1366×850 and 390×844 passed |

Do not add pytest and unittest together. They ran the same tests. Timings include environment noise. The 40 sample requests contain repeated formulations. Their 35 passes consist of 17 completed ordering flows, 11 expected refusals and seven clarifications. The [bug report](BUG_REPORT.md) lists all five misses. These outcomes make no prediction about private tests.

## Interpreting the original failures

A disposable archive of c800251 received only the updated tests/test_system.py and tests/regressions.py and used the original runtime. The seven assertion failures concerned approval questions, input types, new edit restrictions, ranking arguments, request bounds, a second login and stale choices. One error was a missing Cache-Control header on an early rejection. Two other tests referenced the newly introduced Busy exception and worker handle, which the original code did not contain. Those two errors describe fixture incompatibility. They are not proof of additional product defects. The original unmodified suite passed separately.

The original Ruff set comprised 14 B008 framework dependency defaults, four C408 dictionary style findings, two SIM102 and one SIM117. These are lint signals. Bandit flagged a wildcard host on the original mounted MCP server. Its listener was owned by Uvicorn. The new SDK host is internal. See the [security register](SECURITY_AUDIT.md) for the dependency-by-dependency assessment.

Two initial Playwright runs encountered the page’s CSP during string-based waits. The harness now checks DOM state without loosening CSP. A third run looked for the read-aloud control before opening the mobile cart. The final run opens the drawer and passes. Browser speech recognition and synthesis were simulated. One Starlette TestClient warning recommends a future migration from httpx to httpx2. The current SDK uses httpx, so a coordinated compatibility test is required before replacement.

## Reproduction

Use a new checkout, CPython 3.12 and an isolated environment. The audit used CPython 3.12.16 and SQLite 3.55.0 on Linux. Unset provider keys and custom host restrictions for local tests.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --require-hashes -r requirements.txt
python -m pip check
python -m unittest discover -v
python -m scripts.verify_local
python -m scripts.benchmark
```

Individual integration cases use the test name in SECURITY_AUDIT.md or BUG_REPORT.md with the test_ prefix. For example, run the following.

```bash
python -m unittest -v tests.test_system.SystemTests.test_session_scoped_preview_and_dialog
python -m unittest -v tests.test_storage tests.test_language tests.test_boundary
```

For the sample evaluation use a separate terminal with the same environment activated. Start this disposable server first and stop it with Ctrl+C when finished. The test runner creates simulated orders.

```bash
export TWIGGY_DB="$(mktemp -d)/local.sqlite3"
python -m uvicorn twiggy.main:app --host 127.0.0.1 --port 8291 --no-access-log
```

```bash
python -m scripts.evaluate --base http://127.0.0.1:8291 --out rerun.json
```

Optional checks use separately installed development tools. The Playwright script needs Chromium and a fresh local fixture at the above address. Set CHROMIUM_PATH if using a separate executable. Use a tooling environment that includes Playwright, or install it separately from the runtime freeze. The deployed app needs none of these test packages.

```bash
python -m pytest -q
python tests/browser_smoke.py
node --check twiggy/static/app.js
ruff check twiggy scripts tests
bandit -r twiggy scripts
pip-audit --disable-pip --require-hashes -r requirements.txt
```

The reviewed environment used uv pip check and a separate pip-audit pass on the complete exact freeze with --disable-pip --no-deps. A second pass on the hashed lock confirmed the Linux set. The conditional Windows pin was checked separately against published package advisories. No Windows binary ran. These reports do not cover the base image or optional Inspector npm dependency tree.

## Evidence index

- [Baseline, staged tests, comparison and final results](evidence/test-runs.json)
- [Exact resolved versions, scanner outcomes and advisory IDs](evidence/scans.json)
- [Baseline available package updates](evidence/outdated.json)
- [Local HTTP and MCP assertions](evidence/loopback.txt) and [browser run](evidence/browser.txt)
- [Original evaluation](evidence/eval.before.json) and [new evaluation](evidence/eval.after.json)
- [Benchmark procedure and all six raw runs](PERFORMANCE_REPORT.md)
- [Route-by-route coverage](ARCHITECTURE_REVIEW.md)

Docker and Podman were unavailable. YAML parsing, shell and static configuration review cannot verify an image build, disk UID, proxy, cloud networking, image advisories or a hosted workflow. No user account or remote service was changed.
