import { useState } from 'react'
import { useQuery, useQueryClient, useIsFetching } from '@tanstack/react-query'
import { ArrowUpRight, CheckCircle2, CircleAlert, Files, RefreshCw, Settings2 } from 'lucide-react'
import { useHub } from './hub'
import { admin, modes, processing, roles, type Metric } from './types'
import { Cards, ErrorBox, formatSize, Loading, number, Page, Tabs } from './ui'
import { type SessionStats } from './stats'
import { Activity } from './Activity'
import { Members, AuditLog } from './Access'

function Formats() {
  const { api, workspace } = useHub()
  const [metric, setMetric] = useState<Metric>('documents')
  const summary = useQuery({
    queryKey: ['summary', workspace.id, metric],
    queryFn: () => api.summary(metric),
    staleTime: 0,
  })
  const value = (n: number) => (metric === 'bytes' ? formatSize(n) : number(n))
  const data = summary.data
  return (
    <section className="panel stack">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3>Публикации по форматам</h3>
        <select
          className="w-auto"
          value={metric}
          aria-label="Метрика"
          onChange={(e) => setMetric(e.target.value as Metric)}
        >
          <option value="documents">Документы</option>
          <option value="chunks">Фрагменты</option>
          <option value="tokens">Токены</option>
          <option value="bytes">Размер</option>
        </select>
      </div>
      {summary.isPending && <Loading />}
      <ErrorBox error={summary.error} />
      {data && (
        <>
          <strong className="text-xl">
            Всего {api.demo && metric === 'tokens' ? '≈ ' : ''}
            {value(data.total)}
          </strong>
          {!data.total && <p className="hint">Пока нет опубликованных данных.</p>}
          {Object.entries(data.by_format)
            .sort((a, b) => b[1] - a[1])
            .map(([k, v]) => (
              <div key={k}>
                <div className="mb-1 flex justify-between text-sm">
                  <span>{k.toUpperCase()}</span>
                  <strong>{value(v)}</strong>
                </div>
                <progress aria-label={k} className="w-full" max={data.total || 1} value={v} />
              </div>
            ))}
        </>
      )}
    </section>
  )
}

