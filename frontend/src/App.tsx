import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  ArrowRight,
  Building2,
  ChartColumn,
  Check,
  ChevronsUpDown,
  ChevronRight,
  CircleHelp,
  Ellipsis,
  Files,
  FlaskConical,
  LogIn,
  LogOut,
  MessageSquare,
  PanelLeft,
  Plus,
  Search,
  Settings2,
  Trash2,
  X,
} from 'lucide-react'
import { flashMode, localMode } from './orbita'
import { Live } from './api/live'
import { Client } from './api/client'
import { Demo, sample } from './demo'
import { Context, titles, type PageName } from './hub'
import { admin, roles, processing, type Chat, type Doc, type Workspace, type User } from './types'
import { ErrorBox, IconButton, Loading, Modal, Tabs } from './ui'
import { ChatPage } from './Chat'
import { Appearance } from './Appearance'
import { Documents, Upload, Preview } from './Documents'
import { SearchPage, Lab } from './Search'
import { SettingsPage } from './Workspace'
import { Dashboard } from './Dashboard'
import { emptyStats, addAnswer } from './stats'

type SessionProps = {
  client?: Client
  expired?: boolean
  switchSession: (client?: Client, expired?: boolean) => void
}
function Auth({ close, switchSession, expired }: SessionProps & { close: () => void }) {
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const register = mode === 'register'
  const auth = useMutation({
    mutationFn: (data: FormData) =>
      Client.login(
        String(data.get('email')).trim(),
        String(data.get('password')),
        () => switchSession(undefined, true),
        register,
        String(data.get('invitation') || '').trim() || undefined,
      ),
    onSuccess: (client) => switchSession(client),
  })
  return (
    <Modal
      title="KnowledgeHub"
      close={() => {
        if (!auth.isPending) close()
      }}
    >
      <Tabs
        options={{ login: 'Вход', register: 'Регистрация' }}
        value={mode}
        onChange={(v) => {
          if (!auth.isPending) {
            auth.reset()
            setMode(v)
          }
        }}
      />
      {expired && <p className="hint">Сеанс завершён. Войдите снова.</p>}
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault()
          auth.mutate(new FormData(e.currentTarget))
        }}
      >
        <label>
          Электронная почта
          <input
            type="email"
            name="email"
            autoComplete="email"
            required
            placeholder="name@company.example"
          />
        </label>
        <label>
          Пароль
          <input
            type="password"
            autoComplete={register ? 'new-password' : 'current-password'}
            required
            name="password"
            minLength={register ? 8 : 1}
            maxLength={256}
            placeholder={register ? 'Не менее 8 символов' : 'Введите пароль'}
          />
        </label>
        {register && (
          <label>
            Код приглашения
            <input name="invitation" maxLength={256} placeholder="Если есть" />
          </label>
        )}
        <ErrorBox error={auth.error} />
        <button className="primary" disabled={auth.isPending}>
          {register ? 'Создать аккаунт' : 'Войти'} <ArrowRight />
        </button>
        <p className="hint">
          Вход подключает к API KnowledgeHub. Сеанс действует до перезагрузки страницы.
        </p>
      </form>
    </Modal>
  )
}

