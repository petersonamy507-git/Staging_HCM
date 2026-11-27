# InovioHCM stress test: after the capacity fixes (4 workers)

Target `http://127.0.0.1:8002`, 2026-11-03 00:41:23; Windows 11, 20 logical cores, 32 GB RAM.

**Breaking point: 100 virtual users. Degradation starts at 25; the best stage that still met the limits was 10 users (31 req/s).**

| Users | Requests | Req/s | Interactive p50 ms | Interactive p95 ms | Heavy p95 ms | Errors | Server CPU | Server MB (peak) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 247 | 16.2 | 8 | 44 | 367 | 0.00% | 67% | 549 |
| 5 | 543 | 35.5 | 11 | 366 | 797 | 0.00% | 146% | 643 |
| 10 | 469 | 30.6 | 29 | 725 | 1903 | 0.00% | 190% | 724 |
| 25 | 508 | 32.0 | 263 | 1608 | 3747 | 0.00% | 253% | 786 |
| 50 | 513 | 25.1 | 544 | 4126 | 11821 | 0.00% | 244% | 919 |
| 100 | 485 | 24.5 | 1574 | 7563 | 16588 | 0.00% | 364% | 1278 |
| 200 | 710 | 30.5 | 3439 | 11581 | 19058 | 0.00% | 356% | 1423 |
| 400 | 1025 | 26.5 | 8175 | 17274 | 24700 | 22.73% | 333% | 1703 |

**Spike:** 300 users arrived at once for 15 s: 28 req/s, interactive p95 18465 ms, errors 5.9%. Afterwards interactive p95 was 226 ms against 264 ms before: the server recovered.

**Soak:** 25 users for 60 s: 1928 calls, 31 req/s, interactive p95 1808 ms, errors 0.00%; server memory 1300 MB to 1322 MB (+30.8 MB/min).

## Recommendations

- **[warn] Capacity limit found**: Degradation starts at 25 virtual users (best sustainable: 10 users, 31 req/s; peak 35 req/s at 5 users). Plan capacity with the sustainable figure, not the peak. Each virtual user here sends requests back-to-back, so one of them stands for many real people (see Method).
- **[medium] A few endpoints dominate the slow responses**: POST /payroll/preview: p95 27285 ms at 400 users (overall median 8175 ms). Look at each one's queries first (N+1 loads, missing indexes, work done in Python that SQL can do), then cache what changes rarely or compute it ahead of time.
- **[medium] Large responses**: GET /reports/payrollsummary: 168 KB per answer; GET /employees (200): 131 KB per answer; GET /dashboard/attendance: 116 KB per answer. Compress responses (GZip) and keep list pages small; every client waits for these bytes and the server spends CPU building them.
- **[info] Memory rose a little during the soak**: +30.8 MB per minute, +1.7% from the start to the end of the soak: small next to the total, and it may be warming caches. Run the soak for an hour or more: growth that levels off is normal, growth that keeps going is a leak. Recycling workers (--limit-max-requests) caps the damage while you look.
- **[good] Recovered after the spike**: p95 back to 226 ms (baseline 264 ms) after 300 users arrived at once. Keep the spike stage in every release check.
- **[info] Sign-in is slow by design**: POST /auth/login p50 334 ms at 1 users: each one hashes the password (bcrypt), which is CPU work on purpose. Fine for people signing in once; do not lower the hash cost. A morning rush of sign-ins is the case to watch (more workers help).
- **[medium] Throughput stops growing long before the highest stage**: Peak 35 req/s at 5 users; at 400 users 27 req/s. Extra users only add waiting time past this point: the limit is a shared resource (CPU, threads, connections), not the number of clients.
- **[medium] Errors under load**: HTTP 503 x230, RemoteProtocolError x2, ReadError x1. HTTP 503 is the server refusing work on purpose once it is full (MAX_CONCURRENT_REQUESTS), which keeps it healthy for everybody already inside. Timeouts and connection errors mean the server stopped accepting or answering; other HTTP 5xx means the code or the database failed. Check the server log for the matching stage.

Limits used: interactive p95 under 1000 ms, heavy p95 under 5000 ms and errors under 1% (degraded above), errors over 5%, interactive p95 over 5000 ms or heavy p95 over 15000 ms (broken).
