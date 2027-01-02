import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, Save } from 'lucide-react'
import { useHub } from './hub'
import { admin, metrics, modes, roles, type Metric, type Settings } from './types'
import { date, ErrorBox, formatSize, Loading, number, Page, Tabs } from './ui'

function Cards({ entries }: { entries: Record<string, string | number> }) {
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {Object.entries(entries).map(([k, v]) => (
        <div className="panel" key={k}>
          <div className="hint">{k}</div>
          <div className="mt-2 text-xl font-semibold tracking-tight sm:text-2xl">
            {typeof v === 'number' ? number(v) : v}
          </div>
        </div>
      ))}
    </div>
  )
}
function Spending() {
  const { api, workspace } = useHub()
  const totals = useQuery({
    queryKey: ['usage', workspace.id],
    queryFn: () => (api.demo ? null : api.usage()),
    staleTime: 0,
  })
  const stats = useQuery({
    queryKey: ['analytics', workspace.id],
    queryFn: () => (api.demo ? null : api.analytics()),
    staleTime: 0,
  })
  const usage = totals.data
  const data = stats.data
  return (
    <>
      <ErrorBox error={totals.error || stats.error} />
      {(totals.isPending || stats.isPending) && <Loading />}
      {usage && (
        <>
          <Cards
            entries={{
              Вызовы: usage.total.calls,
              'Входные токены': usage.total.input_tokens,
              'Выходные токены': usage.total.output_tokens,
              Расходы: '$' + Number(usage.total.cost_usd),
            }}
          />
          <div className="panel stack">
            <h3>Бюджет</h3>
            {(['day', 'month'] as const).map((key) => {
              const period = usage.budget[key]
              const limit = Number(period.limit_usd),
                spent = Number(period.spent_usd)
              return (
                <div key={key}>
                  <div className="flex flex-wrap justify-between gap-2">
                    <strong>{key === 'day' ? 'Сегодня' : 'В этом месяце'}</strong>
                    <span>
                      ${spent} из ${limit}
                    </span>
                  </div>
                  <progress
                    className="mt-2 w-full"
                    max={limit || 1}
                    value={Math.min(spent, limit)}
                  />
                </div>
              )
            })}
            <p className="hint">Зарезервировано ${Number(usage.budget.reserved_usd)}</p>
          </div>
        </>
      )}
      {data && (
        <>
          <Cards
            entries={{
              Документы: data.storage.documents,
              Хранилище: formatSize(data.storage.size_bytes),
              'Положительные оценки': data.feedback.positive,
              'Отрицательные оценки': data.feedback.negative,
            }}
          />
          <div className="panel">
            <h3 className="mb-4">Задержка операций · p95</h3>
            {!data.operations.length && (
              <p className="hint">Ещё нет операций с измеренным временем.</p>
            )}
            {data.operations.toReversed().map((op, i) => (
              <div
                key={i}
                className="flex flex-wrap justify-between gap-3 border-t border-line py-3 text-sm"
              >
                <span>
                  {date(op.day)} · {op.model} · {op.operation}
                </span>
                <strong>{Math.round(op.latency_p95_ms)} мс</strong>
              </div>
            ))}
          </div>
        </>
      )}
    </>
  )
}
export function AnalyticsPage() {
  const { api, workspace, login } = useHub()
  const [metric, setMetric] = useState<Metric>('documents')
  const summary = useQuery({
    queryKey: ['summary', workspace.id, metric],
    queryFn: () => api.summary(metric),
    staleTime: 0,
  })
  const counts = api.demo ? api.stats() : []
  return (
    <Page
      title="Аналитика"
      subtitle={
        api.demo
          ? 'Локальная статистика текущего демо'
          : admin(workspace)
            ? 'Активность за последние 30 дней и текущее состояние базы'
            : 'Текущее состояние базы знаний'
      }
    >
      <div className="space-y-5">
        {api.demo && (
          <Cards
            entries={{
              Документы: counts[0],
              Чаты: counts[1],
              Ответы: counts[2],
              'Полезные ответы': counts[3],
            }}
          />
        )}
        <div className="panel stack">
          <h3>Объём опубликованных документов</h3>
          <select
            value={metric}
            aria-label="Метрика"
            onChange={(e) => setMetric(e.target.value as Metric)}
          >
            {(Object.keys(metrics) as Metric[]).map((k) => (
              <option key={k} value={k}>
                Сколько {metrics[k]} по форматам?
              </option>
            ))}
          </select>
          {summary.isPending && <Loading />}
          <ErrorBox error={summary.error} />
          {summary.data && (
            <>
              <p className="text-xl font-semibold">
                Всего {api.demo && metric === 'tokens' ? '≈ ' : ''}
                {number(summary.data.total)}
              </p>
              {Object.entries(summary.data.by_format).map(([k, v]) => (
                <div key={k}>
                  <div className="mb-1 flex justify-between text-sm">
                    <span>{k.toUpperCase()}</span>
                    <strong>{number(v)}</strong>
                  </div>
                  <progress className="w-full" max={summary.data.total || 1} value={v} />
                </div>
              ))}
            </>
          )}
        </div>
        {api.demo ? (
          <div className="panel stack">
            <p>
              Статистика токенов, расходы, лимиты и задержки моделей доступны администраторам
              пространства после входа.
            </p>
            <button className="secondary self-start" onClick={login}>
              Войти в аккаунт
              <ArrowRight />
            </button>
          </div>
        ) : (
          admin(workspace) && <Spending />
        )}
      </div>
    </Page>
  )
}