function Library({ stats }: { stats: SessionStats }) {
  const { api, workspace, docs, docsLoading, docsError, go, openDoc, login } = useHub()
  const failed = docs.filter((d) => d.status === 'failed')
  const pending = docs.filter(processing)
  const problems = [...failed, ...pending]
  const { settings } = workspace
  const demo = api.demo ? api.stats() : null
  return (
    <div className="space-y-4">
      <ErrorBox error={docsError} />
      {docsLoading ? (
        <Loading />
      ) : (
        !docsError && (
          <>
            <Cards
              entries={{
                Документы: docs.length,
                'Доступны в поиске': docs.filter((d) => d.searchable).length,
                'В обработке': pending.length,
                'Ошибки индексации': failed.length,
              }}
            />
            <section className="panel">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h3 className="flex items-center gap-2">
                  {failed.length ? (
                    <CircleAlert className="text-amber-800" />
                  ) : pending.length ? (
                    <RefreshCw className="animate-spin text-teal" />
                  ) : (
                    <CheckCircle2 className="text-teal" />
                  )}
                  {failed.length
                    ? 'Проверьте ошибки индексации'
                    : pending.length
                      ? 'Идёт индексация'
                      : docs.length
                        ? 'Индексация завершена'
                        : 'База пока пуста'}
                </h3>
                <button className="link flex items-center gap-1" onClick={() => go('documents')}>
                  К документам <ArrowUpRight size={16} />
                </button>
              </div>
              {!!problems.length && (
                <div className="mt-3 max-h-56 divide-y divide-line overflow-auto">
                  {problems.map((d) => (
                    <button
                      key={d.id}
                      className="flex w-full items-center gap-3 py-2 text-left hover:text-teal"
                      onClick={() => openDoc(d)}
                    >
                      <Files />
                      <span className="grow truncate">{d.filename}</span>
                      {d.status === 'failed' ? (
                        <span className="tag bad">Ошибка</span>
                      ) : (
                        <span className="tag waiting">В работе</span>
                      )}
                    </button>
                  ))}
                </div>
              )}
            </section>
          </>
        )
      )}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Formats />
        <div className="grid min-w-0 content-start gap-4">
          <section className="panel stack">
            <div className="flex items-center justify-between gap-2">
              <h3>Поиск и ответы</h3>
              <button className="link flex items-center gap-1" onClick={() => go('settings')}>
                <Settings2 /> Параметры
              </button>
            </div>
            <div className="flex justify-between gap-3">
              <span className="text-muted">Метод</span>
              <strong>{modes[settings.search_mode]}</strong>
            </div>
            {api.demo ? (
              <p className="hint">
                Демо цитирует лучшее совпадение по ключевым словам. Модель не вызывается.
              </p>
            ) : (
              <>
                <div className="flex justify-between gap-3">
                  <span className="text-muted">Размер выдачи</span>
                  <strong>{settings.retrieval_top_k}</strong>
                </div>
                <div className="flex justify-between gap-3">
                  <span className="text-muted">Фрагменты для модели</span>
                  <strong>до {settings.context_top_k}</strong>
                </div>
                <p className="hint">
                  Один документ может дать несколько фрагментов. В источниках ответа видны только
                  те, на которые сослалась модель.
                </p>
              </>
            )}
            <button
              className="link mt-auto flex items-center gap-1 self-start"
              onClick={() => go('lab')}
            >
              Сравнить методы поиска <ArrowUpRight size={16} />
            </button>
          </section>
          <section className="panel stack">
            <h3>Мой сеанс</h3>
            <dl className="grid grid-cols-2 gap-3">
              {Object.entries({
                Ответы: stats.replies,
                'С источниками': stats.cited,
                'Недостаточно данных': stats.missing,
                ...(!api.demo && {
                  'В среднем на ответ': stats.replies
                    ? number(Math.round(stats.ms / stats.replies)) + ' мс'
                    : '—',
                }),
              }).map(([label, value]) => (
                <div key={label}>
                  <dt className="hint">{label}</dt>
                  <dd className="mt-1 text-lg font-semibold">{value}</dd>
                </div>
              ))}
            </dl>
            <p className="hint">
              Включая разовые ответы и новые варианты до смены пространства или перезагрузки.{' '}
              {!api.demo && 'Токенов на ответы — ' + number(stats.tokens) + '.'}
            </p>
          </section>
        </div>
      </div>
      {demo && (
        <section className="panel stack">
          <h3>История демо</h3>
          <p>
            Чатов с учётом примеров — {demo[1]}. Ответов — {demo[2]}. Полезных оценок — {demo[3]}.
          </p>
          <button className="secondary self-start" onClick={login}>
            Войти для управления пространством <ArrowUpRight />
          </button>
        </section>
      )}
      {!admin(workspace) && (
        <p className="hint">
          Расходы, статистика моделей и управление участниками доступны владельцу и администратору.
          Чтобы войти с другой учётной записью, выйдите из{' '}
          <button className="link" onClick={login}>
            профиля
          </button>{' '}
          и нажмите «Войти».
        </p>
      )}
    </div>
  )
}

type Tab = 'activity' | 'library' | 'members' | 'audit'
export function Dashboard({ stats }: { stats: SessionStats }) {
  const { workspace, api } = useHub()
  const elevated = admin(workspace) && !api.demo
  const [tab, setTab] = useState<Tab>(elevated ? 'activity' : 'library')
  const cache = useQueryClient()
  const queries = {
    type: 'active' as const,
    predicate: ({ queryKey }: { queryKey: readonly unknown[] }) =>
      queryKey[1] === workspace.id &&
      ['docs', 'summary', 'usage', 'analytics', 'members', 'audit'].includes(String(queryKey[0])),
  }
  const busy = useIsFetching(queries) > 0
  return (
    <Page
      title={admin(workspace) ? 'Панель управления' : 'Аналитика'}
      subtitle={workspace.name + ' · ' + (api.demo ? 'Демо' : roles[workspace.role])}
      actions={
        <button
          className="secondary"
          aria-label="Обновить"
          disabled={busy}
          onClick={() => cache.refetchQueries(queries)}
        >
          <RefreshCw className={busy ? 'animate-spin' : ''} />{' '}
          <span className="hidden sm:inline">Обновить</span>
        </button>
      }
    >
      {elevated && (
        <Tabs
          value={tab}
          onChange={setTab}
          options={
            {
              activity: 'Статистика',
              library: 'База знаний',
              members: 'Участники',
              ...(workspace.role === 'owner' ? { audit: 'Журнал' } : {}),
            } as Record<Tab, string>
          }
        />
      )}
      {(!elevated || tab === 'library') && <Library stats={stats} />}
      {elevated && tab === 'activity' && <Activity api={api} />}
      {elevated && tab === 'members' && <Members api={api} />}
      {elevated && tab === 'audit' && workspace.role === 'owner' && <AuditLog api={api} />}
    </Page>
  )
}
