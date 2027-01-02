# Architecture decision records

These accepted decisions describe the [running system](../architecture.md). The IDs are stable references for code review. Implementation details and measured trade-offs take precedence over early design estimates.

## Runtime and data

### D1. Python 3.12 with uv

Use the minimum supported interpreter as the development and container baseline. [The version file](../../.python-version), [project metadata](../../pyproject.toml) and the [locked build](../../Dockerfile) keep dependency resolution independent of the host Python installation.

### D2. One vector width, distinct model spaces

[Store 1,024 coordinates](../../app/modules/documents/models.py) for a single HNSW index. [OpenAI](../../app/providers/embeddings/providers.py) receives `dimensions=1024`. Voyage receives `output_dimension=1024` and the input type. Both are remote. The offline fake only exercises integration. Equal dimensions do not make distances between models meaningful. Check the workspace model and filter vector rows by model.

### D3. Publish through a version pointer

Stage chunks outside the search path. [Publication](../../app/rag/ingestion.py) changes `current_version_id`, increments the workspace index revision and removes older chunks in one transaction. This needs temporary extra space. The [operator rebuild](../../app/rag/reindex.py) switches all published documents and the embedding model together, aborting on an index revision conflict. Serving processes must also use the matching provider.

### D4. Enforce parent identity in SQL

[Composite foreign keys](../../app/modules/documents/models.py) carry the workspace through document, version, job and chunk. [Messages](../../app/modules/conversations/models.py) reference the workspace and conversation together. The extra unique constraints let PostgreSQL reject mismatched writes even when a caller makes a mistake.

### D5. Resolve permissions before reading data

[Dependencies](../../app/modules/workspaces/dependencies.py) construct a workspace context from authenticated membership. Out-of-scope resources return 404 to avoid confirming existence. Authenticated members with insufficient privileges receive 403. Repositories scope reads explicitly. Compose adds [PostgreSQL row-level security](../security.md#web-imports-and-workspace-policies) for authenticated transactions. [Isolation tests](../../tests/integration/test_isolation.py) cover SQL, prompts and caches.

### D6. Keep ingestion independent of delivery

[IngestionService.run](../../app/rag/ingestion.py) accepts a job ID. The upload contract stays HTTP 202 plus a persistent job regardless of executor. [Celery](../../app/workers/celery_app.py) delivers work, while PostgreSQL owns attempts, leases and retries. Repeated delivery is expected.

### D7. Preserve historical evidence

[Message sources](../../app/modules/conversations/models.py) store filename, section, page and excerpt. Nullable links use `ON DELETE SET NULL`. A document edit or deletion leaves a readable citation. Deleting the conversation removes that copy. Account for this in retention policies.

## Models and evidence

### D8. Configure generation by capability

The [catalogue](../../app/providers/llm/models.toml) describes capabilities per endpoint. [Adapters](../../app/providers/llm/adapters.py) omit unsupported parameters. A workspace can store temperature even when the selected MiniMax model ignores it. The API schema explains this limit. Effort is explicit and reasoning consumes output capacity.

### D9. Carry usage and stop reasons

The [provider contract](../../app/providers/llm/base.py) returns an `LLMResult` or text deltas followed by `StreamEnd`. This lets the caller distinguish a truncated reply, account for reasoning and price the model actually used during fallback.

### D10. Bind numeric markers to supplied sources

Number the passages in the prompt. [Check markers](../../app/rag/citations.py) against those IDs on the server, including after streaming. The same protocol works across providers. Whether a passage supports the claim is a separate [judge metric](../../app/modules/evaluations/scoring.py).

### D11. Make missing evidence observable

[The pipeline](../../app/rag/pipeline.py) skips answer generation with zero sources. Otherwise it recognizes a leading `INSUFFICIENT_CONTEXT` marker. With citations required, an answer without any valid source also yields `insufficient_context`. Similarity has no universal threshold for answerability.

### D12. Separate sizing, reservations and billing

Use [cl100k_base](../../app/rag/tokens.py) as a common ruler for chunking and allow a margin for prompt estimates. [Reserve capacity](../../app/modules/usage/budget.py) under a workspace lock before paid operations. Record provider usage at configured rates. [Interrupted generation](../../app/rag/generation.py) may have estimated usage so a disconnect cannot systematically erase charges.

Redis rate limits prioritize interactive work and admit incoming requests on cache failure. PostgreSQL still enforces spending. The default MiniMax allowance of 100 calls per minute leaves headroom after observed account throttling. Owners may lower workspace budgets. The optional economy model requires explicit configuration and cannot bypass platform limits. See [cost scenarios](../cost.md).

### D13. Index bilingual text and identifiers

Combine PostgreSQL `russian` and `simple` vectors in a generated column with a GIN index. This preserves literal identifiers alongside stemmed words. [Keyword retrieval](../../app/rag/retrieval/keyword.py) relaxes an empty strict match. Broad matches make ranking expensive [at 100,000 chunks](../benchmarks/performance.md).

### D14. Run the worker in Linux containers

Use Celery prefork in [Compose](../../docker-compose.yml). Windows developers can reproduce the worker environment without relying on native prefork support. Use `--pool=solo` only for local debugging. SeaweedFS implements the [S3 storage interface](../../app/providers/storage/base.py) so storage can be replaced independently.

### D15. Start with one model for all roles

Answers and streaming use the configured answer model. Rewriting, reranking, summaries and judging use the utility model. Both default to MiniMax-M3.1-Flash with medium effort. The [development comparison](../../benchmarks/README.md) found no clear gain at high effort. A shared judge and generator may share biases. Human calibration is pending. Live batches require an appropriate account and explicit budget.

### D16. Separate protocol support from provider redundancy

The [factory](../../app/providers/llm/factory.py) supports Anthropic-compatible and OpenAI-compatible endpoints. Two models on one account share failure modes. An independent fallback needs its own configured endpoint, credentials and data approval. The default chain is empty. [Switching](../../app/providers/llm/fallback.py) stops once streaming has begun.

### D17. Validate model JSON locally

[Generate JSON](../../app/rag/generation.py) by supplying a schema, parsing the reply, validating with Pydantic and allowing one correction. Optional retrieval steps can degrade. A judge failure leaves missing scores. Schema validity alone cannot establish factual accuracy.

### D18. Treat external processing as disclosure

Real providers receive document text, queries and possibly history. Use approved data and fictional demos. The [security guide](../security.md) describes the boundaries and the consequences of enabling another provider. The demo overrides all model roles and clears provider keys.

## Evaluation decisions

Use [document and quote labels](../../datasets/eval/v1/questions.jsonl) so splitting experiments can change chunk IDs. Keep the mini corpus for iteration and reserve 40 Beacon questions for the final comparison. Use paired resampling by question and record settings, dataset and code digests. [The report](../evaluation-report.md) distinguishes dev observations from untested hypotheses.
