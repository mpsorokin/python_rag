import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowRight, FileText, Play, Search as SearchIcon } from 'lucide-react'
import { useHub } from './hub'
import { localMode } from './orbita'
import { OrbitaAudit } from './OrbitaAudit'
import {
  admin,
  modes,
  type Diagnostic,
  type Mode,
  type Results,
  type Run,
  type Search,
} from './types'
import { ErrorBox, Loading, Page, Tabs } from './ui'

function Hits({ data, other }: { data: Results; other?: Diagnostic }) {
  const { docs, openDoc } = useHub()
  return (
    <div className="grid gap-3">
      {!!data.degraded.length && (
        <p className="text-amber-800">Пропущены этапы — {data.degraded.join(', ')}</p>
      )}
      {data.items.map((hit) => {
        const doc = docs.find((d) => d.id === hit.document_id)
        const matching = other?.items.find((i) => i.chunk_id === hit.chunk_id)
        const ranks = Object.entries(hit.ranks).filter(([, rank]) => rank != null)
        return (
          <article className="panel min-w-0" key={hit.chunk_id}>
            <div className="flex items-center gap-2">
              <span className="tag">#{hit.rank}</span>
              <button
                className="link flex min-w-0 items-center gap-1"
                disabled={!doc}
                onClick={() => doc && openDoc(doc)}
              >
                <FileText size={15} />
                <span className="truncate">{hit.filename}</span>
              </button>
            </div>
            <p className="mt-3 text-xs text-muted">
              {hit.section_title} {hit.page_number ? ' · с. ' + hit.page_number : ''}
            </p>
            <p className="my-2 leading-relaxed whitespace-pre-wrap">{hit.content}</p>
            <p className="text-xs leading-relaxed text-muted">
              Score {Number(hit.score.toPrecision(4))}{' '}
              {ranks.map(([stage, rank]) => ' · ' + stage + ' #' + rank)}{' '}
              {other && ' · В другом запуске ' + (matching ? '#' + matching.rank : 'нет')}
            </p>
          </article>
        )
      })}
      {!data.items.length && (
        <p className="panel text-muted">Нет совпадений. Попробуйте другие ключевые слова.</p>
      )}
    </div>
  )
}
function QueryForm({
  submit,
  busy,
  children,
}: {
  submit: (v: Search) => void
  busy: boolean
  children?: React.ReactNode
}) {
  const { docs, api } = useHub()
  return (
    <form
      className="panel stack mb-6"
      onSubmit={(e) => {
        e.preventDefault()
        const data = new FormData(e.currentTarget)
        const query = String(data.get('query')).trim()
        const id = String(data.get('doc') || '')
        if (query)
          submit({
            query,
            top_k: Number(data.get('top') || 5),
            filters: id ? { document_ids: [id] } : {},
          })
      }}
    >
      <label>
        Запрос
        <input
          name="query"
          placeholder={api.demo ? 'Например, время реакции SEV1' : 'Введите слова или фразу'}
          maxLength={32768}
          required
        />
      </label>
      <div className="flex flex-wrap items-end gap-3">
        <label className="min-w-0 flex-1">
          Источник
          <select name="doc">
            <option value="">Все документы</option>
            {docs
              .filter((d) => d.searchable)
              .map((d) => (
                <option key={d.id} value={d.id}>
                  {d.filename}
                </option>
              ))}
          </select>
        </label>
        {!children && (
          <label className="w-24">
            Top K<input name="top" type="number" defaultValue={5} min={1} max={100} required />
          </label>
        )}
      </div>
      {children}
      <button className="primary self-start" disabled={busy}>
        <SearchIcon />
        {children ? 'Сравнить' : 'Найти фрагменты'}
      </button>
    </form>
  )
}
export function SearchPage() {
  const { api } = useHub()
  const results = useMutation({ mutationFn: (body: Search) => api.search(body) })
  return (
    <Page title="Поиск по документам" subtitle="Найдите подходящие фрагменты без генерации ответа.">
      <QueryForm submit={results.mutate} busy={results.isPending} />
      <ErrorBox error={results.error} />
      {results.isPending && <Loading />}
      {results.data && <Hits data={results.data} />}
    </Page>
  )
}
const flags = {
  reranking_enabled: 'Ранжирование',
  query_rewriting_enabled: 'Переформулировка',
  multi_query_enabled: 'Несколько запросов',
  graph_retrieval: 'Расширение по графу',
  agentic_retrieval: 'Выбор стратегии',
}
function Diagnostics({ run, other }: { run: Diagnostic; other?: Diagnostic }) {
  const info = [run.rewritten_query, ...run.additional_queries, ...run.strategy_steps].filter(
    Boolean,
  )
  return (
    <>
      <h3 className="mb-2">
        {modes[run.search_mode]} · Top {run.top_k}
      </h3>
      <p className="mb-3 text-sm text-muted">
        {Object.entries(run.timings_ms)
          .map(([k, t]) => (k === 'total' ? 'Всего' : k) + ' ' + t.toFixed(2) + ' мс')
          .join(' · ')}
      </p>
      {run.exact_fallback && <p className="hint">Использован точный поиск</p>}
      {!!info.length && <p className="hint mb-3">{info.join(' · ')}</p>}
      {!!run.graph.length && (
        <details className="panel mb-3">
          <summary>Совместные упоминания · {run.graph.length}</summary>
          {run.graph.map((edge, i) => (
            <p key={i}>
              {edge.source} ↔ {edge.target}
            </p>
          ))}
        </details>
      )}
      <Hits data={run} other={other} />
    </>
  )
}
function Compare() {
  const { api, workspace } = useHub()
  const [runs, setRuns] = useState<Run[]>(
    [5, 10].map((k, i) => ({
      query: '',
      filters: {},
      top_k: k,
      options:
        workspace.role === 'owner' && !api.demo
          ? {
              search_mode: i ? 'hybrid' : 'keyword',
              ...Object.fromEntries(Object.keys(flags).map((key) => [key, false])),
            }
          : undefined,
    })),
  )
  const comparison = useMutation({
    mutationFn: async (body: Search) =>
      Promise.allSettled(
        runs.map((run) => api.retrieve({ ...run, query: body.query, filters: body.filters })),
      ),
  })
  function edit(index: number, patch: Partial<Run>) {
    setRuns(runs.map((r, i) => (i === index ? { ...r, ...patch } : r)))
  }
  return (
    <>
      <QueryForm submit={comparison.mutate} busy={comparison.isPending}>
        <div className="grid gap-3 sm:grid-cols-2">
          {runs.map(({ top_k, options }, i) => (
            <fieldset className="grid min-w-0 content-start gap-3 rounded-xl bg-canvas p-4" key={i}>
              <h3>Вариант {i ? 'B' : 'A'}</h3>
              {options && (
                <label>
                  Метод
                  <select
                    value={options.search_mode}
                    onChange={(e) =>
                      edit(i, { options: { ...options, search_mode: e.target.value as Mode } })
                    }
                  >
                    {Object.entries(modes).map(([key, title]) => (
                      <option key={key} value={key}>
                        {title}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <label>
                Top K
                <input
                  aria-label={'Top K ' + (i ? 'B' : 'A')}
                  type="number"
                  min={1}
                  max={100}
                  value={top_k || ''}
                  required
                  onChange={(e) => edit(i, { top_k: Number(e.target.value) })}
                />
              </label>
              {options &&
                (Object.keys(flags) as (keyof typeof flags)[]).map((k) => (
                  <label key={k} className="check">
                    <input
                      type="checkbox"
                      checked={!!options[k]}
                      onChange={(e) => edit(i, { options: { ...options, [k]: e.target.checked } })}
                    />
                    {flags[k]}
                  </label>
                ))}
            </fieldset>
          ))}
        </div>
        <p className="hint">
          {api.demo
            ? 'Демо сравнивает два размера выдачи по ключевым словам. Алгоритмы и этапы модели доступны владельцу после входа.'
            : 'Два запроса могут расходовать бюджет. Сравнивайте позиции, поскольку шкалы оценок различаются. Настройки пространства сохранятся без изменений.'}
        </p>
      </QueryForm>
      {comparison.isPending && <Loading />}
      {comparison.data && (
        <div className="grid gap-4 md:grid-cols-2">
          {comparison.data.map((result, i) => {
            const other = comparison.data![1 - i]
            return (
              <div className="min-w-0" key={i}>
                <p className="mb-3 font-semibold text-teal">Вариант {i ? 'B' : 'A'}</p>
                {result.status === 'fulfilled' ? (
                  <Diagnostics
                    run={result.value}
                    other={other.status === 'fulfilled' ? other.value : undefined}
                  />
                ) : (
                  <ErrorBox error={result.reason} />
                )}
              </div>
            )
          })}
        </div>
      )}
    </>
  )
}
function Evaluations() {
  const { api, workspace, login } = useHub()
  const [id, setId] = useState('')
  const [input, setInput] = useState('')
  const start = useMutation({
    mutationFn: async () => (api.demo ? null : api.evaluate()),
    onSuccess: (r) => {
      if (r) {
        setId(r.id)
        setInput(r.id)
      }
    },
  })
  const report = useQuery({
    queryKey: ['report', workspace.id, id],
    queryFn: async () => {
      if (api.demo) return null
      const r = await api.report(id)
      if (r.workspace_id !== workspace.id) throw new Error('Эксперимент из другого пространства.')
      return r
    },
    enabled: !!id,
    refetchInterval: (q) =>
      ['queued', 'running'].includes(q.state.data?.status || '') ? 4000 : false,
  })
  return (
    <div className="stack">
      <div className="panel stack">
        <h3>Контрольный набор v1</h3>
        <p>
          Эксперимент keyword сравнивает поиск при разных размерах фрагментов, перекрытии и Top K на
          тестовом наборе проекта.
        </p>
        {api.demo ? (
          <button className="secondary self-start" onClick={login}>
            Войти для работы с экспериментами
            <ArrowRight />
          </button>
        ) : (
          admin(workspace) && (
            <>
              <p className="hint">
                Запуск в фоновой очереди без облачных моделей. Бюджет задания — $0.01.
              </p>
              <button
                className="primary self-start"
                disabled={start.isPending}
                onClick={() => start.mutate()}
              >
                <Play />
                Запустить keyword
              </button>
            </>
          )
        )}
        <ErrorBox error={start.error} />
      </div>
      {!api.demo && (
        <form
          className="panel stack"
          onSubmit={(e) => {
            e.preventDefault()
            if (id === input.trim()) report.refetch()
            else setId(input.trim())
          }}
        >
          <label>
            ID эксперимента
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              required
              pattern="[0-9a-fA-F\-]{36}"
              placeholder="UUID"
            />
          </label>
          <p className="hint">Сохраните идентификатор, чтобы открыть отчёт позже.</p>
          <button className="secondary self-start">Открыть отчёт</button>
        </form>
      )}
      <ErrorBox error={report.error || report.data?.error} />
      {id && report.isPending && <Loading />}
      {report.data && (
        <div className="panel">
          <h3>
            {report.data.status} · ${report.data.spent_usd}
          </h3>
          {report.data.results.map((r, i) => (
            <details key={i} className="mt-3 border-t border-line pt-3">
              <summary>
                {r.question_id} · {r.variant} · №{r.repetition}
              </summary>
              {Object.entries(r.metrics).map(([k, v]) => (
                <p key={k} className="hint">
                  {k} — {v ?? 'нет данных'}
                </p>
              ))}
            </details>
          ))}
        </div>
      )}
    </div>
  )
}
export function Lab() {
  const { workspace, api } = useHub()
  const audit = localMode && !api.demo && workspace.name === 'Орбита · База знаний'
  const [tab, setTab] = useState<'compare' | 'eval'>(audit ? 'eval' : 'compare')
  return (
    <Page title="Лаборатория" subtitle="Сравните выдачу и проверьте качество поиска.">
      <Tabs
        value={tab}
        options={{ compare: 'Сравнение поиска', eval: audit ? '200 вопросов' : 'Оценка качества' }}
        onChange={setTab}
      />
      {tab === 'compare' ? <Compare /> : audit ? <OrbitaAudit /> : <Evaluations />}
    </Page>
  )
}
