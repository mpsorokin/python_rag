import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, Save } from 'lucide-react'
import { useHub } from './hub'
import { modes, roles, type Settings } from './types'
import { ErrorBox, Page } from './ui'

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
              ['context_top_k', 'Максимум фрагментов для модели', 1, 100],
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
          Поиск отбирает кандидатов в пределах размера выдачи. Модель получает только те фрагменты,
          которые помещаются в контекст с учётом лимита. В ответе видны только процитированные
          источники. Для применения нового разбиения к старым файлам запустите переиндексацию.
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

export function SettingsPage() {
  return (
    <Page title="Настройки пространства" subtitle="Индексация, поиск и подготовка ответов">
      <Params />
    </Page>
  )
}
