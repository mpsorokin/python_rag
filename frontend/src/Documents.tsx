import { useEffect, useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  ArrowUpRight,
  Check,
  ChevronRight,
  CloudUpload,
  FileText,
  Image,
  Link2,
  MessageSquare,
  Plus,
  RefreshCw,
  Search,
  Trash2,
} from 'lucide-react'
import { useHub } from './hub'
import { localMode } from './orbita'
import { admin, processing, type Doc } from './types'
import { date, ErrorBox, formatSize, Loading, Modal, Page, Tabs } from './ui'

const statuses: Record<string, string> = {
  pending: 'В очереди',
  extracting: 'Чтение',
  chunking: 'Разбиение',
  embedding: 'Векторизация',
  publishing: 'Публикация',
  ready: 'Готов',
  failed: 'Ошибка',
}
function Status({ doc }: { doc: Doc }) {
  return (
    <span className={'tag ' + (doc.status === 'failed' ? 'bad' : processing(doc) ? 'waiting' : '')}>
      {doc.status === 'ready' && <Check size={13} />}
      {statuses[doc.status] || doc.status}
    </span>
  )
}
const sections = [
  ['SET', 'Взаиморасчёты'],
  ['WH', 'Управление запасами'],
  ['LOG', 'Доставка'],
  ['CAT', 'Товарная витрина'],
  ['PRM', 'Программы продвижения'],
  ['RET', 'Обратная логистика'],
  ['BIZ', 'Кабинет продавца'],
  ['DAT', 'Аналитические продукты'],
  ['INT', 'Партнёрские интеграции'],
  ['PPL', 'Внутренние сервисы'],
] as const

