import type { Client } from './client'
import { readAnswer } from './stream'
import { metrics } from '../types'
import type {
  Analytics,
  Answer,
  Audit,
  Chat,
  Chunk,
  Diagnostic,
  Doc,
  Job,
  Member,
  Message,
  Metric,
  Question,
  Report,
  Results,
  Role,
  Run,
  Search,
  Settings,
  StreamUpdate,
  Summary,
  Usage,
  Workspace,
} from '../types'

export class Live {
  readonly demo = false
  private root: string
  private client: Client
  constructor(client: Client, id: string) {
    this.client = client
    this.root = '/workspaces/' + id
  }
  documents() {
    return this.client.list<Doc>(this.root + '/documents')
  }
  chunks(id: string) {
    return this.client.list<Chunk>('/documents/' + id + '/chunks')
  }
  job(id: string) {
    return this.client.json<Job>('/documents/' + id + '/status')
  }
  async image(id: string) {
    return (await this.client.request('/documents/' + id + '/image')).blob()
  }
  upload(file: File, ocr: boolean) {
    const data = new FormData()
    data.append('file', file)
    return this.client.json<Doc>(this.root + '/documents' + (ocr ? '?ocr=true' : ''), 'POST', data)
  }
  importUrl(url: string) {
    return this.client.json<Doc>(this.root + '/documents/import', 'POST', { url })
  }
  reindex(id: string) {
    return this.client.json<Doc>('/documents/' + id + '/reindex', 'POST')
  }
  deleteDoc(id: string) {
    return this.client.json<void>('/documents/' + id, 'DELETE')
  }
  chats() {
    return this.client.list<Chat>(this.root + '/conversations')
  }
  createChat(title: string) {
    return this.client.json<Chat>(this.root + '/conversations', 'POST', { title })
  }
  rename(id: string, title: string) {
    return this.client.json<Chat>('/conversations/' + id, 'PATCH', { title })
  }
  deleteChat(id: string) {
    return this.client.json<void>('/conversations/' + id, 'DELETE')
  }
  messages(id: string) {
    return this.client.list<Message>('/conversations/' + id + '/messages')
  }
  async ask(id: string | null, body: Question, update: StreamUpdate, signal: AbortSignal) {
    const path = (id ? '/conversations/' + id + '/messages' : this.root + '/ask') + '/stream'
    const response = await this.client.request(path, 'POST', body, signal)
    if (!response.body) throw new Error('Пустой ответ сервера')
    return readAnswer(response.body, update)
  }
  feedback(id: string, rating: number) {
    return this.client.json('/messages/' + id + '/feedback', 'POST', { rating })
  }
  review(id: string, correction?: string) {
    return this.client.json('/messages/' + id + '/review', 'POST', { correction })
  }
  regenerate(id: string) {
    return this.client.json<Answer>('/messages/' + id + '/regenerate', 'POST')
  }
  search(body: Search) {
    return this.client.json<Results>(this.root + '/search', 'POST', body)
  }
  retrieve(body: Run) {
    return this.client.json<Diagnostic>(this.root + '/retrieve', 'POST', body)
  }
  summary(metric: Metric) {
    return this.client.json<Summary>(this.root + '/sql', 'POST', {
      question: 'Сколько ' + metrics[metric] + ' по форматам?',
    })
  }
  analytics(period: URLSearchParams) {
    return this.client.json<Analytics>(this.root + '/analytics?' + period)
  }
  usage(period: URLSearchParams) {
    return this.client.json<Usage>(this.root + '/usage?' + period)
  }
  members() {
    return this.client.list<Member>(this.root + '/members')
  }
  setRole(id: string, role: Role) {
    return this.client.json<Member>(this.root + '/members/' + id, 'PATCH', { role })
  }
  audit() {
    return this.client.list<Audit>(this.root + '/audit')
  }
  settings(settings: Partial<Settings>) {
    return this.client.json<Workspace>(this.root, 'PATCH', { settings })
  }
  evaluate() {
    return this.client.json<{ id: string }>(this.root + '/evaluations', 'POST', {
      suite: 'keyword',
      budget_usd: '0.01',
    })
  }
  report(id: string) {
    return this.client.json<Report>('/evaluations/' + encodeURIComponent(id))
  }
}
