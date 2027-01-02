import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Download, ThumbsDown, ThumbsUp } from 'lucide-react'
import type { Live } from './api/live'
import { useHub } from './hub'
import { csv, dailyUsage, dates, type Daily } from './stats'
import type { Analytics, Usage } from './types'
import { Cards, countFiles, ErrorBox, formatSize, Loading, number } from './ui'

function money(usd: number | string) {
  const amount = Number(usd)
  if (amount > 0 && amount < 0.0001) return '< $0,0001'
  return '$' + amount.toLocaleString('ru', { maximumFractionDigits: 4 })
}
function dayLabel(day: string) {
  return new Date(day).toLocaleDateString('ru', { day: 'numeric', month: 'short', timeZone: 'UTC' })
}
function download(rows: Daily) {
  const url = URL.createObjectURL(new Blob([csv(rows)], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.download = 'knowledgehub-' + rows[0].day + '-' + rows.at(-1)!.day + '.csv'
  link.href = url
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

const series = { calls: 'Вызовы моделей', replies: 'Ответы в чатах', usd: 'Расходы' }
type Series = keyof typeof series
function Chart({ rows }: { rows: Daily }) {
  const [key, setKey] = useState<Series>('calls')
  const [day, select] = useState('')
  const max = Math.max(...rows.map((r) => r[key]))
  const current = rows.find((r) => r.day === day) ?? rows.at(-1)!
  const label = (r: Daily[number]) =>
    dayLabel(r.day) + ' · ' + (key === 'usd' ? money(r.usd) : number(r[key]))
  return (
    <section className="panel stack">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3>По дням · UTC</h3>
        <select
          className="w-auto"
          aria-label="График"
          value={key}
          onChange={(e) => setKey(e.target.value as Series)}
        >
          {Object.entries(series).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </div>
      {max ? (
        <>
          <strong className="text-teal tabular-nums">{label(current)}</strong>
          <div
            className="daily-chart"
            role="group"
            aria-label={series[key]}
            onKeyDown={(e) => {
              if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
              e.preventDefault()
              const dx = e.key === 'ArrowRight' ? 1 : -1
              const buttons = e.currentTarget.querySelectorAll('button')
              const index = Array.from(buttons).findIndex((b) => b === e.target)
              buttons[index + dx]?.focus()
            }}
          >
            {rows.map((r) => (
              <button
                key={r.day}
                title={label(r)}
                aria-label={label(r)}
                aria-pressed={current === r}
                tabIndex={current === r ? 0 : -1}
                onMouseEnter={() => select(r.day)}
                onFocus={() => select(r.day)}
                onClick={() => select(r.day)}
              >
                <span style={{ height: (r[key] / max) * 100 + '%', minHeight: r[key] ? 4 : 0 }} />
              </button>
            ))}
          </div>
          <div className="hint flex justify-between">
            <span>{dayLabel(rows[0].day)}</span>
            <span>{dayLabel(rows.at(-1)!.day)}</span>
          </div>
        </>
      ) : (
        <p className="hint my-auto py-6">
          {key === 'usd' ? 'За период расходов нет.' : 'Нет данных за этот период.'}
        </p>
      )}
    </section>
  )
}

const labels: Record<string, string> = {
  answered: 'Ответ дан',
  insufficient_context: 'Недостаточно данных',
  incomplete: 'Ответ обрезан',
  failed: 'Ошибка',
  cancelled: 'Остановлено',
  generating: 'В работе',
}
function Quality({ data }: { data: Analytics }) {
  const counts: Record<string, number> = {}
  for (const chat of data.chats) {
    for (const [k, v] of Object.entries(chat.replies)) counts[k] = (counts[k] || 0) + v
  }
  return (
    <section className="panel stack">
      <h3>Ответы в чатах</h3>
      <p className="hint">
        Только сохранённые диалоги. Разовые вопросы не входят в эти статусы и оценки.
      </p>
      {!data.chats.length && <span className="text-muted">Пока нет ответов в чатах</span>}
      {Object.entries(counts).map(([k, v]) => (
        <div key={k} className="flex justify-between gap-2">
          <span>{labels[k] || k}</span>
          <strong>{number(v)}</strong>
        </div>
      ))}
      <div className="mt-auto flex flex-wrap items-center gap-2 border-t border-line pt-4">
        <ThumbsUp className="text-teal" /> {number(data.feedback.positive)} полезно
        <ThumbsDown className="ml-2 text-muted" /> {number(data.feedback.negative)} не помогло
      </div>
    </section>
  )
}

function Quotas({ usage, storage }: { usage: Usage; storage: Analytics['storage'] }) {
  const free = storage.max_documents - storage.documents
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <section className="panel stack">
        <h3>Бюджет</h3>
        {(['day', 'month'] as const).map((key) => {
          const period = usage.budget[key]
          const title = key === 'day' ? 'Сегодня' : 'В этом месяце'
          const limit = Number(period.limit_usd)
          return (
            <div key={key}>
              <div className="flex flex-wrap justify-between gap-2">
                <strong>{title}</strong>
                <span>
                  {money(period.spent_usd)} из {money(limit)}
                </span>
              </div>
              <progress
                aria-label={title}
                className="mt-2 w-full"
                max={limit || 1}
                value={Math.min(Number(period.spent_usd), limit)}
              />
              {period.status !== 'ok' && (
                <span className="tag waiting mt-2">
                  {period.status === 'warning' ? 'Израсходовано от 80%' : 'Лимит исчерпан'}
                </span>
              )}
            </div>
          )
        })}
        <p className="hint">Зарезервировано {money(usage.budget.reserved_usd)}</p>
      </section>
      <section className="panel stack">
        <h3>Хранилище сейчас</h3>
        <div>
          <div className="flex flex-wrap justify-between gap-2">
            <strong>Документы</strong>
            {number(storage.documents)} из {number(storage.max_documents)}
          </div>
          <progress
            aria-label="Лимит документов"
            className="mt-2 w-full"
            max={storage.max_documents || 1}
            value={storage.documents}
          />
        </div>
        <div>
          <div className="flex flex-wrap justify-between gap-2">
            <strong>Объём</strong>
            {formatSize(storage.size_bytes)} из {formatSize(storage.max_size_bytes)}
          </div>
          <progress
            aria-label="Объём"
            className="mt-2 w-full"
            max={storage.max_size_bytes || 1}
            value={storage.size_bytes}
          />
        </div>
        {storage.documents >= storage.max_documents * 0.9 && (
          <p className="text-sm font-medium text-amber-800">
            {free > 0
              ? 'До лимита можно загрузить ещё ' + countFiles(free) + '.'
              : 'Лимит документов исчерпан.'}
          </p>
        )}
        {storage.size_bytes >= storage.max_size_bytes * 0.9 && (
          <p className="text-sm font-medium text-amber-800">
            Свободно {formatSize(Math.max(0, storage.max_size_bytes - storage.size_bytes))}.
          </p>
        )}
      </section>
    </div>
  )
}

export function Activity({ api }: { api: Live }) {
  const { workspace } = useHub()
  const [days, setDays] = useState(30)
  const range = dates(days)
  const period = new URLSearchParams({ from: range[0], to: range.at(-1)! })
  const totals = useQuery({
    queryKey: ['usage', workspace.id, period.toString()],
    queryFn: () => api.usage(period),
    staleTime: 0,
  })
  const stats = useQuery({
    queryKey: ['analytics', workspace.id, period.toString()],
    queryFn: () => api.analytics(period),
    staleTime: 0,
  })
  const usage = totals.data
  const data = stats.data
  const rows = usage && data ? dailyUsage(range, usage, data) : null
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="period-picker" role="group" aria-label="Период">
          {[7, 30, 90].map((n) => (
            <button key={n} aria-pressed={days === n} onClick={() => setDays(n)}>
              {n} дней
            </button>
          ))}
        </div>
        <button
          className="secondary"
          disabled={
            !rows || totals.isFetching || stats.isFetching || totals.isError || stats.isError
          }
          onClick={() => rows && download(rows)}
        >
          <Download /> Скачать CSV
        </button>
      </div>
      <ErrorBox error={totals.error || stats.error} />
      {(totals.isPending || stats.isPending) && <Loading />}
      {usage && (
        <Cards
          entries={{
            'Вызовы моделей': usage.total.calls,
            'Входные токены': usage.total.input_tokens,
            'Выходные токены': usage.total.output_tokens,
            Расходы: money(usage.total.cost_usd),
          }}
        />
      )}
      {rows && data && (
        <div className="grid gap-4 lg:grid-cols-[1.6fr_1fr]">
          <Chart rows={rows} />
          <Quality data={data} />
        </div>
      )}
      {usage && data && <Quotas usage={usage} storage={data.storage} />}
      {data && (
        <details className="panel">
          <summary>Задержка операций · p50 и p95</summary>
          {!data.operations.length && (
            <p className="hint mt-4">Нет операций с измеренным временем.</p>
          )}
          <div className="mt-3 max-h-80 divide-y divide-line overflow-auto">
            {data.operations.toReversed().map((op, i) => (
              <div key={i} className="flex flex-wrap justify-between gap-2 py-3 text-sm">
                <span>
                  {dayLabel(op.day)} · {op.model} · {op.operation} · {number(op.calls)} выз.
                </span>
                <strong>
                  p50 {number(Math.round(op.latency_p50_ms))} мс · p95{' '}
                  {number(Math.round(op.latency_p95_ms))} мс
                </strong>
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  )
}
