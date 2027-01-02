import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readAnswer } from '../src/api/stream.ts'
import { Client } from '../src/api/client.ts'

function stream(text: string) {
  const bytes = new TextEncoder().encode(text)
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const byte of bytes) controller.enqueue(Uint8Array.of(byte))
      controller.close()
    },
  })
}
test('Поток переживает разбиение UTF-8 по байтам и комментарии SSE', async () => {
  const events = [
    ': heartbeat',
    'event: retrieval_started\ndata: {}',
    'event: sources\ndata: {"count":2}',
    'event: token\ndata: {"text":"Привет"}',
    'event: token\ndata: {"text":"!"}',
    'event: completed\ndata: {"answer":"Привет! [1]","status":"answered","sources":[{"source_id":1}]}',
  ]
  const chunks: string[] = []
  const phases: string[] = []
  const result = await readAnswer(stream(events.join('\n\n') + '\n\n'), (text, phase) => {
    chunks.push(text)
    if (!text) phases.push(phase)
  })
  assert.deepEqual(phases, ['Ищу в документах…', 'Готовлю ответ…'])
  assert.equal(chunks.at(-1), 'Привет!')
  assert.equal(result.answer, 'Привет! [1]')
  assert.equal(result.sources.length, 1)
})
test('Обрыв или ошибка генерации не считаются готовым ответом', async () => {
  await assert.rejects(
    readAnswer(stream('event: token\ndata: {"text":"Черновик"}\n\n'), () => {}),
    /прерван/,
  )
  await assert.rejects(
    readAnswer(stream('event: error\r\ndata: {"message":"Нет доступа"}\r\n\r\n'), () => {}),
    /Нет доступа/,
  )
})
test('Параллельные запросы вращают пару токенов один раз', async (t) => {
  let refresh = 0
  const api = new Client({ access_token: 'old', refresh_token: 'prev' }, () =>
    assert.fail('unexpected expiration'),
  )
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    if (url.endsWith('/refresh')) {
      refresh++
      assert.deepEqual(JSON.parse(String(init.body)), { refresh_token: 'prev' })
      return Response.json({ access_token: 'new', refresh_token: 'next' })
    }
    if (url.endsWith('/logout')) {
      assert.deepEqual(JSON.parse(String(init.body)), { refresh_token: 'next' })
      return new Response(null, { status: 204 })
    }
    const header = new Headers(init.headers).get('Authorization')
    if (header === 'Bearer old') {
      if (url.endsWith('late')) await new Promise((r) => setTimeout(r, 10))
      return new Response(null, { status: 401 })
    }
    assert.equal(header, 'Bearer new')
    return Response.json({ ok: true })
  })
  const responses = await Promise.all(['/a', '/b', '/late'].map((url) => api.json(url)))
  assert.equal(refresh, 1)
  assert.deepEqual(responses, Array(3).fill({ ok: true }))
  await api.logout()
})
test('Ошибки прав не вызывают ротации или повторной отправки', async (t) => {
  const api = new Client({ access_token: 'access', refresh_token: 'refresh' }, () => assert.fail())
  const call = t.mock.method(globalThis, 'fetch', async () =>
    Response.json({ error: { code: 'forbidden' } }, { status: 403 }),
  )
  await assert.rejects(api.json('/documents', 'POST'), /недостаточно прав/)
  assert.equal(call.mock.callCount(), 1)
})
