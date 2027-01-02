import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import type { Live } from './api/live'
import { useHub } from './hub'
import { roles, type Member, type Role } from './types'
import { ErrorBox, Loading, Modal } from './ui'

function RoleDialog({ api, member, close }: { api: Live; member: Member; close: () => void }) {
  const { workspace, notify } = useHub()
  const cache = useQueryClient()
  const [role, setRole] = useState(member.role)
  const save = useMutation({
    mutationFn: () => api.setRole(member.user_id, role),
    onSuccess: async () => {
      await Promise.all(
        ['members', 'audit'].map((key) =>
          cache.invalidateQueries({ queryKey: [key, workspace.id] }),
        ),
      )
      notify('Роль изменена')
      close()
    },
  })
  return (
    <Modal
      title="Изменить роль"
      close={() => {
        if (!save.isPending) close()
      }}
    >
      <div className="stack">
        <p className="wrap-anywhere">
          {member.email} · {roles[member.role]}
        </p>
        <label>
          Новая роль
          <select
            disabled={save.isPending}
            value={role}
            onChange={(e) => setRole(e.target.value as Role)}
          >
            {Object.entries(roles).map(
              ([k, v]) =>
                (k !== 'owner' || workspace.role === 'owner') && (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ),
            )}
          </select>
        </label>
        <p className="hint">
          {
            {
              viewer: 'Читатель может искать документы и задавать вопросы.',
              member: 'Участник также может загружать документы.',
              admin:
                'Администратор может управлять участниками, удалять документы и видеть расходы.',
              owner:
                'Владелец получает полный доступ к управлению, включая смену владельцев и удаление пространства.',
            }[role]
          }
        </p>
        <ErrorBox error={save.error} />
        <button
          className="primary"
          disabled={save.isPending || role === member.role}
          onClick={() => save.mutate()}
        >
          Подтвердить изменение
        </button>
      </div>
    </Modal>
  )
}

export function Members({ api }: { api: Live }) {
  const { workspace, userId } = useHub()
  const [filter, setFilter] = useState('')
  const [member, setMember] = useState<Member>()
  const users = useQuery({
    queryKey: ['members', workspace.id],
    queryFn: () => api.members(),
    staleTime: 0,
  })
  const list = users.data?.filter((u) =>
    (u.email + ' ' + roles[u.role]).toLowerCase().includes(filter.trim().toLowerCase()),
  )
  return (
    <section className="panel stack">
      <h3>Участники {users.data && '· ' + users.data.length}</h3>
      <input
        aria-label="Поиск участников"
        placeholder="Почта или роль"
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
      />
      {users.isPending && <Loading />}
      <ErrorBox error={users.error} />
      {list?.length === 0 && <p className="hint">Нет совпадений</p>}
      <div className="divide-y divide-line">
        {list?.map((u) => (
          <div key={u.user_id} className="flex flex-wrap items-center gap-3 py-3">
            <strong className="mr-auto">
              {u.email}
              {userId === u.user_id && ' · Вы'}
            </strong>
            <span className="text-muted">{roles[u.role]}</span>
            {userId &&
              u.user_id !== userId &&
              (u.role !== 'owner' || workspace.role === 'owner') && (
                <button className="link" onClick={() => setMember(u)}>
                  Изменить роль
                </button>
              )}
          </div>
        ))}
      </div>
      {member && <RoleDialog api={api} member={member} close={() => setMember(undefined)} />}
    </section>
  )
}

export function AuditLog({ api }: { api: Live }) {
  const { workspace } = useHub()
  const [filter, setFilter] = useState('')
  const [denied, setDenied] = useState(false)
  const events = useQuery({
    queryKey: ['audit', workspace.id],
    queryFn: () => api.audit(),
    staleTime: 0,
  })
  const list = events.data?.filter(
    (e) =>
      (!denied || e.result === 'denied') &&
      [e.action, e.actor_id, e.request_id, e.object_id]
        .join(' ')
        .toLowerCase()
        .includes(filter.trim().toLowerCase()),
  )
  return (
    <section className="panel stack">
      <h3>Журнал изменений</h3>
      <input
        aria-label="Поиск событий"
        placeholder="Действие или идентификатор"
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
      />
      <label className="check">
        <input type="checkbox" checked={denied} onChange={(e) => setDenied(e.target.checked)} />
        Только отказы
      </label>
      {events.isPending && <Loading />}
      <ErrorBox error={events.error} />
      {list?.length === 0 && <p className="hint">Нет записей</p>}
      <div className="divide-y divide-line">
        {list?.map((e) => (
          <details key={e.id} className="py-3">
            <summary>
              {new Date(e.created_at).toLocaleString('ru')} · {e.action}{' '}
              <span className={'tag ' + (e.result === 'success' ? '' : 'bad')}>
                {e.result === 'success' ? 'Успешно' : 'Отказ'}
              </span>
            </summary>
            <div className="hint mt-2">
              <p>Инициатор · {e.actor_id || 'Оператор'}</p>
              {e.object_id && <p>Объект · {e.object_id}</p>}
              {e.request_id && <p>Запрос · {e.request_id}</p>}
            </div>
          </details>
        ))}
      </div>
    </section>
  )
}
