"""Prometheus metrics of the API process.

Workspace and user IDs are never labels: every new value would create another time series.
Spending per workspace is available from the usage endpoint.
"""

from prometheus_client import Counter, Gauge, Histogram

_SECONDS = (0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1, 2, 3, 5, 10, 15, 30, 60)

HTTP_SECONDS = Histogram(
    "http_request_duration_seconds",
    "Time until the last byte of the response",
    ["method", "route", "status"],
    buckets=_SECONDS,
)
RAG_REQUESTS = Counter("rag_requests", "Questions by outcome", ["status"])
RAG_STAGE_SECONDS = Histogram(
    "rag_stage_duration_seconds",
    "Duration of one pipeline stage. Skipped stages are not observed",
    ["stage"],
    buckets=_SECONDS,
)
RAG_TTFT_SECONDS = Histogram(
    "rag_time_to_first_token_seconds",
    "From the start of retrieval to the first visible text of a stream",
    buckets=_SECONDS,
)
PROVIDER_TOKENS = Counter(
    "provider_tokens", "Tokens of model and embedding calls", ["operation", "model", "direction"]
)
PROVIDER_COST = Counter("provider_cost_usd", "List price of the calls", ["operation", "model"])
PROVIDER_SECONDS = Histogram(
    "provider_call_duration_seconds",
    "Duration of a completed call including retries",
    ["operation", "model"],
    buckets=_SECONDS,
)
THROTTLE_SECONDS = Histogram(
    "llm_throttle_wait_seconds",
    "Time spent waiting for a slot within the provider's rate limit",
    ["priority"],
    buckets=_SECONDS,
)
CACHE_REQUESTS = Counter("cache_requests", "Cache lookups", ["cache", "result"])
REJECTED = Counter("requests_rejected", "Requests stopped by a limit", ["limit"])
BUDGET_EVENTS = Counter(
    "budget_events", "Warnings, rejections and switches to the cheaper model", ["event"]
)
INGESTION_JOBS = Gauge("ingestion_jobs", "Unfinished indexing jobs", ["status"])
INGESTION_OLDEST_SECONDS = Gauge(
    "ingestion_oldest_job_age_seconds", "Age of the oldest unfinished indexing job"
)
