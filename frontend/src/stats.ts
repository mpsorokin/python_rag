import type { Analytics, Answer, Usage } from './types.ts'

// Keep only totals in the current workspace view, including one-off questions.
export const emptyStats = { replies: 0, cited: 0, missing: 0, tokens: 0, ms: 0 }
export type SessionStats = typeof emptyStats
export function addAnswer(prev: SessionStats, answer: Answer): SessionStats {
  return {
    replies: prev.replies + 1,
    cited: prev.cited + Number(answer.sources.length > 0),
    missing: prev.missing + Number(answer.status === 'insufficient_context'),
    tokens: prev.tokens + (answer.usage?.input_tokens || 0) + (answer.usage?.output_tokens || 0),
    ms: prev.ms + answer.latency_ms,
  }
}

export function dates(days: number, now = new Date()) {
  const end = now.getTime()
  return Array.from({ length: days }, (_, i) =>
    new Date(end - (days - i - 1) * 86400000).toISOString().slice(0, 10),
  )
}

export function dailyUsage(days: string[], usage: Usage, analytics: Analytics) {
  return days.map((day) => {
    const row = { day, calls: 0, input: 0, output: 0, usd: 0, replies: 0, missing: 0, failed: 0 }
    for (const item of usage.items) {
      if (item.day !== day) continue
      row.calls += item.calls
      row.input += item.input_tokens
      row.output += item.output_tokens
      row.usd += Number(item.cost_usd)
    }
    const statuses = analytics.chats.find((c) => c.day === day)?.replies ?? {}
    row.replies = Object.values(statuses).reduce((a, b) => a + b, 0)
    row.missing = statuses.insufficient_context ?? 0
    row.failed = statuses.failed ?? 0
    return row
  })
}
export type Daily = ReturnType<typeof dailyUsage>
export function csv(rows: Daily) {
  const header =
    'Дата UTC;Вызовы;Входные токены;Выходные токены;Расходы USD;Сообщения ассистента в чатах;Недостаточно данных;Ошибки'
  return (
    '\uFEFF' +
    [
      header,
      ...rows.map((r) =>
        [
          r.day,
          r.calls,
          r.input,
          r.output,
          r.usd.toFixed(10).replace('.', ','),
          r.replies,
          r.missing,
          r.failed,
        ].join(';'),
      ),
    ].join('\r\n')
  )
}
