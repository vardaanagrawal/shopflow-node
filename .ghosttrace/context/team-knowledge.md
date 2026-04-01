# ShopFlow JS team knowledge (things NOT visible in the code)

## Runtime / telemetry
- Payment gateway p95 latency is ~18s during the 02:00 UTC settlement window, ~1s in the daytime.
- Staging has cron jobs disabled; only production runs deploy/crontab.
- Production is deployed from the image built by deploy/Dockerfile.

## Undocumented assumptions
- The retail partner's importer reads /srv/partner/orders.csv every morning. If the file is missing or
  malformed, their stock planning silently uses yesterday's data.
- The mobile app (v2.3 and older) parses `amount` from /api/v1/orders as a string, and cannot be force-updated.

## Past incidents
- 2026-03-14 (SEV2): Nightly settlement silently failed for 3 hours because gateway latency exceeded
  paymentTimeoutMs. Failures are swallowed with no alert. Fixed by raising the timeout to 20000, then 30000.
