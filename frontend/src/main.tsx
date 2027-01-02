import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import '@fontsource-variable/inter'
import './styles.css'
import './appearance.css'
import { App } from './App'
import { Client } from './api/client'
import { flashMode, localMode, orbita } from './orbita'
import { Loading } from './ui'

const reader = localMode ? orbita<ConstructorParameters<typeof Client>[0]>('session') : null
function Start() {
  const [state, setState] = useState<'boot' | 'offline' | 'demo'>(reader ? 'boot' : 'demo')
  const [pair, setPair] = useState<ConstructorParameters<typeof Client>[0]>()
  useEffect(() => {
    reader?.then(setPair, () => setState('offline'))
  }, [])
  if (pair || state === 'demo') return <Root initial={pair} />
  return (
    <main className="grid min-h-dvh place-items-center p-5">
      {state === 'boot' ? (
        <Loading />
      ) : (
        <div className="panel stack max-w-md">
          <h2>Орбита недоступна</h2>
          <p>
            Проверьте локальный FastAPI на порту {flashMode ? 18084 : 18083} и учётную запись
            читателя.
          </p>
          <button className="primary" onClick={() => location.reload()}>
            Повторить
          </button>
          <button className="secondary" onClick={() => setState('demo')}>
            Открыть демо на 10 документах
          </button>
        </div>
      )}
    </main>
  )
}

function Root({ initial }: { initial?: ConstructorParameters<typeof Client>[0] }) {
  const [session, setSession] = useState<{ client?: Client; expired?: boolean; key: number }>(
    () => ({
      key: 0,
      client: initial ? new Client(initial, () => switchSession(undefined, true)) : undefined,
    }),
  )
  function switchSession(client?: Client, expired = false) {
    setSession((s) => ({ client, expired, key: s.key + 1 }))
  }
  return (
    <Session
      key={session.key}
      client={session.client}
      expired={session.expired}
      switchSession={switchSession}
    />
  )
}
function Session(props: React.ComponentProps<typeof App>) {
  const [cache] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { retry: false, staleTime: 20000, refetchOnWindowFocus: false },
        },
      }),
  )
  return (
    <QueryClientProvider client={cache}>
      <App {...props} />
    </QueryClientProvider>
  )
}
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Start />
  </StrictMode>,
)
