import { useEffect, useRef, useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  ArrowUp,
  ArrowUpRight,
  Check,
  ChevronDown,
  Copy,
  ExternalLink,
  Files,
  FileText,
  MessageSquareOff,
  Paperclip,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Sparkles,
  Square,
  ThumbsDown,
  ThumbsUp,
} from 'lucide-react'
import { useHub } from './hub'
import { flashMode, localMode } from './orbita'
import { Artwork } from './Artwork'
import { countFiles, ErrorBox, IconButton, Loading, Modal } from './ui'
import type { Message, Source } from './types'

import { demoPrompts, orbitaPrompts } from './suggestions'

const colors = ['green', 'purple', 'orange']

function initialPage(key: string) {
  try {
    const n = Number(sessionStorage.getItem(key))
    return Number.isSafeInteger(n) && n >= 0 ? n : 0
  } catch {
    return 0
  }
}

function Introduction({
  selected,
  choose,
}: {
  selected: string[]
  choose: (value: string, id?: string) => void
}) {
  const { api, docs, workspace, upload } = useHub()
  const ready = docs.filter((d) => d.searchable && (!selected.length || selected.includes(d.id)))
  const orbita = localMode && !api.demo && workspace.name === 'Орбита · База знаний'
  const choices = orbita ? orbitaPrompts : api.demo ? demoPrompts : []
  const names = new Set(ready.map((d) => (orbita ? d.filename.split(' ')[0] : d.filename)))
  const available = choices.filter(([, , ...files]) => files.every((file) => names.has(file)))
  const fallback = ready.map((doc, i) => ({
    question: [
      'О чём говорится в «' + doc.filename + '»?',
      'Какие требования указаны в «' + doc.filename + '»?',
      'Выдели ключевые факты из «' + doc.filename + '»',
    ][i % 3],
    Icon: FileText,
    id: doc.id,
  }))
  const options =
    available.length || api.demo
      ? available.map(([question, Icon]) => ({ question, Icon, id: undefined }))
      : fallback
  const pages = Math.ceil(options.length / 3)
  const key = 'knowledgehub.examples.' + workspace.id
  const [current, setCurrent] = useState(() => initialPage(key))
  const page = current % (pages || 1)
  const suggestions = options.slice(page * 3, page * 3 + 3)
  useEffect(() => {
    if (pages < 2 || selected.length) return
    try {
      // A new conversation starts at the next group without storing questions.
      sessionStorage.setItem(key, String((page + 1) % pages))
    } catch {
      /* Optional when storage is disabled. */
    }
  }, [key, page, pages, selected.length])
  if (!ready.length)
    return (
      <div className="mt-7 text-center">
        {docs.length ? (
          <p className="text-muted">
            Для поиска нужна готовая версия документа. Проверьте индексацию в разделе «Документы».
          </p>
        ) : workspace.role !== 'viewer' ? (
          <button onClick={upload} className="secondary">
            <Paperclip />
            Добавить первый документ
          </button>
        ) : (
          <p>В этом пространстве пока нет документов.</p>
        )}
      </div>
    )
  if (!suggestions.length)
    return <p className="hint mt-6 text-center">Введите ключевые слова из выбранного документа.</p>
  return (
    <section className="suggestions">
      <div className="mb-3.5 flex items-center justify-between gap-2 text-muted">
        <div className="flex items-center gap-2 text-[13px] font-medium">
          <Sparkles size={16} />
          Примеры вопросов
        </div>
        {pages > 1 && (
          <button
            className="flex items-center gap-1.5 text-xs font-medium hover:text-teal"
            onClick={() => setCurrent((page + 1) % pages)}
          >
            <span className="mr-1 tabular-nums" aria-hidden="true">
              {page + 1} / {pages}
            </span>
            <RefreshCw size={13} />
            Обновить
          </button>
        )}
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        {suggestions.map(({ question, Icon, id }, index) => (
          <button className="suggestion" key={question} onClick={() => choose(question, id)}>
            <span className={'topic ' + colors[index]}>
              <Icon size={18} />
            </span>
            <ArrowUpRight className="suggestion-arrow" size={16} />
            <span className="wrap-anywhere">{question}</span>
          </button>
        ))}
      </div>
    </section>
  )
}

