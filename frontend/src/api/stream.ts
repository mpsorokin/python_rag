import type { Answer, StreamUpdate } from '../types.ts'

// Events can span network reads, including in the middle of a UTF-8 character.
export async function readAnswer(
  body: ReadableStream<Uint8Array>,
  update: StreamUpdate,
): Promise<Answer> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = '',
    text = '',
    phase = 'Ищу в документах…'
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) throw new Error('Поток прерван до завершения ответа.')
      buffer += decoder.decode(value, { stream: true })
      const events = buffer.split(/\r?\n\r?\n/)
      buffer = events.pop()!
      for (const block of events) {
        const lines = block.split(/\r?\n/)
        const event = lines
          .find((line) => line.startsWith('event:'))
          ?.slice(6)
          .trim()
        if (!event) continue
        const data = JSON.parse(
          lines
            .filter((line) => line.startsWith('data:'))
            .map((line) => line.slice(5))
            .join('\n'),
        )
        if (event === 'error') throw new Error(data.message || 'Ошибка генерации')
        if (event === 'completed') return data
        // The size of the model context is neither the hit count nor the citation count.
        if (event === 'sources') phase = data.count ? 'Готовлю ответ…' : 'Нет подходящих фрагментов'
        if (event === 'token') text += data.text
        update(text, phase)
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
  }
}
