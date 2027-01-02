# KnowledgeHub architecture

[Start the service](../README.md#getting-started) · [Decision records](adr/README.md) · [Threats and controls](security.md) · [Operations](deployment.md)

## Components

FastAPI serves interactive requests. Celery runs work that can outlive an HTTP connection. Both use the same domain services and provider adapters. PostgreSQL owns document visibility, authorization, job state and spending.

```mermaid
flowchart LR
    Client["Search Lab, Swagger UI or MCP bridge"] -->|REST or SSE| API["FastAPI"]
    API -->|auth, search, chat, usage| DB[("PostgreSQL + pgvector")]
    API -->|original files| S3[("S3 / SeaweedFS")]
    API -->|cache and limits| Redis[("Redis DB 1")]
    API -->|job IDs| Broker[("Redis DB 0")]
    Beat["Celery Beat"] -->|periodic tasks| Broker
    Broker --> Worker["Celery worker"]
    Broker -->|ocr queue| OCR["OCR worker"]
    OCR -->|English and Russian text| DB
    OCR -->|read scans| S3
    Worker -->|versions, jobs, evaluation| DB
    Worker -->|read and prune| S3
    Worker -->|progress and limits| Redis
    API -->|queries| Emb["Embedding provider"]
    Worker -->|chunks| Emb
    OCR -->|chunks| Emb
    API -->|rewrite, rerank, answer| LLM["LLM adapters"]
    Worker -->|summaries and evaluation| LLM
    Monitor["Internal Prometheus"] -->|bearer token| API
    API -->|OTLP| Jaeger
    Grafana --> Monitor
    Grafana --> Jaeger
```

[Compose](../docker-compose.yml) runs one Redis server with two logical databases by default. Its one-shot init service applies migrations, provisions the [database roles](security.md#database-roles-and-row-policies) and creates the bucket. [FastAPI lifespan](../app/main.py) owns long-lived clients. [Celery tasks](../app/workers/celery_app.py) bridge the broker to async services. The API can search previously indexed data during a Redis outage. New jobs need the broker to recover. [Monitoring](search-lab.md#monitoring) is an optional Compose overlay.

## Entity relationships

The graph shows the persistent tables and selected keys. A dotted relationship denotes an optional reference or a link outside the child's identity. The two edges between documents and versions represent ownership and publication.

```mermaid
erDiagram
    users ||--o{ refresh_tokens : authenticates
    users ||--o{ workspace_members : joins
    workspaces ||--o{ workspace_members : grants
    users |o..o{ documents : uploads
    workspaces ||--o{ documents : stores
    documents ||--o{ document_versions : owns
    documents |o..o| document_versions : publishes
    document_versions ||--o| ingestion_jobs : tracks
    document_versions ||--o{ document_chunks : contains
    users ||--o{ conversations : owns
    workspaces ||--o{ conversations : scopes
    conversations ||--o{ messages : orders
    messages ||--o{ message_sources : quotes
    messages ||--o| feedback : receives
    documents |o..o{ message_sources : identifies
    document_chunks |o..o{ message_sources : identifies
    workspaces ||--o{ llm_usage : incurs
    workspaces ||--o{ workspace_spend : aggregates
    workspaces ||--o{ budget_reservations : reserves
    workspaces ||--o{ evaluation_runs : funds
    evaluation_runs ||--o{ evaluation_results : records
    workspaces |o--o{ invitations : offers
    users |o--o{ invitations : sends
    workspace_members {
        uuid workspace_id PK,FK
        uuid user_id PK,FK
        string role
    }
    workspaces {
        uuid id PK
        string embedding_model
        int index_version
        int settings_version
    }
    documents {
        uuid id PK
        uuid workspace_id FK
        uuid current_version_id FK
    }
    document_chunks {
        uuid id PK
        uuid document_version_id FK
        int chunk_index
        vector embedding
        tsvector search_vector
    }
    evaluation_results {
        uuid run_id PK,FK
        string variant PK
        int repetition PK
        string question_id PK
    }
```

- **Access.** [Dependencies](../app/modules/workspaces/dependencies.py) check membership and role. A chat additionally requires its author. [Row policies](security.md#database-roles-and-row-policies) repeat both checks. The `audit_events` table has no foreign keys, so the diagram leaves it out. Composite foreign keys in [documents](../app/modules/documents/models.py) and [conversations](../app/modules/conversations/models.py) reject mismatched parents. These constraints do not filter reads.
- **Evidence.** A message source keeps a snapshot. Deletion sets the corresponding document or chunk ID to null. The excerpt survives until the conversation is deleted.
- **Evaluation.** The [runner](../app/modules/evaluations/runner.py) charges the requesting workspace and searches a separate memberless [index](../app/modules/evaluations/index.py) of the bundled corpus. Its versions have no ingestion jobs. Results survive index removal.

## Ingestion

```mermaid
sequenceDiagram
    participant U as Member
    participant A as API
    participant S as S3
    participant P as PostgreSQL
    participant Q as Redis broker
    participant W as Worker
    participant E as Embeddings
    U->>A: POST documents (multipart)
    A->>A: Check role, file type and size
    A->>S: Store original
    A->>P: Commit document, version and job
    A-->>U: 202 with document ID
    A->>Q: Dispatch job ID after response
    Q->>W: Deliver job ID
    W->>P: Claim attempt with renewable lease
    opt No completed split
        W->>S: Read original
        W->>W: Parse, normalize, split
        W->>P: Insert chunks by version and ordinal
    end
    loop Missing vectors
        W->>E: Embed batch
        W->>P: Check attempt and persist vectors
    end
    W->>P: Publish pointer, increment index_version, remove old chunks, mark ready
    U->>A: GET document status
    A-->>U: ready, searchable
```

The [upload service](../app/modules/documents/service.py) and broker do not share a transaction. Beat schedules recovery of unclaimed jobs. [Lease checks](../app/rag/jobs.py) fence stale workers. [Publication](../app/rag/ingestion.py) is one transaction. Failure leaves an earlier published version searchable. Repeating an interrupted provider call can still incur charges. The [workspace rebuild](../app/rag/reindex.py) stages all replacements and checks the original index revision before switching them together.

## Asking a question

This is the default hybrid path on a cache miss. The [offline demonstration](defense.md) takes only the keyword branch.

```mermaid
sequenceDiagram
    participant U as Client
    participant A as API
    participant R as Retrieval
    participant P as PostgreSQL
    participant E as Embeddings
    participant L as LLM
    U->>A: POST ask or chat message
    A->>P: Authenticate, check membership and chat ownership
    A->>R: Question, filters, bounded history
    R->>P: Read model and current revisions
    opt History or rewrite enabled
        R->>L: Resolve references and rewrite
    end
    par Vector branch
        R->>E: Embed query
        R->>P: Filtered cosine search
    and Keyword branch
        R->>P: Filtered full-text search
    end
    R->>R: Merge by reciprocal rank
    opt Reranking enabled and multiple hits
        R->>L: Rank candidate IDs
    end
    R-->>A: Ranked passages and degraded stages
    A->>A: Deduplicate and fit context
    alt No sources
        A-->>U: insufficient_context
    else Sources available
        A->>L: Original question and numbered sources
        L-->>A: Text and usage
        A->>A: Detect refusal and check citation IDs
        A-->>U: Verified result or refusal
    end
```

[Retrieval](../app/rag/retrieval/service.py) checks the model for vector and hybrid modes. SQL limits both branches to the workspace, its embedding model and published versions. Each parallel branch has its own session. An optional step that fails can leave the original query or ranking intact. The response names that step in `degraded`.

[ContextBuilder](../app/rag/context.py) selects up to five passages by default. Documents may use spare history capacity. [RagPipeline](../app/rag/pipeline.py) checks the answer cache **after** retrieval. [Budget reservations](../app/modules/usage/budget.py) precede paid calls. A citation proves the passage was supplied to the model. Semantic support is a separate [evaluation](evaluation-report.md).

For [SSE](../app/api/streaming.py), treat tokens as provisional and replace them with the final `completed` payload. A stream can end with an error after HTTP 200. [Chat](../app/modules/conversations/service.py) persists the turn, variants and source snapshots. A standalone ask does not create chat history.
