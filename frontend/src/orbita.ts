export const flashMode = import.meta.env.DEV && import.meta.env.MODE === 'orbita'
export const localMode =
  flashMode || (import.meta.env.DEV && import.meta.env.MODE === 'orbita-local')

export async function orbita<T>(route: 'audit' | 'session'): Promise<T> {
  const response = await fetch('/__orbita/' + route, {
    method: 'POST',
    headers: { 'X-Orbita': '1' },
    mode: 'same-origin',
  })
  if (!response.ok) throw new Error('Проверьте локальный сервер Орбиты и файлы эксперимента.')
  return response.json()
}
