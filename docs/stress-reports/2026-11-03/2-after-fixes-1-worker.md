# InovioHCM stress test: after the capacity fixes (1 worker)

Target `http://127.0.0.1:8001`, 2026-11-03 00:36:51; Windows 11, 20 logical cores, 32 GB RAM.

**Breaking point: 50 virtual users. Degradation starts at 10; the best stage that still met the limits was 5 users (21 req/s).**

| Users | Requests | Req/s | Interactive p50 ms | Interactive p95 ms | Heavy p95 ms | Errors | Server CPU | Server MB (peak) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 305 | 20.3 | 8 | 43 | 321 | 0.00% | 74% | 168 |
| 5 | 327 | 21.0 | 18 | 501 | 1310 | 0.00% | 153% | 202 |
| 10 | 252 | 15.5 | 84 | 1346 | 3526 | 0.00% | 230% | 236 |
| 25 | 212 | 12.8 | 661 | 4404 | 9345 | 0.00% | 228% | 341 |
| 50 | 241 | 12.6 | 1670 | 6877 | 15090 | 0.00% | 264% | 534 |
| 100 | 2485 | 11.5 | 4091 | 12077 | 14849 | 90.74% | 260% | 485 |
| 200 | 853 | 12.3 | 5814 | 12721 | 15580 | 67.64% | 240% | 487 |

**Spike:** 300 users arrived at once for 15 s: 12 req/s, interactive p95 15225 ms, errors 71.1%. Afterwards interactive p95 was 295 ms against 247 ms before: the server recovered.

**Soak:** 25 users for 60 s: 820 calls, 13 req/s, interactive p95 4229 ms, errors 0.00%; server memory 414 MB to 422 MB (+11.1 MB/min).

## Recommendations

- **[warn] Capacity limit found**: Degradation starts at 10 virtual users (best sustainable: 5 users, 21 req/s; peak 21 req/s at 5 users). Plan capacity with the sustainable figure, not the peak. Each virtual user here sends requests back-to-back, so one of them stands for many real people (see Method).
- **[high] One server process cannot use the machine**: From 10 users the server used 230% of a core (about 2.3 cores) while the whole machine was at 21% of 20 cores and responses slowed down. A Python process runs its Python code on one core at a time. Run several workers (uvicorn --workers N, or gunicorn with uvicorn workers), about one per core you can spare, behind the reverse proxy, and re-run this test to see the gain.
- **[info] Memory rose a little during the soak**: +11.1 MB per minute, +1.9% from the start to the end of the soak: small next to the total, and it may be warming caches. Run the soak for an hour or more: growth that levels off is normal, growth that keeps going is a leak. Recycling workers (--limit-max-requests) caps the damage while you look.
- **[good] Recovered after the spike**: p95 back to 295 ms (baseline 247 ms) after 300 users arrived at once. Keep the spike stage in every release check.
- **[info] Sign-in is slow by design**: POST /auth/login p50 309 ms at 1 users: each one hashes the password (bcrypt), which is CPU work on purpose. Fine for people signing in once; do not lower the hash cost. A morning rush of sign-ins is the case to watch (more workers help).
- **[medium] Throughput stops growing long before the highest stage**: Peak 21 req/s at 5 users; at 200 users 12 req/s. Extra users only add waiting time past this point: the limit is a shared resource (CPU, threads, connections), not the number of clients.
- **[info] Errors under load**: HTTP 503 x2832. HTTP 503 is the server refusing work on purpose once it is full (MAX_CONCURRENT_REQUESTS), which keeps it healthy for everybody already inside. Raise capacity (workers) rather than the limit.

Limits used: interactive p95 under 1000 ms, heavy p95 under 5000 ms and errors under 1% (degraded above), errors over 5%, interactive p95 over 5000 ms or heavy p95 over 15000 ms (broken).
