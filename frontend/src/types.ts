export type Role = 'owner' | 'admin' | 'member' | 'viewer'
export const roles = {
  owner: 'Владелец',
  admin: 'Администратор',
  member: 'Участник',
  viewer: 'Читатель',
}
export const modes = { keyword: 'По ключевым словам', vector: 'Векторный', hybrid: 'Гибридный' }
export type Mode = keyof typeof modes
export type Settings = {
  search_mode: Mode
  retrieval_top_k: number
  context_top_k: number
  chunk_strategy: 'structure' | 'sliding' | 'fixed'
  chunk_size: number
  chunk_overlap: number
  citations_required: boolean
  reranking_enabled: boolean
  query_rewriting_enabled: boolean
  graph_retrieval: boolean
  multi_query_enabled: boolean
  adaptive_retrieval: boolean
  agentic_retrieval: boolean
  semantic_cache_enabled: boolean
}
export type Workspace = {
  id: string
  name: string
  role: Role
  settings: Settings
  embedding_model: string
  data_recipients: string[]
}
export type User = { email: string; id: string; email_verified: boolean }
export type Member = { user_id: string; email: string; role: Role; email_verified: boolean }
export type Doc = {
  id: string
  filename: string
  format: string
  size_bytes: number
  status: string
  searchable: boolean
  created_at: string
}
export type Job = {
  status: string
  progress: number
  version: number
  error: { message: string; code: string } | null
}
export type Chunk = {
  id: string
  content: string
  section_title: string | null
  page_number: number | null
  chunk_index: number
  token_count: number
}
export type Source = {
  source_id: number
  document_id: string | null
  chunk_id: string | null
  excerpt: string
  section: string | null
  page: number | null
  filename: string
}
export type Chat = { id: string; title: string }
export type Message = {
  id: string
  role: 'user' | 'assistant'
  position: number
  variant: number
  content: string
  status: string
  sources: Source[]
  reviewed_content?: string | null
  reviewed_at?: string | null
  feedback?: { rating: number } | null
  usage?: { input_tokens: number; output_tokens: number } | null
}
export type Answer = {
  message_id: string
  answer: string
  status: string
  sources: Source[]
  usage?: Message['usage']
  degraded: string[]
  latency_ms: number
}
export type Filters = {
  document_ids?: string[]
  filename?: string
  section_title?: string
  page_number?: number
}
export type Question = { question: string; filters: Filters }
export type Hit = Omit<Chunk, 'id'> & {
  chunk_id: string
  document_id: string
  filename: string
  score: number
  rank: number
  ranks: Record<string, number | null>
}
export type Search = { query: string; top_k: number; filters: Filters }
export type Run = Search & {
  options?: Partial<
    Pick<
      Settings,
      | 'search_mode'
      | 'query_rewriting_enabled'
      | 'reranking_enabled'
      | 'multi_query_enabled'
      | 'graph_retrieval'
      | 'agentic_retrieval'
    >
  >
}
export type Results = { items: Hit[]; degraded: string[] }
export type Diagnostic = Results & {
  search_mode: Mode
  top_k: number
  timings_ms: Record<string, number>
  rewritten_query: string | null
  strategy_steps: string[]
  additional_queries: string[]
  exact_fallback: boolean
  graph: { source: string; target: string; chunk_id: string }[]
}
export type Metric = 'documents' | 'chunks' | 'bytes' | 'tokens'
export type Summary = { metric: Metric; total: number; by_format: Record<string, number> }
export type Budget = { limit_usd: string; spent_usd: string; status: string }
export type Usage = {
  total: { calls: number; input_tokens: number; output_tokens: number; cost_usd: string }
  budget: { day: Budget; month: Budget; reserved_usd: string }
  items: {
    day: string
    calls: number
    input_tokens: number
    output_tokens: number
    cost_usd: string
  }[]
}
export type Analytics = {
  feedback: { positive: number; negative: number }
  storage: { documents: number; max_documents: number; size_bytes: number; max_size_bytes: number }
  operations: {
    day: string
    operation: string
    model: string
    calls: number
    latency_p50_ms: number
    latency_p95_ms: number
  }[]
  chats: { day: string; replies: Record<string, number> }[]
}
export type Report = {
  id: string
  workspace_id: string
  status: string
  error: string | null
  spent_usd: string
  results: {
    variant: string
    question_id: string
    repetition: number
    metrics: Record<string, number | null>
  }[]
}
export type Audit = {
  id: string
  created_at: string
  action: string
  result: string
  actor_id: string | null
  request_id: string | null
  object_id: string | null
}
export const admin = (workspace: Workspace) => ['owner', 'admin'].includes(workspace.role)
export const processing = (doc: Doc) => !['ready', 'failed'].includes(doc.status)
export const metrics: Record<Metric, string> = {
  documents: 'документов',
  chunks: 'фрагментов',
  tokens: 'токенов',
  bytes: 'байтов',
}
export type StreamUpdate = (text: string, phase: string) => void