export function App(props: SessionProps) {
  const { client, switchSession } = props
  const query = useQueryClient()
  const [selected, setSelected] = useState('')
  const [modal, setModal] = useState<'login' | 'spaces' | 'account' | null>(
    props.expired ? 'login' : null,
  )
  const close = () => setModal(null)
  const profile = useQuery({
    queryKey: ['me'],
    queryFn: () => client!.json<User>('/auth/me'),
    enabled: !!client,
  })
  const spaces = useQuery({
    queryKey: ['spaces'],
    queryFn: () => client!.list<Workspace>('/workspaces'),
    enabled: !!client,
  })
  const list = client ? spaces.data || [] : [sample]
  const workspace = list.find((w) => w.id === selected) ?? list[0]
  const create = useMutation({
    mutationFn: (name: string) => client!.json<Workspace>('/workspaces', 'POST', { name }),
    onSuccess: async (w) => {
      query.setQueryData<Workspace[]>(['spaces'], (prev) => [w, ...(prev || [])])
      setSelected(w.id)
      close()
    },
  })
  const logout = useMutation({
    mutationFn: () => client!.logout(),
    onSuccess: () => switchSession(),
  })
  const openAccount = () => setModal(client ? 'account' : 'login')
  const openSpaces = () => {
    create.reset()
    setModal('spaces')
  }
  return (
    <>
      {workspace ? (
        <Shell
          key={workspace.id}
          workspace={workspace}
          client={client}
          user={profile.data}
          account={openAccount}
          spaces={openSpaces}
        />
      ) : (
        <main className="grid min-h-dvh place-items-center bg-canvas p-6">
          <div className="fixed top-3 right-4">
            <Appearance />
          </div>
          <div className="panel stack w-full max-w-md text-center">
            <img src="/mark.svg" width="48" alt="" className="mx-auto" />
            {spaces.isPending ? (
              <Loading />
            ) : spaces.error ? (
              <>
                <ErrorBox error={spaces.error} />
                <button className="secondary" onClick={() => spaces.refetch()}>
                  Повторить
                </button>
              </>
            ) : (
              <>
                <h2>Первое пространство</h2>
                <p className="text-muted">Создайте пространство для документов и личных чатов.</p>
                <button className="primary" onClick={openSpaces}>
                  <Plus />
                  Создать пространство
                </button>
              </>
            )}
            <button className="link" onClick={openAccount}>
              {profile.data?.email || 'Профиль'}
            </button>
          </div>
        </main>
      )}
      {modal === 'login' && <Auth {...props} close={close} />}
      {modal === 'spaces' && (
        <Modal title="Пространства" close={close}>
          {list.map((w) => (
            <button
              key={w.id}
              className="row-button mb-2"
              onClick={() => {
                setSelected(w.id)
                close()
              }}
            >
              <Building2 />
              <span className="grow truncate text-left">{w.name}</span>
              {w.id === workspace?.id && <Check className="text-teal" />}
            </button>
          ))}
          {client ? (
            <form
              className="stack mt-5"
              onSubmit={(e) => {
                e.preventDefault()
                const name = String(new FormData(e.currentTarget).get('name')).trim()
                if (name) create.mutate(name)
              }}
            >
              <label>
                Новое пространство
                <input placeholder="Название" name="name" required maxLength={200} />
              </label>
              <ErrorBox error={create.error} />
              <button disabled={create.isPending} className="primary">
                <Plus />
                Создать
              </button>
            </form>
          ) : (
            <button className="secondary mt-4 w-full" onClick={openAccount}>
              Войти в своё пространство <ArrowRight />
            </button>
          )}
        </Modal>
      )}
      {modal === 'account' && (
        <Modal title="Мой профиль" close={close}>
          <div className="stack">
            <p className="wrap-anywhere">{profile.data?.email}</p>
            {workspace && (
              <p className="hint">
                {workspace.name} · {roles[workspace.role]}
              </p>
            )}
            <ErrorBox error={profile.error || logout.error} />
            <button
              className="secondary"
              onClick={() => logout.mutate()}
              disabled={logout.isPending}
            >
              <LogOut /> Выйти
            </button>
            {logout.error && (
              <button className="link" onClick={() => switchSession()}>
                Закрыть локальный сеанс
              </button>
            )}
          </div>
        </Modal>
      )}
    </>
  )
}
const nav = [
  ['documents', Files],
  ['search', Search],
  ['lab', FlaskConical],
  ['analytics', ChartColumn],
] as const
type ShellProps = {
  workspace: Workspace
  client?: Client
  user?: User
  account: () => void
  spaces: () => void
}
function Shell({ workspace, client, user, account, spaces }: ShellProps) {
  const email = user?.email
  const [stats, setStats] = useState(emptyStats)
  const cache = useQueryClient()
  const [api] = useState(() => (client ? new Live(client, workspace.id) : new Demo()))
  const [route, setRoute] = useState<{ page: PageName; chat?: string; doc?: string; key: number }>({
    page: 'chat',
    key: 0,
  })
  const [mobile, setMobile] = useState(false)
  const [collapsed, setCollapsed] = useState(false)
  const [modal, setModal] = useState<'help' | 'upload' | null>(null)
  const [doc, setDoc] = useState<Doc>()
  const [edit, setEdit] = useState<Chat>()
  const [confirm, setConfirm] = useState(false)
  const [toast, setToast] = useState('')
  const side = useRef<HTMLElement>(null)
  const small = () => window.matchMedia('(max-width: 800px)').matches
  const { page, chat } = route
  const dashboardTitle = admin(workspace) ? 'Админка' : titles.analytics
  const pageTitle = page === 'analytics' ? dashboardTitle : titles[page]
  const docs = useQuery({
    queryKey: ['docs', workspace.id],
    queryFn: () => api.documents(),
    refetchInterval: (q) => (q.state.data?.some(processing) ? 3000 : false),
    refetchOnWindowFocus: true,
  })
  const chats = useQuery({ queryKey: ['chats', workspace.id], queryFn: () => api.chats() })
  const changeChat = useMutation({
    mutationFn: async ({ id, title }: { id: string; title?: string }) => {
      if (title) await api.rename(id, title)
      else await api.deleteChat(id)
    },
    onSuccess: (_, vars) => {
      if (!vars.title && vars.id === chat) go('chat')
      cache.invalidateQueries({ queryKey: ['chats', workspace.id] })
      setEdit(undefined)
    },
  })
  function go(page: PageName, chat?: string, doc?: string) {
    setMobile(false)
    setDoc(undefined)
    setModal(null)
    setRoute((r) => ({ page, chat, doc, key: r.key + 1 }))
  }
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (e.key === 'Escape') setMobile(false)
      if (
        (e.ctrlKey || e.metaKey) &&
        e.key.toLowerCase() === 'k' &&
        !document.querySelector('dialog[open]')
      ) {
        e.preventDefault()
        go('chat')
        requestAnimationFrame(() => document.querySelector('textarea')?.focus())
      }
    }
    function resize() {
      if (!small()) setMobile(false)
    }
    window.addEventListener('keydown', key)
    window.addEventListener('resize', resize)
    return () => {
      window.removeEventListener('keydown', key)
      window.removeEventListener('resize', resize)
    }
  }, [])
  useEffect(() => {
    if (mobile) side.current?.querySelector('button')?.focus()
  }, [mobile])
  useEffect(() => {
    if (toast) {
      const id = setTimeout(() => setToast(''), 3500)
      return () => clearTimeout(id)
    }
  }, [toast])
  useEffect(() => {
    document.title = pageTitle + ' · KnowledgeHub'
  }, [pageTitle])
  function chatAction(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const title = String(new FormData(e.currentTarget).get('title') || '').trim()
    if (confirm || title) changeChat.mutate({ id: edit!.id, title: confirm ? undefined : title })
  }
  const files = docs.data || []
  const orbita = localMode && !api.demo && workspace.name === 'Орбита · База знаний'
  const guest = orbita && workspace.role === 'viewer'
  const active = chats.data?.find((c) => c.id === chat)
  return (
    <Context.Provider
      value={{
        workspace,
        userId: user?.id,
        recordAnswer: (answer) => setStats((prev) => addAnswer(prev, answer)),
        api,
        docs: files,
        docsLoading: docs.isPending,
        docsError: docs.error,
        openDoc: setDoc,
        upload: () => setModal('upload'),
        login: account,
        go,
        notify: setToast,
      }}
    >
      <div className="flex h-dvh overflow-hidden">
        {mobile && (
          <button
            className="fixed inset-0 z-30 bg-slate-950/25"
            onClick={() => setMobile(false)}
            aria-label="Скрыть меню"
          />
        )}
        <aside
          ref={side}
          className={'sidebar ' + (mobile ? 'mobile ' : '') + (collapsed ? 'collapsed' : '')}
        >
          <div className="brand">
            <img width="33" height="33" src="/mark.svg" alt="" />
            KnowledgeHub
            <IconButton
              className="close-side ml-auto"
              label="Закрыть меню"
              onClick={() => setMobile(false)}
            >
              <X />
            </IconButton>
          </div>
          <button
            className="workspace"
            onClick={() => {
              setMobile(false)
              spaces()
            }}
          >
            <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-mint text-teal">
              <Building2 size={18} />
            </span>
            <span className="truncate font-semibold" title={workspace.name}>
              {orbita ? 'Орбита' : workspace.name}
            </span>
            <ChevronsUpDown className="ml-auto text-muted" size={16} />
          </button>
          <button className="primary new-chat" onClick={() => go('chat')}>
            <Plus size={19} />
            Новый чат<kbd>Ctrl K</kbd>
          </button>
          <nav className="grid gap-1">
            {nav.map(([key, Icon]) => (
              <button
                key={key}
                className="nav-item"
                aria-current={page === key ? 'page' : undefined}
                onClick={() => go(key)}
              >
                <Icon />
                {key === 'analytics' ? dashboardTitle : titles[key]}
                {key === 'documents' && <span className="count">{files.length}</span>}
              </button>
            ))}
          </nav>
          <div className="recent">Недавние чаты</div>
          <div className="min-h-0 flex-1 overflow-y-auto">
            {chats.isPending ? (
              <Loading />
            ) : chats.error ? (
              <ErrorBox error={chats.error} />
            ) : !chats.data.length ? (
              <p className="px-3 text-sm text-muted">Здесь появятся ваши диалоги</p>
            ) : (
              chats.data.map((c) => (
                <div key={c.id} className={'history-row group ' + (chat === c.id ? 'active' : '')}>
                  <button title={c.title} onClick={() => go('chat', c.id)}>
                    <MessageSquare size={16} />
                    <span className="truncate">{c.title}</span>
                  </button>
                  <IconButton
                    label={'Действия · ' + c.title}
                    className="more"
                    onClick={() => {
                      changeChat.reset()
                      setConfirm(false)
                      setEdit(c)
                    }}
                  >
                    <Ellipsis size={16} />
                  </IconButton>
                </div>
              ))
            )}
          </div>
          <div className="mt-3">
            <button
              className="nav-item w-full"
              aria-current={page === 'settings' ? 'page' : undefined}
              onClick={() => go('settings')}
            >
              <Settings2 />
              Настройки
            </button>
          </div>
          <button
            className="profile"
            onClick={() => {
              setMobile(false)
              account()
            }}
          >
            <span className="avatar">
              {api.demo ? 'АО' : guest ? 'ГО' : email?.[0]?.toUpperCase() || 'Я'}
            </span>
            <span className="min-w-0 text-left">
              <strong className="block truncate font-semibold">
                {api.demo ? 'Алексей Орлов' : guest ? 'Гость Орбиты' : email || 'Мой профиль'}
              </strong>
              <span className="text-xs text-muted">{roles[workspace.role]}</span>
            </span>
            <ChevronRight className="ml-auto text-muted" size={16} />
          </button>
        </aside>
        <main className="flex min-w-0 flex-1 flex-col" inert={mobile}>
          <header className="topbar">
            <IconButton
              label="Панель навигации"
              onClick={() => (small() ? setMobile(!mobile) : setCollapsed(!collapsed))}
            >
              <PanelLeft size={19} />
            </IconButton>
            <div className="mx-1 h-[18px] border-l border-line" />
            <span className="truncate font-semibold">{active?.title || pageTitle}</span>
            <div className="ml-auto flex shrink-0 items-center gap-2 sm:gap-4">
              {api.demo && (
                <>
                  <button className="demo-badge" onClick={() => setModal('help')}>
                    <i />
                    Демо<span>-режим</span>
                  </button>
                  <button className="secondary login" onClick={account}>
                    <LogIn size={16} />
                    Войти
                  </button>
                </>
              )}
              {localMode &&
                !api.demo &&
                workspace.embedding_model === 'Qwen3-Embedding-0.6B-Q8_0' && (
                  <button
                    className="demo-badge"
                    title="Открыть лабораторию"
                    onClick={() => go('lab')}
                  >
                    <i />
                    {flashMode ? (
                      <>
                        M3.1 Flash<span> · MiniMax</span>
                      </>
                    ) : (
                      <>
                        Qwen3<span> · локально</span>
                      </>
                    )}
                  </button>
                )}
              <Appearance />
              <IconButton className="help" label="Справка" onClick={() => setModal('help')}>
                <CircleHelp size={19} />
              </IconButton>
            </div>
          </header>
          <div className="min-h-0 flex-1 overflow-auto" key={route.key}>
            {page === 'chat' && (
              <ChatPage
                id={chat}
                filter={route.doc}
                onCreated={(id) => setRoute((r) => ({ ...r, chat: id }))}
              />
            )}
            {page === 'documents' && <Documents />}
            {page === 'search' && <SearchPage />}
            {page === 'lab' && <Lab />}
            {page === 'analytics' && <Dashboard stats={stats} />}
            {page === 'settings' && <SettingsPage />}
          </div>
        </main>
      </div>
      {modal === 'help' && (
        <Modal title="Как работать с KnowledgeHub" close={() => setModal(null)}>
          <div className="stack leading-relaxed">
            {api.demo && (
              <p className="hint">
                Демо работает в этой вкладке. Поиск подбирает выдержки по ключевым словам из
                примеров проекта. Модель не вызывается. При перезагрузке изменения сбросятся.
              </p>
            )}
            <p>
              Выберите документы и задайте вопрос. Нажмите на номер в ответе, чтобы сверить его с
              цитатой.
            </p>
            <p>
              «Поиск» показывает фрагменты без генерации. «Лаборатория» сравнивает два варианта
              поиска. Раздел «{dashboardTitle}» показывает состояние базы и статистику сеанса.
            </p>
            <p className="text-muted">
              Enter отправляет вопрос, Shift + Enter добавляет строку, Ctrl + K открывает новый чат.
            </p>
            {api.demo && (
              <button
                className="primary"
                onClick={() => {
                  setModal(null)
                  account()
                }}
              >
                Войти в KnowledgeHub
              </button>
            )}
          </div>
        </Modal>
      )}
      {modal === 'upload' && <Upload close={() => setModal(null)} />}
      {doc && (
        <Preview doc={files.find((d) => d.id === doc.id) ?? doc} close={() => setDoc(undefined)} />
      )}
      {edit && (
        <Modal title={confirm ? 'Удалить чат?' : 'Изменить чат'} close={() => setEdit(undefined)}>
          <form className="stack" onSubmit={chatAction}>
            {confirm ? (
              <p>Чат «{edit.title}» и его сообщения будут удалены.</p>
            ) : (
              <label>
                Название
                <input name="title" defaultValue={edit.title} required maxLength={200} />
              </label>
            )}
            <ErrorBox error={changeChat.error} />
            <div className="flex justify-between gap-2">
              {confirm ? (
                <button type="button" className="secondary" onClick={() => setConfirm(false)}>
                  Отмена
                </button>
              ) : (
                <button type="button" className="danger" onClick={() => setConfirm(true)}>
                  <Trash2 />
                  Удалить
                </button>
              )}
              <button className={confirm ? 'danger' : 'primary'} disabled={changeChat.isPending}>
                {confirm ? 'Удалить чат' : 'Сохранить'}
              </button>
            </div>
          </form>
        </Modal>
      )}
      {toast && (
        <div role="status" className="toast">
          {toast}
        </div>
      )}
    </Context.Provider>
  )
}
