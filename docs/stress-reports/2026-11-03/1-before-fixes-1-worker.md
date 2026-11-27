# InovioHCM stress test: baseline (1 worker)

Target `http://127.0.0.1:8001`, 2026-11-03 00:17:11; Windows 11, 20 logical cores, 32 GB RAM.

**Breaking point: 50 virtual users. Degradation starts at 10; the best stage that still met the limits was 5 users (13 req/s).**

| Users | Requests | Req/s | Interactive p50 ms | Interactive p95 ms | Heavy p95 ms | Errors | Server CPU | Server MB (peak) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 96 | 6.4 | 10 | 85 | 1124 | 0.00% | 83% | 163 |
| 5 | 215 | 13.2 | 24 | 778 | 2693 | 0.00% | 143% | 187 |
| 10 | 154 | 9.1 | 74 | 1775 | 9135 | 0.00% | 220% | 221 |
| 25 | 196 | 10.1 | 1103 | 3717 | 13594 | 0.00% | 219% | 264 |
| 50 | 226 | 10.3 | 3389 | 6935 | 11681 | 0.00% | 183% | 324 |
| 100 | 100 | 0.0 | 0 | 0 | 0 | 100.00% | 2% | 265 |
| 200 | 200 | 0.0 | 0 | 0 | 0 | 100.00% | 3% | 279 |

**Spike:** 300 users arrived at once for 15 s: 0 req/s, interactive p95 0 ms, errors 100.0%. Afterwards interactive p95 was 0 ms against 0 ms before: the server did NOT recover.

**Soak:** 25 users for 60 s: 50 calls, 0 req/s, interactive p95 0 ms, errors 100.00%; server memory 296 MB to 303 MB (+10.3 MB/min).

## Recommendations

- **[warn] Capacity limit found**: Degradation starts at 10 virtual users (best sustainable: 5 users, 13 req/s; peak 13 req/s at 5 users). Plan capacity with the sustainable figure, not the peak. Each virtual user here sends requests back-to-back, so one of them stands for many real people (see Method).
- **[high] One server process cannot use the machine**: From 10 users the server used 220% of a core (about 2.2 cores) while the whole machine was at 17% of 20 cores and responses slowed down. A Python process runs its Python code on one core at a time. Run several workers (uvicorn --workers N, or gunicorn with uvicorn workers), about one per core you can spare, behind the reverse proxy, and re-run this test to see the gain.
- **[high] Probable database connection-pool exhaustion**: At 100 users failures arrive after about 30 s, the default wait for a free connection (a pool of 5, 10 extra). Make pool_size, max_overflow and pool_timeout settings, size them to the workers and to MySQL's max_connections, and fail fast (a short pool_timeout) so users see an error instead of a 30 s hang.
- **[info] Memory rose a little during the soak**: +10.3 MB per minute, +2.5% from the start to the end of the soak: small next to the total, and it may be warming caches. Run the soak for an hour or more: growth that levels off is normal, growth that keeps going is a leak. Recycling workers (--limit-max-requests) caps the damage while you look.
- **[high] The server did not recover after the spike**: p95 0 ms one probe after the spike against 0 ms before it. Find what stays stuck after the burst (queued work, exhausted pool, threads) and add load shedding (a limit on concurrent requests).
- **[info] Sign-in is slow by design**: POST /auth/login p50 341 ms at 1 users: each one hashes the password (bcrypt), which is CPU work on purpose. Fine for people signing in once; do not lower the hash cost. A morning rush of sign-ins is the case to watch (more workers help).
- **[medium] Throughput stops growing long before the highest stage**: Peak 13 req/s at 5 users; at 200 users 0 req/s. Extra users only add waiting time past this point: the limit is a shared resource (CPU, threads, connections), not the number of clients.
- **[medium] Errors under load**: timeout x300. Timeouts and connection errors mean the server stopped accepting or answering; other HTTP 5xx means the code or the database failed. Check the server log for the matching stage.

Limits used: interactive p95 under 1000 ms, heavy p95 under 5000 ms and errors under 1% (degraded above), errors over 5%, interactive p95 over 5000 ms or heavy p95 over 15000 ms (broken).