function Assistant({
  message: m,
  chat,
  locked,
}: {
  message: Message
  chat?: string
  locked: boolean
}) {
  const { api, openDoc, docs, notify, recordAnswer } = useHub()
  const cache = useQueryClient()
  const [source, setSource] = useState<Source>()
  const [review, setReview] = useState(false)
  const doc = docs.find((d) => d.id === source?.document_id)
  const change = useMutation({
    mutationFn: async (action: number | 'regenerate' | { correction?: string }) => {
      if (typeof action === 'number') await api.feedback(m.id, action)
      else if (action === 'regenerate') recordAnswer(await api.regenerate(m.id))
      else await api.review(m.id, action.correction)
    },
    onSuccess: () => setReview(false),
    onSettled: () => cache.invalidateQueries({ queryKey: ['messages', chat] }),
  })
  const text = m.reviewed_content || m.content
  const statuses: Record<string, string> = {
    failed: 'Ошибка генерации',
    insufficient_context: 'Недостаточно данных в документах',
    incomplete: 'Достигнут лимит ответа',
    cancelled: 'Генерация остановлена',
    generating: 'Формируется ответ…',
  }
  const done = ['answered', 'incomplete', 'insufficient_context'].includes(m.status)
  return (
    <article className="answer">
      <div className="mb-3 flex flex-wrap items-center gap-2 text-sm font-semibold">
        <img width={25} src="/mark.svg" alt="" />
        KnowledgeHub
        {m.variant > 1 && <span className="tag">Вариант {m.variant}</span>}
        {m.reviewed_at && (
          <span className="tag">
            <Check size={13} />
            {m.reviewed_content ? 'Исправлено' : 'Проверено'}
          </span>
        )}
      </div>
      {statuses[m.status] && (
        <p className="mb-2 text-sm font-medium text-amber-800">{statuses[m.status]}</p>
      )}
      <div className="whitespace-pre-wrap wrap-anywhere">
        {text.split(/(\[\d+\])/g).map((part, i) => {
          const source = m.sources.find((s) => '[' + s.source_id + ']' === part)
          return source ? (
            <button
              className="citation"
              key={i}
              title={source.filename}
              aria-label={'Источник ' + source.source_id + ' · ' + source.filename}
              onClick={() => setSource(source)}
            >
              {source.source_id}
            </button>
          ) : (
            part
          )
        })}
      </div>
      {m.reviewed_content && (
        <details className="mt-2 text-sm text-muted">
          <summary>Исходный ответ</summary>
          <p className="whitespace-pre-wrap">{m.content}</p>
        </details>
      )}
      {!!m.sources.length && (
        <div className="mt-4 flex flex-wrap gap-2">
          {m.sources.map((s) => (
            <button
              key={s.source_id}
              title={s.filename}
              className="source-button"
              onClick={() => setSource(s)}
            >
              <span className="citation">{s.source_id}</span>
              <FileText size={14} />
              <span className="truncate">{s.filename}</span>
              {s.page ? ' · с. ' + s.page : ''}
            </button>
          ))}
        </div>
      )}
      {done && (
        <div className="mt-3 flex items-center gap-0.5">
          {text && (
            <IconButton
              label="Копировать"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(text)
                  notify('Ответ скопирован')
                } catch {
                  notify('Буфер обмена недоступен')
                }
              }}
            >
              <Copy />
            </IconButton>
          )}
          {chat && (
            <>
              {[1, -1].map((r) => (
                <IconButton
                  key={r}
                  label={r === 1 ? 'Полезно' : 'Не помогло'}
                  aria-pressed={m.feedback?.rating === r}
                  disabled={change.isPending}
                  onClick={() => change.mutate(r)}
                >
                  {r === 1 ? <ThumbsUp /> : <ThumbsDown />}
                </IconButton>
              ))}
              <IconButton
                label="Другой вариант"
                disabled={locked || change.isPending}
                onClick={() => change.mutate('regenerate')}
              >
                <RefreshCw className={change.isPending ? 'animate-spin' : ''} />
              </IconButton>
              <button className="link ml-2 text-xs" onClick={() => setReview(true)}>
                Проверить
              </button>
            </>
          )}
          {m.usage && (
            <span className="ml-auto text-xs text-muted">
              {m.usage.input_tokens + m.usage.output_tokens} ток.
            </span>
          )}
        </div>
      )}
      {!review && <ErrorBox error={change.error} />}
      {source && (
        <Modal title={'Источник ' + source.source_id} close={() => setSource(undefined)}>
          <div className="stack">
            <strong className="wrap-anywhere">{source.filename}</strong>
            <p className="text-sm text-muted">
              {[source.section, source.page ? 'Страница ' + source.page : '']
                .filter(Boolean)
                .join(' · ')}
            </p>
            <blockquote className="border-l-2 border-teal bg-canvas p-4 leading-relaxed whitespace-pre-wrap wrap-anywhere">
              {source.excerpt}
            </blockquote>
            {doc ? (
              <button
                className="secondary"
                onClick={() => {
                  setSource(undefined)
                  openDoc(doc)
                }}
              >
                Открыть документ
                <ExternalLink />
              </button>
            ) : (
              <span className="hint">Сохранённая цитата из истории чата</span>
            )}
          </div>
        </Modal>
      )}
      {review && (
        <Modal title="Проверка ответа" close={() => setReview(false)}>
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault()
              const correction = String(new FormData(e.currentTarget).get('text')).trim()
              if (correction)
                change.mutate({ correction: correction === m.content ? undefined : correction })
            }}
          >
            <p className="hint">
              Подтвердите ответ или исправьте текст. Сохраняйте номера использованных источников.
              Оригинал останется в истории.
            </p>
            <textarea
              className="field"
              rows={6}
              name="text"
              aria-label="Текст ответа"
              defaultValue={text}
              maxLength={8000}
              required
            />
            <ErrorBox error={change.error} />
            <button className="primary" disabled={change.isPending}>
              Подтвердить ответ
            </button>
          </form>
        </Modal>
      )}
    </article>
  )
}

