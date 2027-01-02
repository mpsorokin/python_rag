# ADR-007: Message Queue for Background Jobs

## Status

Accepted on 12 March 2026. Supersedes ADR-003.

## Context

Background jobs used to run inside the API process and were lost on every restart. Peak load is 400 jobs per second. The team already operates PostgreSQL and has no experience with Kafka.

## Options

We compared Kafka, RabbitMQ and a queue built on PostgreSQL. Kafka offered the highest throughput, but required a dedicated operator. The PostgreSQL queue caused table bloat at 250 jobs per second in our load test.

## Decision

We use RabbitMQ with quorum queues. It handled 1,100 jobs per second in the load test and can be operated by the existing team.

## Consequences

Delivery is at least once, so every handler must be idempotent. Messages that fail 5 times move to a dead letter queue, which the owning team reviews weekly. Job payloads contain identifiers only, never customer data.
