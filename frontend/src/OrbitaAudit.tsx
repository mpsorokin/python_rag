import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronRight, FileText } from 'lucide-react'
import { useHub } from './hub'
import { orbita } from './orbita'
import { Loading, ErrorBox } from './ui'

type Question = {
  id: string
  question: string
  expected_answer: string
  evidence: { document: string; quote: string }[]
}
type Row = {
  id: string
  answer: string
  status: string
  supported: boolean[]
  ranks: Record<'hybrid' | 'keyword' | 'vector', (number | null)[]>
  latency_ms: number
  sources: { n: number; file: string; chunk: number }[]
}
type Audit = {
  questions: Question[]
  base: Row[]
  expanded: Row[]
  improved: Row[]
  advanced: Row[]
}
function covered(row: Row) {
  return row.supported.length > 0 && row.supported.every(Boolean)
}

function Trial({ row, title }: { row: Row; title: string }) {
  const { docs, openDoc } = useHub()
  const label =
    row.status === 'insufficient_context'
      ? 'Отказ'
      : covered(row)
        ? 'Все цитаты'
        : row.status === 'incomplete'
          ? 'Прерван'
          : 'Проверить'
  return (
    <section className="min-w-0 rounded-xl bg-canvas p-4 text-sm">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <strong>{title}</strong>
        <span className="tag">{label}</span>
      </div>
      <p className="mb-3 leading-relaxed whitespace-pre-wrap wrap-anywhere">{row.answer}</p>
      {row.sources.map((s) => {
        const doc = docs.find((d) => d.filename === s.file)
        return (
          <button
            key={s.n}
            disabled={!doc}
            className="link mb-1 block max-w-full truncate text-left text-xs"
            onClick={() => doc && openDoc(doc)}
          >
            [{s.n}] {s.file} · #{s.chunk + 1}
          </button>
        )
      })}
      <p className="hint mt-2">
        {row.latency_ms} мс ·{' '}
        {row.supported.length
          ? 'Позиции эталонов в гибридной выдаче ' +
            row.ranks.hybrid.map((r) => r ?? 'за топ-20').join(', ')
          : 'Источник ещё не загружен'}
      </p>
    </section>
  )
}