export function Documents() {
  const { api, workspace, docs, docsLoading, docsError, openDoc, upload, go } = useHub()
  const [filter, setFilter] = useState('')
  const [section, setSection] = useState('')
  const collections =
    localMode && !api.demo && workspace.name === 'Орбита · База знаний'
      ? sections
          .map(([prefix, label]) => ({
            prefix,
            label,
            count: docs.filter((doc) => doc.filename.startsWith(prefix + '-')).length,
          }))
          .filter(({ count }) => count)
      : []
  const query = filter.toLowerCase().trim()
  const list = docs.filter((d) => {
    if (!d.filename.toLowerCase().includes(query)) return false
    if (!section || !collections.length) return true
    if (section === 'advanced')
      return collections.some(({ prefix }) => d.filename.startsWith(prefix + '-'))
    return d.filename.startsWith(section + '-')
  })
  return (
    <Page
      title="Документы"
      subtitle={
        'Доступно для поиска ' + docs.filter((d) => d.searchable).length + ' из ' + docs.length
      }
      actions={
        workspace.role !== 'viewer' && (
          <button className="primary" onClick={upload}>
            <Plus />
            Добавить документ
          </button>
        )
      }
    >
      <div className="mb-5 flex flex-wrap gap-3">
        <div className="relative min-w-0 grow">
          <Search className="absolute top-3 left-3 text-muted" />
          <input
            className="pl-10!"
            aria-label="Поиск по названию"
            placeholder="Поиск по названию"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
        </div>
        {collections.length > 0 && (
          <select
            className="w-full sm:w-auto sm:max-w-64"
            aria-label="Раздел базы"
            value={section}
            onChange={(e) => setSection(e.target.value)}
          >
            <option value="">Все разделы · {docs.length}</option>
            <option value="advanced">
              Все кейсы · {collections.reduce((total, row) => total + row.count, 0)}
            </option>
            {collections.map(({ prefix, label, count }) => (
              <option value={prefix} key={prefix}>
                {label} · {count}
              </option>
            ))}
          </select>
        )}
        <button className="secondary" onClick={() => go('search')}>
          Поиск по тексту
          <ArrowUpRight />
        </button>
      </div>
      <ErrorBox error={docsError} />
      {docsLoading ? (
        <Loading />
      ) : (
        <div className="panel divide-y divide-line p-0!">
          {list.map((doc) => (
            <button key={doc.id} className="doc-row" onClick={() => openDoc(doc)}>
              <span className="topic green">
                {['png', 'jpeg'].includes(doc.format) ? <Image /> : <FileText />}
              </span>
              <span className="min-w-0 flex-1">
                <strong className="block truncate">{doc.filename}</strong>
                <span className="text-xs text-muted">
                  {doc.format.toUpperCase()} · {formatSize(doc.size_bytes)}
                </span>
              </span>
              <span className="hidden text-sm text-muted md:block">{date(doc.created_at)}</span>
              <Status doc={doc} />
              <ChevronRight className="text-muted" size={16} />
            </button>
          ))}
          {!list.length && (
            <p className="p-8 text-center text-muted">
              {filter ? 'Нет совпадений' : 'Здесь появятся добавленные документы'}
            </p>
          )}
        </div>
      )}
      {api.demo && (
        <p className="hint mt-4">
          Демо содержит примеры из мини-корпуса KnowledgeHub. Изменения хранятся до перезагрузки
          страницы.
        </p>
      )}
    </Page>
  )
}
export function Upload({ close }: { close: () => void }) {
  const { api, workspace, go } = useHub()
  const cache = useQueryClient()
  const [mode, setMode] = useState<'file' | 'url'>('file')
  const [file, setFile] = useState<File>()
  const [url, setUrl] = useState('')
  const [ocr, setOcr] = useState(false)
  const pdf = file?.name.toLowerCase().endsWith('.pdf')
  const upload = useMutation({
    mutationFn: async () => {
      if (mode === 'url' && !api.demo) return api.importUrl(url.trim())
      if (!file || file.size > 25 * 1024 * 1024) throw new Error('Выберите файл до 25 МБ.')
      return api.upload(file, !!pdf && ocr)
    },
    onSuccess: async () => {
      await cache.invalidateQueries({ queryKey: ['docs', workspace.id] })
      close()
      go('documents')
    },
  })
  return (
    <Modal title="Добавить документ" close={close}>
      {!api.demo && (
        <Tabs
          value={mode}
          options={{ file: 'Файл', url: 'По ссылке' }}
          onChange={(v) => {
            upload.reset()
            setMode(v)
          }}
        />
      )}
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault()
          upload.mutate()
        }}
      >
        {mode === 'file' ? (
          <>
            <label
              className="drop"
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault()
                setFile(e.dataTransfer.files[0])
              }}
            >
              <CloudUpload size={30} className="text-teal" />
              <strong className="wrap-anywhere">
                {file?.name || 'Нажмите или перетащите файл'}
              </strong>
              <span className="hint">
                {api.demo ? 'TXT, MD до 1 МБ' : 'TXT, MD, PDF, DOCX, HTML, CSV, PNG, JPEG до 25 МБ'}
              </span>
              <input
                className="sr-only"
                type="file"
                aria-label="Выберите файл"
                accept={
                  api.demo
                    ? '.txt,.md'
                    : '.txt,.md,.markdown,.pdf,.docx,.html,.htm,.csv,.png,.jpeg,.jpg'
                }
                onChange={(e) => setFile(e.target.files?.[0])}
              />
            </label>
            {pdf && !api.demo && (
              <label className="check">
                <input type="checkbox" checked={ocr} onChange={(e) => setOcr(e.target.checked)} />
                Распознать скан PDF (OCR)
              </label>
            )}
          </>
        ) : (
          <label>
            Ссылка на страницу
            <input
              type="url"
              required
              pattern="https?://.+"
              value={url}
              placeholder="https://example.org/guide"
              onChange={(e) => setUrl(e.target.value)}
            />
          </label>
        )}
        <p className="hint">
          {api.demo
            ? 'Текст останется в этой вкладке. Для загрузки других форматов, OCR и импорта по ссылке войдите в аккаунт.'
            : 'Документ увидят участники пространства. Текст может передаваться поставщикам моделей. ' +
              (workspace.data_recipients.length
                ? 'Получатели — ' + workspace.data_recipients.join(', ')
                : '')}
        </p>
        <ErrorBox error={upload.error} />
        <button className="primary" disabled={upload.isPending || (mode === 'file' && !file)}>
          {mode === 'file' ? <CloudUpload /> : <Link2 />}
          {upload.isPending ? 'Загрузка…' : mode === 'file' ? 'Загрузить' : 'Импортировать'}
        </button>
      </form>
    </Modal>
  )
}
export function Preview({ doc, close }: { doc: Doc; close: () => void }) {
  const { api, workspace, go } = useHub()
  const [confirm, setConfirm] = useState(false)
  const [image, setImage] = useState('')
  const cache = useQueryClient()
  const busy = processing(doc)
  const status = useQuery({
    queryKey: ['job', doc.id, doc.status],
    queryFn: () => (api.demo ? null : api.job(doc.id)),
    refetchInterval: busy ? 2500 : false,
    staleTime: 0,
  })
  const chunks = useQuery({
    queryKey: ['chunks', doc.id, doc.status],
    queryFn: () => api.chunks(doc.id),
    enabled: doc.searchable,
  })
  const picture = useQuery({
    queryKey: ['image', doc.id],
    queryFn: () => (api.demo ? null : api.image(doc.id)),
    enabled: ['png', 'jpeg'].includes(doc.format),
  })
  useEffect(() => {
    if (picture.data) {
      const url = URL.createObjectURL(picture.data)
      setImage(url)
      return () => URL.revokeObjectURL(url)
    }
  }, [picture.data])
  const action = useMutation({
    mutationFn: async (remove: boolean) => {
      if (remove) await api.deleteDoc(doc.id)
      else if (!api.demo) await api.reindex(doc.id)
    },
    onSuccess: async (_, remove) => {
      await cache.invalidateQueries({ queryKey: ['docs', workspace.id] })
      cache.removeQueries({ queryKey: ['chunks', doc.id], type: 'inactive' })
      if (remove) close()
    },
  })
  const job = status.data
  return (
    <Modal title={doc.filename} close={close} wide>
      {confirm ? (
        <div className="stack">
          <p>
            Удалить документ из пространства? Он исчезнет из поиска. Цитаты в истории сохранятся.
          </p>
          <ErrorBox error={action.error} />
          <div className="flex justify-end gap-3">
            <button className="secondary" onClick={() => setConfirm(false)}>
              Отмена
            </button>
            <button
              className="danger"
              disabled={action.isPending}
              onClick={() => action.mutate(true)}
            >
              Удалить документ
            </button>
          </div>
        </div>
      ) : (
        <div className="stack">
          <div className="flex flex-wrap items-center gap-3 text-sm text-muted">
            <Status doc={doc} />
            {formatSize(doc.size_bytes)} · {date(doc.created_at)}{' '}
            {job && ' · Версия ' + job.version}
          </div>
          {busy && job && (
            <div>
              Индексация · {job.progress}%
              <progress className="w-full" value={job.progress} max={100} />
            </div>
          )}
          <p className="hint">
            {doc.searchable ? 'Доступен в поиске' : 'Пока недоступен для поиска'}
          </p>
          <ErrorBox
            error={
              job?.error?.message || status.error || action.error || picture.error || chunks.error
            }
          />
          <div className="flex flex-wrap gap-2">
            {doc.searchable && (
              <button className="primary" onClick={() => go('chat', undefined, doc.id)}>
                <MessageSquare />
                Задать вопрос
              </button>
            )}
            {admin(workspace) && (
              <>
                {!api.demo && (
                  <button
                    className="secondary"
                    disabled={busy || action.isPending}
                    onClick={() => action.mutate(false)}
                  >
                    <RefreshCw />
                    Переиндексировать
                  </button>
                )}
                <button className="danger" onClick={() => setConfirm(true)}>
                  <Trash2 />
                  Удалить
                </button>
              </>
            )}
          </div>
          {image && <img src={image} alt={doc.filename} className="max-h-80 object-contain" />}
          {doc.searchable && chunks.isPending && <Loading />}
          {chunks.data && (
            <section>
              <h3 className="mb-3">Фрагменты · {chunks.data.length}</h3>
              {chunks.data.map((c) => (
                <details
                  key={c.id}
                  open={c.chunk_index === 0}
                  className="border-t border-line py-3"
                >
                  <summary className="wrap-anywhere">
                    {c.chunk_index + 1}. {c.section_title || 'Фрагмент'}{' '}
                    {c.page_number && '· с. ' + c.page_number}
                    <span className="ml-2 text-xs text-muted">
                      {api.demo ? '≈ ' : ''}
                      {c.token_count} ток.
                    </span>
                  </summary>
                  <p className="mt-2 leading-relaxed whitespace-pre-wrap text-slate-700">
                    {c.content}
                  </p>
                </details>
              ))}
            </section>
          )}
        </div>
      )}
    </Modal>
  )
}