const switches = {
  citations_required: 'Обязательные цитаты',
  reranking_enabled: 'Повторное ранжирование',
  query_rewriting_enabled: 'Переформулировка запроса',
  multi_query_enabled: 'Несколько запросов по ключевым словам',
  graph_retrieval: 'Расширение по графу',
  adaptive_retrieval: 'Адаптивный Top K',
  agentic_retrieval: 'Автовыбор стратегии',
  semantic_cache_enabled: 'Семантический кеш',
}
function Params() {
  const { workspace, api, login, notify } = useHub()
  const cache = useQueryClient()
  const [settings, setSettings] = useState(workspace.settings)
  const editable = workspace.role === 'owner' && !api.demo
  const save = useMutation({
    mutationFn: async () => {
      if (api.demo) return
      if (settings.context_top_k > settings.retrieval_top_k)
        throw new Error('В контексте не может быть больше фрагментов, чем в выдаче.')
      if (settings.chunk_overlap >= settings.chunk_size)
        throw new Error('Перекрытие должно быть меньше размера фрагмента.')
      const patch = Object.fromEntries(
        Object.entries(settings).filter(([k, v]) => v !== workspace.settings[k as keyof Settings]),
      )
      await api.settings(patch)
      await cache.invalidateQueries({ queryKey: ['spaces'] })
      notify('Настройки сохранены')
    },
  })
  return (
    <form
      className="panel stack"
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate()
      }}
    >
      <h3>
        {workspace.name} · {roles[workspace.role]}
      </h3>
      <p className="hint">
        {api.demo
          ? 'Пример настроек. Сохранение доступно владельцу после входа.'
          : 'Модель эмбеддингов — ' + workspace.embedding_model}
      </p>
      {api.demo && (
        <button type="button" className="secondary self-start" onClick={login}>
          Войти <ArrowRight />
        </button>
      )}
      <fieldset disabled={!editable || save.isPending} className="stack min-w-0">
        <div className="grid gap-4 sm:grid-cols-2">
          <label>
            Метод поиска
            <select
              value={settings.search_mode}
              onChange={(e) =>
                setSettings({ ...settings, search_mode: e.target.value as Settings['search_mode'] })
              }
            >
              {Object.entries(modes).map(([k, v]) => (
                <option value={k} key={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
          <label>
            Разбиение текста
            <select
              value={settings.chunk_strategy}
              onChange={(e) =>
                setSettings({
                  ...settings,
                  chunk_strategy: e.target.value as Settings['chunk_strategy'],
                })
              }
            >
              <option value="structure">По структуре</option>
              <option value="sliding">С перекрытием</option>
              <option value="fixed">Фиксированное</option>
            </select>
          </label>
          {(
            [
              ['retrieval_top_k', 'Размер выдачи', 1, 100],
              ['context_top_k', 'Фрагментов в контексте', 1, 100],
              ['chunk_size', 'Размер фрагмента в токенах', 1, 8192],
              ['chunk_overlap', 'Перекрытие в токенах', 0, 8191],
            ] as const
          ).map(([key, title, min, max]) => (
            <label key={key}>
              {title}
              <input
                type="number"
                min={min}
                max={max}
                required
                value={Number.isNaN(settings[key]) ? '' : settings[key]}
                onChange={(e) => setSettings({ ...settings, [key]: e.target.valueAsNumber })}
              />
            </label>
          ))}
        </div>
        <p className="hint">
          Для применения нового разбиения к старым файлам запустите переиндексацию.
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          {(Object.keys(switches) as (keyof typeof switches)[]).map((k) => (
            <label key={k} className="check">
              <input
                type="checkbox"
                checked={settings[k]}
                onChange={(e) => setSettings({ ...settings, [k]: e.target.checked })}
              />
              {switches[k]}
            </label>
          ))}
        </div>
        <ErrorBox error={save.error} />
        {editable && (
          <button className="primary self-start">
            <Save />
            Сохранить
          </button>
        )}
      </fieldset>
    </form>
  )
}
function Access({ audit }: { audit: boolean }) {
  const { api, workspace } = useHub()
  const users = useQuery({
    queryKey: ['members', workspace.id],
    queryFn: () => (api.demo ? [] : api.members()),
    enabled: !audit,
  })
  const events = useQuery({
    queryKey: ['audit', workspace.id],
    queryFn: () => (api.demo ? [] : api.audit()),
    enabled: audit,
  })
  const query = audit ? events : users
  return (
    <div className="panel divide-y divide-line">
      {query.isPending && <Loading />}
      <ErrorBox error={query.error} />
      {query.data?.length === 0 && <p className="hint">Нет записей</p>}
      {audit
        ? events.data?.map((e) => (
            <div key={e.id} className="flex flex-wrap justify-between gap-3 py-3">
              <span>
                {date(e.created_at)} · {e.action}
              </span>
              <span>{e.result === 'success' ? 'Успешно' : 'Отказ'}</span>
            </div>
          ))
        : users.data?.map((u) => (
            <div key={u.user_id} className="flex flex-wrap justify-between gap-3 py-3">
              <span>{u.email}</span>
              <span>{roles[u.role]}</span>
            </div>
          ))}
    </div>
  )
}
export function SettingsPage() {
  const { workspace, api } = useHub()
  const [tab, setTab] = useState<'settings' | 'members' | 'audit'>('settings')
  return (
    <Page title="Настройки пространства" subtitle="Индексация, поиск и подготовка ответов">
      {!api.demo && admin(workspace) && (
        <Tabs
          value={tab}
          options={
            {
              settings: 'Параметры',
              members: 'Участники',
              ...(workspace.role === 'owner' ? { audit: 'Журнал' } : {}),
            } as Record<typeof tab, string>
          }
          onChange={setTab}
        />
      )}
      {tab === 'settings' ? <Params /> : <Access audit={tab === 'audit'} />}
    </Page>
  )
}