export function OrbitaAudit() {
  const { docs, openDoc } = useHub()
  const [query, setQuery] = useState('')
  const [comparison, setComparison] = useState('rag')
  const [filter, setFilter] = useState('all')
  const { data, error } = useQuery({
    queryKey: ['orbita-audit'],
    queryFn: () => orbita<Audit>('audit'),
  })
  if (error) return <ErrorBox error={error} />
  if (!data) return <Loading />
  const advanced = comparison === 'advanced'
  const original = comparison === 'corpus'
  const before = advanced ? data.improved : original ? data.base : data.expanded
  const after = advanced ? data.advanced : original ? data.expanded : data.improved
  const titles = advanced
    ? ['188 документов', '988 документов']
    : original
      ? ['150 документов', '188 документов']
      : ['RAG v1', 'RAG v2']
  const base = new Map(before.map((row) => [row.id, row]))
  const expanded = new Map(after.map((row) => [row.id, row]))
  const filtered = data.questions.filter((q) => {
    const row = expanded.get(q.id)!
    if (filter === 'review' && covered(row)) return false
    if (filter === 'lost' && (!covered(base.get(q.id)!) || covered(row))) return false
    if (filter === 'multi' && q.evidence.length < 2) return false
    if (filter === 'new' && !q.evidence.some((e) => e.document.startsWith('EXT-'))) return false
    if (
      filter === 'recovered' &&
      !(base.get(q.id)!.status === 'insufficient_context' && row.status === 'answered')
    )
      return false
    return [q.id, q.question, q.expected_answer, ...q.evidence.map((e) => e.document)]
      .join(' ')
      .toLowerCase()
      .includes(query.trim().toLowerCase())
  })
  const both = (r: Row) => r.supported.length === 2 && covered(r)
  const refused = (r: Row) => r.status === 'insufficient_context'
  const change = (predicate: (r: Row) => boolean) =>
    [before, after].map((rows) => rows.filter(predicate).length).join(' → ')
  const stats = !original
    ? [
        ['Все цитаты · из ' + before.length, change(covered)],
        ['Обе цитаты · из ' + before.filter((r) => r.supported.length === 2).length, change(both)],
        ['Отказы · из ' + before.length, change(refused)],
      ]
    : [
        [
          'Все цитаты · ' + titles[0],
          before.filter(covered).length + ' / ' + before.filter((r) => r.supported.length).length,
        ],
        ['Все цитаты · ' + titles[1], after.filter(covered).length + ' / ' + after.length],
        [
          'Оба источника',
          after.filter(both).length + ' / ' + after.filter((r) => r.supported.length === 2).length,
        ],
      ]
  return (
    <div className="stack">
      <select
        className="sm:max-w-sm"
        aria-label="Сравнить прогоны"
        value={comparison}
        onChange={(e) => setComparison(e.target.value)}
      >
        <option value="rag">RAG v1 и v2 · 188 документов</option>
        <option value="advanced">RAG v2 · 188 и 988 документов</option>
        <option value="corpus">Расширение базы · 150 и 188 документов</option>
      </select>
      <div className="grid gap-3 sm:grid-cols-3">
        {stats.map(([title, value]) => (
          <div key={title} className="panel">
            <div className="hint">{title}</div>
            <div className="mt-1 text-2xl font-semibold tracking-tight">{value}</div>
          </div>
        ))}
      </div>
      <p className="hint">
        Сохранённые прогоны Qwen3. Считаем ответы со ссылками на все эталонные фрагменты.
        Правильность формулировок проверяйте отдельно.{' '}
        {advanced
          ? 'Слева 188 документов, справа 988. В обоих прогонах те же вопросы по первым 188 файлам.'
          : original
            ? 'Для 20 вопросов источники появились во втором прогоне.'
            : 'Слева RAG v1, справа RAG v2. Вопросы и документы одинаковые.'}
      </p>
      <div className="flex flex-col gap-3 sm:flex-row">
        <input
          type="search"
          className="min-w-0 flex-1"
          aria-label="Поиск по вопросам"
          placeholder="Вопрос, код или документ"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <select
          aria-label="Набор вопросов"
          className="sm:max-w-56"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        >
          <option value="all">Все вопросы</option>
          <option value="recovered">Ответ вместо отказа</option>
          <option value="lost">Потерянные цитаты</option>
          <option value="review">Не хватает цитат</option>
          <option value="multi">Два источника</option>
          <option value="new">Новые документы</option>
        </select>
      </div>
      <div className="panel">
        <p className="hint mb-2">
          Найдено {filtered.length} из {data.questions.length}
        </p>
        {filtered.map((q) => (
          <details key={q.id} className="group border-t border-line">
            <summary className="flex cursor-pointer items-center gap-3 py-4 text-sm hover:text-teal">
              <ChevronRight className="shrink-0 group-open:rotate-90" size={16} />
              <span className="hidden text-xs text-muted sm:inline">{q.id}</span>
              <span className="grow font-medium">{q.question}</span>
              <span className="tag shrink-0">
                {expanded.get(q.id)!.supported.filter(Boolean).length} / {q.evidence.length}
              </span>
            </summary>
            <div className="mb-5 grid gap-3">
              {q.evidence.map((e) => {
                const doc = docs.find((d) => d.filename === e.document)
                return (
                  <div key={e.document} className="border-l-2 border-teal pl-3">
                    <button
                      className="link flex max-w-full items-center gap-2 text-left text-sm"
                      disabled={!doc}
                      onClick={() => doc && openDoc(doc)}
                    >
                      <FileText size={14} />
                      <span className="truncate">{e.document}</span>
                    </button>
                    <p className="mt-1 text-sm leading-relaxed">Эталон · {e.quote}</p>
                  </div>
                )
              })}
              <div className="grid gap-3 md:grid-cols-2">
                <Trial row={base.get(q.id)!} title={titles[0]} />
                <Trial row={expanded.get(q.id)!} title={titles[1]} />
              </div>
            </div>
          </details>
        ))}
      </div>
    </div>
  )
}