function Waiting({ phase }: { phase: string }) {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const start = performance.now()
    const timer = setInterval(
      () => setSeconds(Math.floor((performance.now() - start) / 1000)),
      1000,
    )
    return () => clearInterval(timer)
  }, [])
  return (
    <div className="flex items-center gap-3 text-muted">
      <img src="/mark.svg" className="animate-pulse" width={26} alt="" />
      <span role="status">{phase}</span>
      {seconds > 0 && <span className="text-xs tabular-nums">{seconds} с</span>}
    </div>
  )
}

type Pending = { question: string; text: string; phase: string }
export function ChatPage({
  id,
  filter,
  onCreated,
}: {
  id?: string
  filter?: string
  onCreated: (id: string) => void
}) {
  const { api, workspace, docs, docsLoading, docsError, upload, notify, recordAnswer } = useHub()
  const cache = useQueryClient()
  const [input, setInput] = useState('')
  const [selected, setSelected] = useState<string[]>(filter ? [filter] : [])
  const [picker, setPicker] = useState(false)
  const [filename, setFilename] = useState('')
  const [options, setOptions] = useState(false)
  const [temporary, setTemporary] = useState(localMode && workspace.role === 'viewer' && !id)
  const [local, setLocal] = useState<Message[]>([])
  const [pending, setPending] = useState<Pending>()
  const [error, setError] = useState<unknown>()
  const controller = useRef<AbortController | null>(null)
  const field = useRef<HTMLTextAreaElement>(null)
  const scroll = useRef<HTMLDivElement>(null)
  const atEnd = useRef(true)
  const history = useQuery({
    queryKey: ['messages', id],
    queryFn: () => api.messages(id!),
    enabled: !!id,
    staleTime: 0,
    refetchInterval: (q) => (q.state.data?.some((m) => m.status === 'generating') ? 2000 : false),
  })
  const messages = id ? history.data || [] : local
  const empty = !id && !messages.length && !pending
  const ready = docs.filter((d) => d.searchable)
  const searchTerm = filename.trim().toLowerCase()
  const matching =
    picker && searchTerm
      ? ready.filter((d) => d.filename.toLowerCase().includes(searchTerm))
      : ready
  const filterMissing = selected.some((id) => !ready.some((d) => d.id === id))
  useEffect(
    () => () => {
      controller.current?.abort()
      controller.current = null
    },
    [],
  )
  useEffect(() => {
    if (scroll.current && atEnd.current) scroll.current.scrollTop = scroll.current.scrollHeight
  }, [messages.length, pending, history.data])
  useEffect(() => {
    if (field.current) {
      field.current.style.height = 'auto'
      field.current.style.height = Math.min(field.current.scrollHeight, 160) + 'px'
    }
  }, [input, empty])
  async function send(question: string) {
    question = question.trim()
    if (!question || controller.current || filterMissing || !ready.length) return
    const abort = new AbortController()
    controller.current = abort
    atEnd.current = true
    setPending({ question, text: '', phase: 'Ищу в документах…' })
    setInput('')
    setError(undefined)
    let chat = id
    try {
      if (!id && !temporary) {
        chat = (await api.createChat(question.slice(0, 100))).id
        cache.invalidateQueries({ queryKey: ['chats', workspace.id] })
      }
      abort.signal.throwIfAborted()
      const result = await api.ask(
        chat ?? null,
        { question, filters: selected.length ? { document_ids: selected } : {} },
        (text, phase) => setPending({ question, text, phase }),
        abort.signal,
      )
      recordAnswer(result)
      if (result.degraded.length) notify('Пропущены этапы: ' + result.degraded.join(', '))
      if (!chat) {
        setLocal([
          {
            id: 'q',
            role: 'user',
            status: 'sent',
            position: 1,
            variant: 1,
            content: question,
            sources: [],
          },
          {
            id: result.message_id,
            role: 'assistant',
            position: 2,
            variant: 1,
            status: result.status,
            content: result.answer,
            sources: result.sources,
            usage: result.usage,
          },
        ])
      }
    } catch (e) {
      if (!abort.signal.aborted) {
        setError(e)
        setInput(question)
      }
    } finally {
      if (chat) await cache.invalidateQueries({ queryKey: ['messages', chat] })
      if (controller.current === abort) {
        controller.current = null
        setPending(undefined)
        if (chat && !id) onCreated(chat)
        requestAnimationFrame(() => field.current?.focus())
      }
    }
  }
  const composer = (
    <>
      <ErrorBox error={error || docsError || history.error} />
      <div className="composer">
        <textarea
          aria-label="Вопрос"
          rows={1}
          placeholder={temporary ? 'Задайте разовый вопрос…' : 'Задайте вопрос по документам…'}
          ref={field}
          value={input}
          maxLength={32768}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              void send(input)
            }
          }}
        />
        <div className="flex items-center gap-2">
          {workspace.role !== 'viewer' && (
            <>
              <IconButton label="Добавить документ" onClick={upload}>
                <Paperclip size={19} />
              </IconButton>
              <span className="h-5 border-l border-line" />
            </>
          )}
          <button
            className="filter"
            onClick={() => {
              setFilename('')
              setPicker(true)
            }}
          >
            <Files size={17} />
            <span className="truncate">
              {filterMissing
                ? 'Проверьте выбор'
                : selected.length === 1
                  ? ready.find((d) => d.id === selected[0])?.filename
                  : selected.length
                    ? countFiles(selected.length)
                    : 'Все документы'}
            </span>
            <ChevronDown size={14} />
          </button>
          <div className="ml-auto flex items-center gap-2 sm:gap-3">
            <IconButton
              label="Параметры чата"
              disabled={!!pending}
              onClick={() => setOptions(true)}
            >
              {temporary ? <MessageSquareOff /> : <SlidersHorizontal size={19} />}
            </IconButton>
            {pending ? (
              <button
                className="send"
                title="Остановить"
                aria-label="Остановить"
                onClick={() => controller.current?.abort()}
              >
                <Square size={15} fill="currentColor" />
              </button>
            ) : (
              <button
                className="send"
                aria-label="Отправить"
                title="Отправить"
                disabled={!input.trim() || filterMissing || !ready.length}
                onClick={() => send(input)}
              >
                <ArrowUp size={22} strokeWidth={2.2} />
              </button>
            )}
          </div>
        </div>
      </div>
      {picker && (
        <Modal title="Искать в документах" close={() => setPicker(false)}>
          <div className="relative mb-3">
            <Search className="absolute top-3 left-3 text-muted" />
            <input
              autoFocus
              className="pl-10!"
              aria-label="Поиск по названию"
              placeholder="Название или код документа"
              value={filename}
              onChange={(e) => setFilename(e.target.value)}
            />
          </div>
          <div className="mb-2 flex items-center justify-between gap-2">
            <span className="hint">
              {selected.length
                ? 'Выбрано ' + selected.length + ' · максимум 100'
                : 'Все документы · ' + ready.length}
            </span>
            {!!selected.length && (
              <button className="link" onClick={() => setSelected([])}>
                Сбросить выбор
              </button>
            )}
          </div>
          <div className="mb-4 max-h-[50dvh] overflow-auto">
            {matching.map((d) => (
              <label key={d.id} className="check p-2">
                <input
                  type="checkbox"
                  checked={selected.includes(d.id)}
                  disabled={selected.length >= 100 && !selected.includes(d.id)}
                  onChange={() =>
                    setSelected((prev) =>
                      prev.includes(d.id) ? prev.filter((v) => v !== d.id) : [...prev, d.id],
                    )
                  }
                />
                <span className="wrap-anywhere">{d.filename}</span>
              </label>
            ))}
            {!matching.length && (
              <p className="hint">{ready.length ? 'Нет совпадений' : 'Нет готовых документов.'}</p>
            )}
          </div>
          <button className="primary w-full" onClick={() => setPicker(false)}>
            Готово
          </button>
        </Modal>
      )}
      {options && (
        <Modal title="Параметры чата" close={() => setOptions(false)}>
          <div className="stack">
            {!id ? (
              <>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={temporary}
                    onChange={(e) => {
                      setTemporary(e.target.checked)
                      setLocal([])
                    }}
                  />
                  Без истории
                </label>
                <p className="hint">
                  Каждый вопрос обрабатывается отдельно. Ответ не сохраняется в чате.
                </p>
              </>
            ) : (
              <p>
                Этот диалог сохраняется в личной истории. Режим без истории доступен в новом чате.
              </p>
            )}
            <p className="hint">
              {api.demo
                ? 'Демо подбирает фрагменты по ключевым словам. Для ответов модели войдите в аккаунт.'
                : 'Поиск использует настройки пространства. Сравнить разные варианты можно в лаборатории.'}
            </p>
            <button className="primary" onClick={() => setOptions(false)}>
              Готово
            </button>
          </div>
        </Modal>
      )}
    </>
  )
  const note = (
    <p className="disclaimer">
      {flashMode && !api.demo
        ? temporary
          ? 'Вопрос и фрагменты документов отправляются в MiniMax. История отключена.'
          : 'Вопрос, контекст чата и фрагменты документов отправляются в MiniMax.'
        : temporary
          ? 'Разовые вопросы не сохраняются в истории.'
          : 'KnowledgeHub может ошибаться. Проверяйте ответы по источникам.'}
    </p>
  )
  return empty ? (
    <div className="home">
      <div className="home-inner">
        <Artwork />
        <h1>Что хотите узнать?</h1>
        <p className="subtitle">Задайте вопрос и получите ответ со ссылками на источники</p>
        <div className="content-width">
          {composer}
          {!docsLoading && !docsError && (
            <Introduction
              selected={selected}
              choose={(value, id) => {
                setInput(value)
                if (id) setSelected([id])
                field.current?.focus()
              }}
            />
          )}
        </div>
      </div>
      {note}
    </div>
  ) : (
    <div className="flex h-full flex-col">
      <div
        className="min-h-0 flex-1 overflow-y-auto"
        ref={scroll}
        onScroll={(e) => {
          const el = e.currentTarget
          atEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80
        }}
      >
        <div className="content-width space-y-8 py-9">
          {id && history.isPending && <Loading />}
          {id && !history.isPending && !messages.length && !pending && (
            <p className="text-center text-muted">Задайте первый вопрос в этом чате</p>
          )}
          {messages.map((m) =>
            m.role === 'user' ? (
              <p className="question" key={m.id}>
                {m.content}
              </p>
            ) : (
              <Assistant key={m.id} message={m} chat={id} locked={!!pending} />
            ),
          )}
          {pending && (
            <>
              <p className="question">{pending.question}</p>
              {pending.text ? (
                <div className="streaming-answer" aria-busy="true">
                  <div className="mb-3 flex items-center gap-2 text-sm font-semibold">
                    <img src="/mark.svg" className="animate-pulse" width={25} alt="" />
                    KnowledgeHub
                  </div>
                  <div className="whitespace-pre-wrap wrap-anywhere">{pending.text}</div>
                </div>
              ) : (
                <Waiting phase={pending.phase} />
              )}
            </>
          )}
        </div>
      </div>
      <div className="content-width pt-2">
        {composer}
        {note}
      </div>
    </div>
  )
}
