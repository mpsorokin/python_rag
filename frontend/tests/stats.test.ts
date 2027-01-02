import { test } from 'node:test'
import assert from 'node:assert/strict'
import { addAnswer, dates, dailyUsage, emptyStats, csv } from '../src/stats.ts'

test('Дни UTC включают сегодня, пропуски остаются нулевыми, вызовы и ответы считаются раздельно', () => {
  const range = dates(3, new Date('2027-01-02T00:15:00+03:00'))
  assert.deepEqual(range, ['2026-12-30', '2026-12-31', '2027-01-01'])
  const day = range[1]
  const item = { day, calls: 2, input_tokens: 300, output_tokens: 40, cost_usd: '0.12' }
  const period = { spent_usd: '0', limit_usd: '1', status: 'ok' }
  const rows = dailyUsage(
    range,
    {
      items: [item, item],
      total: item,
      budget: { day: period, month: period, reserved_usd: '0' },
    },
    {
      chats: [{ day, replies: { answered: 1, insufficient_context: 1, failed: 1 } }],
      operations: [],
      feedback: { positive: 0, negative: 0 },
      storage: { size_bytes: 0, max_size_bytes: 100, documents: 0, max_documents: 10 },
    },
  )
  assert.equal(rows[0].calls, 0)
  assert.equal(rows[2].replies, 0)
  assert.equal(rows[1].calls, 4)
  assert.equal(rows[1].replies, 3)
  assert.equal(csv(rows).split('\r\n')[2], '2026-12-31;4;600;80;0,2400000000;3;1;1')
})
test('Сеанс хранит счётчики без текста ответа', () => {
  const next = addAnswer(emptyStats, {
    message_id: 'm',
    answer: 'Пример',
    status: 'insufficient_context',
    sources: [],
    latency_ms: 10,
    degraded: [],
  })
  assert.deepEqual(next, { replies: 1, cited: 0, missing: 1, tokens: 0, ms: 10 })
  assert.equal(emptyStats.replies, 0)
})
