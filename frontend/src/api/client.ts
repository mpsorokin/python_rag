type Pair = { access_token: string; refresh_token: string }
const errors: Record<string, string> = {
  invalid_credentials: 'Проверьте почту и пароль.',
  email_in_use: 'Эта почта уже зарегистрирована.',
  duplicate_document: 'Такой документ уже есть в пространстве.',
  forbidden: 'Для этого действия недостаточно прав.',
  insufficient_role: 'Для этого действия недостаточно прав.',
  last_owner: 'В пространстве должен остаться хотя бы один владелец.',
  member_not_found: 'Участник не найден. Обновите список.',
  insufficient_budget: 'Лимит расходов исчерпан.',
  invitation_required: 'Для регистрации нужно приглашение.',
}
async function check(response: Response) {
  if (response.ok) return response
  const { error } = await response.json().catch(() => ({}))
  const message =
    errors[error?.code] ||
    error?.message ||
    'Нет ответа от API. Проверьте адрес и убедитесь, что FastAPI запущен.'
  const detail = error?.details?.[0]
  throw new Error(
    message + (detail?.message ? ' · ' + detail.loc?.at(-1) + ' — ' + detail.message : ''),
  )
}
function send(path: string, method: string, body?: unknown, token?: string, signal?: AbortSignal) {
  const headers = new Headers()
  if (token) headers.set('Authorization', 'Bearer ' + token)
  const form = body instanceof FormData
  if (body !== undefined && !form) headers.set('Content-Type', 'application/json')
  return fetch('/api/v1' + path, {
    method,
    signal,
    headers,
    body: form ? body : JSON.stringify(body),
  })
}

export class Client {
  private pair: Pair
  private expired: () => void
  private refreshing?: Promise<void>
  private closed = false
  constructor(pair: Pair, expired: () => void) {
    this.pair = pair
    this.expired = expired
  }

  static async login(
    email: string,
    password: string,
    expired: () => void,
    register = false,
    invitation?: string,
  ) {
    if (register) await check(await send('/auth/register', 'POST', { email, password, invitation }))
    const result = await check(await send('/auth/login', 'POST', { email, password }))
    return new Client(await result.json(), expired)
  }

  private async refresh() {
    try {
      const response = await check(
        await send('/auth/refresh', 'POST', { refresh_token: this.pair.refresh_token }),
      )
      this.pair = await response.json()
    } catch (error) {
      this.closed = true
      this.expired()
      throw error
    } finally {
      this.refreshing = undefined
    }
  }
  async request(path: string, method = 'GET', body?: unknown, signal?: AbortSignal) {
    if (this.closed) throw new Error('Сеанс завершён')
    const previous = this.pair
    let response = await send(path, method, body, previous.access_token, signal)
    if (response.status === 401 && !this.closed) {
      // A late 401 may already have been handled by a concurrent request.
      if (this.pair === previous) await (this.refreshing ??= this.refresh())
      if (!this.closed) response = await send(path, method, body, this.pair.access_token, signal)
    }
    return check(response)
  }
  async json<T>(path: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<T> {
    const response = await this.request(path, method, body, signal)
    return response.status === 204 ? (undefined as T) : response.json()
  }
  async list<T>(path: string): Promise<T[]> {
    const items: T[] = []
    for (let page = 1; ; page++) {
      const result = await this.json<{ items: T[]; total: number }>(
        path + '?page_size=100&page=' + page,
      )
      items.push(...result.items)
      if (!result.items.length || items.length >= result.total) return items
    }
  }
  async logout() {
    this.closed = true
    await this.refreshing
    await check(await send('/auth/logout', 'POST', { refresh_token: this.pair.refresh_token }))
  }
}
