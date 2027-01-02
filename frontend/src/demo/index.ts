import type {
  Answer,
  Chat,
  Chunk,
  Diagnostic,
  Doc,
  Hit,
  Message,
  Metric,
  Question,
  Run,
  Search,
  StreamUpdate,
  Summary,
  Workspace,
} from '../types'

const files = import.meta.glob<string>('./corpus/*.md', {
  query: '?raw',
  import: 'default',
  eager: true,
})
export const sample: Workspace = {
  id: 'demo',
  name: 'Орбита',
  role: 'owner',
  data_recipients: [],
  embedding_model: 'Локальный деморежим',
  settings: {
    chunk_strategy: 'structure',
    chunk_size: 512,
    chunk_overlap: 64,
    context_top_k: 5,
    retrieval_top_k: 20,
    search_mode: 'keyword',
    citations_required: true,
    query_rewriting_enabled: false,
    reranking_enabled: false,
    graph_retrieval: false,
    multi_query_enabled: false,
    agentic_retrieval: false,
    adaptive_retrieval: false,
    semantic_cache_enabled: false,
  },
}
const examples = [
  ['Срок действия JWT', 'Как долго действует JWT access token?'],
  ['Лимиты запросов API', 'Сколько запросов API на тарифе Standard?'],
  ['Регламент отката', 'Как выполняется откат?'],
  ['Ошибка ORB-5030', 'Что означает ошибка ORB-5030?'],
  ['Удалённая работа', 'Сколько дней можно работать из другой страны?'],
]
function terms(input: string) {
  const words = input.toLowerCase().match(/[\p{L}\d]+(?:-\d+)?/gu) || []
  return [
    ...new Set(
      words
        .filter(
          (w) =>
            w.length >= 3 &&
            ![
              'как',
              'какой',
              'какие',
              'что',
              'когда',
              'где',
              'для',
              'сколько',
              'можно',
              'нужно',
              'это',
              'есть',
              'the',
              'what',
              'how',
              'does',
              'при',
              'или',
              'наша',
              'про',
            ].includes(w),
        )
        .map((w) => (/^[а-яё]{6,}$/.test(w) ? w.slice(0, 5) : w)),
    ),
  ]
}
function split(text: string): Chunk[] {
  const chunks: Chunk[] = []
  let title = ''
  for (const paragraph of text.split(/\r?\n\s*\r?\n/)) {
    if (/^#+ /.test(paragraph) && !paragraph.trim().includes('\n')) {
      title = paragraph.replace(/^#+ /, '').trim()
      continue
    }
    for (let i = 0; i < paragraph.length; i += 1600) {
      const content = paragraph.slice(i, i + 1600).trim()
      if (content)
        chunks.push({
          id: crypto.randomUUID(),
          chunk_index: chunks.length,
          content,
          section_title: title || null,
          page_number: null,
          token_count: Math.ceil(content.length / 4),
        })
    }
  }
  return chunks
}
export class Demo {
  readonly demo = true
  private docs: Doc[] = []
  private parts = new Map<string, Chunk[]>()
  private history: Chat[] = []
  private turns = new Map<string, Message[]>()
  private questions = new Map<string, Question>()
  constructor() {
    for (const [path, text] of Object.entries(files)) this.add(path.split('/').pop()!, text)
    for (const [title, question] of examples) {
      const chat = { id: crypto.randomUUID(), title }
      this.history.push(chat)
      const result = this.answer({ question, filters: {} })
      this.turns.set(chat.id, this.pair(question, result, 1))
    }
  }
  private add(filename: string, text: string) {
    const chunks = split(text)
    if (!chunks.length) throw new Error('В документе нет текста для поиска.')
    const doc = {
      id: crypto.randomUUID(),
      filename,
      format: filename.endsWith('.md') ? 'markdown' : 'txt',
      searchable: true,
      status: 'ready',
      created_at: new Date().toISOString(),
      size_bytes: new Blob([text]).size,
    }
    this.docs.unshift(doc)
    this.parts.set(doc.id, chunks)
    return doc
  }
  async documents() {
    return [...this.docs]
  }
  async chunks(id: string) {
    return this.parts.get(id) || []
  }
  async upload(file: File) {
    if (!/\.(md|txt)$/i.test(file.name) || file.size > 1024 * 1024)
      throw new Error('Для демо выберите TXT или MD до 1 МБ.')
    if (this.docs.some((d) => d.filename === file.name))
      throw new Error('Файл с таким именем уже есть.')
    return this.add(file.name, await file.text())
  }
  async deleteDoc(id: string) {
    this.docs = this.docs.filter((d) => d.id !== id)
    this.parts.delete(id)
  }
  async chats() {
    return [...this.history]
  }
  async createChat(title: string) {
    const chat = { id: crypto.randomUUID(), title }
    this.history.unshift(chat)
    this.turns.set(chat.id, [])
    return chat
  }
  async deleteChat(id: string) {
    this.history = this.history.filter((c) => c.id !== id)
    this.turns.delete(id)
  }
  async rename(id: string, title: string) {
    const updated = { id, title }
    this.history = this.history.map((c) => (c.id === id ? updated : c))
    return updated
  }
  async messages(id: string) {
    return structuredClone(this.turns.get(id) || [])
  }

  private find({ query, filters, top_k }: Search) {
    const words = terms(query)
    const hits: Hit[] = []
    for (const doc of this.docs) {
      if (filters.document_ids && !filters.document_ids.includes(doc.id)) continue
      if (filters.filename && filters.filename !== doc.filename) continue
      for (const chunk of this.parts.get(doc.id)!) {
        const section = chunk.section_title?.toLowerCase() || ''
        const body = chunk.content.toLowerCase()
        const score =
          words.reduce((n, w) => n + (section.includes(w) ? 3 : body.includes(w) ? 1 : 0), 0) +
          (section && query.toLowerCase().startsWith(section.split(' ').slice(0, 2).join(' '))
            ? 2
            : 0)
        if (score)
          hits.push({
            ...chunk,
            document_id: doc.id,
            chunk_id: chunk.id,
            filename: doc.filename,
            score,
            rank: 0,
            ranks: {},
          })
      }
    }
    return hits
      .sort((a, b) => b.score - a.score)
      .slice(0, top_k)
      .map((hit, i) => ({ ...hit, rank: i + 1, ranks: { keyword: i + 1 } }))
  }
  async search(body: Search) {
    return { items: this.find(body), degraded: [] }
  }
  async retrieve(body: Run): Promise<Diagnostic> {
    const t = performance.now()
    const items = this.find(body)
    return {
      items,
      degraded: [],
      top_k: body.top_k,
      search_mode: 'keyword',
      timings_ms: { total: performance.now() - t },
      rewritten_query: null,
      additional_queries: [],
      strategy_steps: [],
      graph: [],
      exact_fallback: false,
    }
  }
  private answer(body: Question): Answer {
    const [hit] = this.find({ query: body.question, top_k: 1, filters: body.filters })
    const message_id = crypto.randomUUID()
    this.questions.set(message_id, body)
    return {
      message_id,
      status: hit ? 'answered' : 'insufficient_context',
      latency_ms: 0,
      degraded: [],
      answer: hit
        ? hit.content + ' [1]'
        : 'В выбранных документах не нашлось подходящего фрагмента. Попробуйте указать ключевые слова из текста.',
      sources: hit
        ? [
            {
              source_id: 1,
              filename: hit.filename,
              document_id: hit.document_id,
              chunk_id: hit.chunk_id,
              section: hit.section_title,
              excerpt: hit.content,
              page: null,
            },
          ]
        : [],
    }
  }
  private pair(question: string, result: Answer, position: number): Message[] {
    return [
      {
        role: 'user',
        id: crypto.randomUUID(),
        content: question,
        position,
        status: 'sent',
        sources: [],
        variant: 1,
      },
      {
        role: 'assistant',
        id: result.message_id,
        position: position + 1,
        content: result.answer,
        status: result.status,
        sources: result.sources,
        variant: 1,
      },
    ]
  }
  async ask(id: string | null, body: Question, update: StreamUpdate, signal: AbortSignal) {
    const result = this.answer(body)
    for (let i = 0; i < result.answer.length; i += 14) {
      await new Promise((resolve) => setTimeout(resolve, 22))
      signal.throwIfAborted()
      update(result.answer.slice(0, i + 14), '')
    }
    const list = id ? this.turns.get(id) : undefined
    if (list) list.push(...this.pair(body.question, result, (list.at(-1)?.position ?? 0) + 1))
    return result
  }
  private message(id: string) {
    return [...this.turns.values()].flat().find((m) => m.id === id)!
  }
  async feedback(id: string, rating: number) {
    this.message(id).feedback = { rating }
  }
  async review(id: string, correction?: string) {
    const m = this.message(id)
    if (
      correction &&
      [...correction.matchAll(/\[(\d+)\]/g)].some(
        (match) => !m.sources.some((s) => s.source_id === Number(match[1])),
      )
    )
      throw new Error('Используйте только ссылки из ответа.')
    m.reviewed_content = correction
    m.reviewed_at = new Date().toISOString()
  }
  async regenerate(id: string) {
    const original = this.message(id)
    const result = this.answer(this.questions.get(id)!)
    const list = [...this.turns.values()].find((l) => l.includes(original))!
    const index = list.findLastIndex((m) => m.position === original.position)
    list.splice(index + 1, 0, {
      ...this.pair('', result, original.position - 1)[1],
      variant: list[index].variant + 1,
    })
    return result
  }
  async summary(metric: Metric): Promise<Summary> {
    const by_format: Record<string, number> = {}
    for (const d of this.docs) {
      const parts = this.parts.get(d.id)!
      const count = {
        documents: 1,
        chunks: parts.length,
        tokens: parts.reduce((s, p) => s + p.token_count, 0),
        bytes: d.size_bytes,
      }[metric]
      by_format[d.format] = (by_format[d.format] || 0) + count
    }
    return { by_format, metric, total: Object.values(by_format).reduce((a, b) => a + b, 0) }
  }
  stats() {
    const replies = [...this.turns.values()].flat().filter((m) => m.role === 'assistant')
    return [
      this.docs.length,
      this.history.length,
      replies.length,
      replies.filter((m) => m.feedback?.rating === 1).length,
    ]
  }
}
