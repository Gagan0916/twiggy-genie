# Performance and scalability

## Controlled local measurements

Three pairs used the same Linux environment, CPython 3.12.16 and one temporary SQLite file per process. Each pair ran baseline first and changed code second, with the respective locked environments. The benchmark creates 12,000 delivered orders and eight active orders, one account and one cart line. A long step interval keeps every measured simulator tick idle. Each operation receives three warmups and 60 timed invocations per run. Wall time uses perf_counter_ns and CPU uses process_time_ns. Each cell is the median of the three corresponding run statistics, in milliseconds. The p95 is the 57th ordered observation in each 60-sample run.

| Operation | Before p50 | After p50 | Before p95 | After p95 | Before mean CPU | After mean CPU |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Idle simulator | 4.6092 | 0.1842 | 8.2661 | 0.9824 | 5.0638 | 0.3831 |
| Default search | 5.4131 | 1.5000 | 13.7719 | 3.3410 | 6.7166 | 1.8051 |
| View one-line cart | 0.2691 | 0.2572 | 1.7423 | 1.1342 | 0.5186 | 0.4765 |
| Authenticate bearer | 0.1895 | 0.1660 | 1.0295 | 0.8880 | 0.3818 | 0.3746 |

Median process peak RSS increased from **34,584 to 34,912 KiB**. Peak RSS includes setup, the interpreter and the catalogue. Small differences in cart, authentication and RSS are inconclusive. In pair three cart p95 actually rose from 1.7423 to 6.0025 ms. No memory reduction or general throughput gain is claimed.

The query plan changed from **SCAN orders** to **SCAN orders USING COVERING INDEX active_orders**. The partial index omits cancelled and delivered rows. The worker no longer requests a write transaction on an idle tick. Conditional updates preserve concurrent cancellation. Search now sorts eligible records before instantiating the three returned options per restaurant. Revision checks no longer build an entire second cart. The combined measurements do not isolate each individual code change.

Raw pairs are [1 before](evidence/pair1.before.json), [1 after](evidence/pair1.after.json), [2 before](evidence/pair2.before.json), [2 after](evidence/pair2.after.json), [3 before](evidence/pair3.before.json) and [3 after](evidence/pair3.after.json).

## Reproduction

Run the following in a clean checkout of the audit branch. Use a separate disposable checkout of the original source for comparison with the same script copied into its scripts directory and the original environment from evidence/scans.json. Keep TWIGGY_DB unset. The script always uses a fresh temporary file.

```bash
python -m scripts.benchmark
```

## HTTP and concurrency observations

One streamed evaluation per revision measured 1,232.6 ms mean and 2,458.4 ms p95 before, then 742.3 ms and 1,252.1 ms after. The execution environment restarted between the HTTP runs. They include deliberate word delays and varying numbers of turns. Do not infer a causal HTTP speedup from those values. The controlled pairs above ran before the restart.

- The four concurrent submissions in test_concurrent_replay_and_simulator produced one order. The stream test checks a concurrent chat conflict, a fourth event subscription and slot release. Neither is a load test.
- One event stream polls once per second for up to 1,800 iterations. Each poll opens a short connection and checks session, revision and up to 20 statuses. Blocking database operations leave the event loop. Three subscriptions per user and 256 combined chat/event slots per process are admission limits, not measured capacity.
- SQLite has one writer, WAL, foreign keys and a six-second connection timeout. The active index adds maintenance during transitions. There is no pool. Short-lived connections simplify cleanup and still cost setup time. A slow disk or many active orders can occupy worker threads.
- Immutable seed data stays in process memory. Avoid shared caching of per-user cart or eligibility results. Static assets inherit no-store and could later use fingerprinted URLs and a separate cache policy.
- Next measure concurrent readers, sustained streams, checkout contention, slow disks, queue wait, transition-heavy workloads and WAL growth. A shared event service, shared admission counters and a transactional server database are prerequisites for multiple replicas. No sustained capacity or service-level objective was measured.
