# ADR-012: Cache Invalidation

## Status

Accepted on 2 June 2026.

## Context

Product pages were read from PostgreSQL on every request. The median response took 180 ms, and a fixed expiry of one hour showed outdated prices to customers.

## Decision

Cache keys contain the version of the catalog. Publishing a change increments the version, so old entries are never read again and expire on their own. We rejected deleting keys by pattern because scanning Redis blocked it for up to 2 seconds.

## Consequences

Median response time fell to 35 ms. Redis needs about 30% more memory, because entries of two catalog versions coexist until the older ones expire after 6 hours.
