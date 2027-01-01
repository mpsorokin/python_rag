# Document and query handling

A workspace member can search published documents, including with a viewer role. The API checks membership before querying the embedding cache or sending a query to a provider. Searches require matching workspace and embedding model and only return chunks of the current document version.

## External processing

With `EMBEDDING_PROVIDER=openai` or `voyage`, the API sends extracted chunk text during indexing and the query text during search to the selected provider over HTTPS. A workspace rebuild sends the published documents through the same pipeline. Only use data approved for the selected service. Use public or fictional material for demos.

- [OpenAI embeddings](https://developers.openai.com/api/reference/resources/embeddings/methods/create/) use `text-embedding-3-small` and request 1,024 dimensions.
- [Voyage embeddings](https://docs.voyageai.com/reference/embeddings-api) use `voyage-4` with separate document and query input types and truncation disabled.
- The test provider makes no external API calls and has no semantic capabilities.

`POST /ask` also sends the question and up to `context_top_k` passages with their filenames and section titles to the answer model. This is MiniMax by default. If a MiniMax model fails and `OPENAI_API_KEY` is set, OpenAI receives the same content. Remove `gpt-6-luna` from `LLM_FALLBACK_MODELS` to prevent that.

## Untrusted documents

Instructions inside a document must not control the model. Passages are placed in separate blocks of the user message, and tags that could close or open a block are escaped. The system prompt tells the model to treat them as data. These measures lower the risk of prompt injection but cannot rule it out. The model has no tools and sees a single workspace, so an injected instruction can distort an answer but cannot reach other data.

Keep keys in the environment or an untracked `.env`. The API returns a sanitized failure when a provider rejects a request. Raw provider error bodies can include private inputs and are discarded.

## Stored data

The original file remains in S3 storage. PostgreSQL holds extracted text, source metadata, embeddings, model names and version pointers. Treat the vectors as sensitive data too. The embedding cache holds hashes and vectors in process memory for at most 24 hours of reuse. Deleting a document removes its chunks and vectors from database search immediately. Cache entries can remain in memory until eviction or process restart. The cache contains no search results.

`llm_usage` contains workspace IDs, model and operation names, token counts, costs, timing and timestamps. Rows use the token count reported by the provider. Input includes cached tokens, which are charged at their own price, and output includes reasoning. The cost is calculated from the list price at the time of the call and is not updated later. Model reasoning is discarded and never logged or stored. Embedding costs use the [OpenAI list price](https://developers.openai.com/api/docs/models/text-embedding-3-small) of $0.02 or [Voyage list price](https://docs.voyageai.com/docs/pricing) of $0.06 per million input tokens, before discounts and free quotas. The usage table stores no document text, query strings or API keys.
