import { readFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { defineConfig, loadEnv, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// Opt-in, loopback-only demo. Neither account file is in Vite's serving root.
function orbitaDev(orbitaTarget: string): Plugin {
  return {
    name: 'orbita-local',
    apply: 'serve',
    configureServer(server) {
      server.middlewares.use('/__orbita', async (req, res) => {
        res.setHeader('Cache-Control', 'no-store')
        const { host, origin } = req.headers
        if (
          req.method !== 'POST' ||
          req.socket.remoteAddress !== '127.0.0.1' ||
          !host ||
          !/^(?:127\.0\.0\.1|localhost):\d+$/.test(host) ||
          origin !== 'http://' + host ||
          req.headers['x-orbita'] !== '1'
        ) {
          res.writeHead(403).end()
          return
        }
        try {
          const root = resolve(server.config.root, '..')
          res.setHeader('Content-Type', 'application/json')
          if (req.url === '/audit') {
            const read = async (file: string) => {
              const data = await readFile(resolve(root, 'datasets/orbita', file), 'utf8')
              return data
                .trim()
                .split('\n')
                .map((line) => JSON.parse(line))
            }
            const [questions, base, expanded, improved, advanced] = await Promise.all(
              [
                'questions.jsonl',
                'results/150.jsonl',
                'results/188.jsonl',
                'results/188-v2.jsonl',
                'results/988-v2.jsonl',
              ].map(read),
            )
            res.end(JSON.stringify({ questions, base, expanded, improved, advanced }))
            return
          }
          if (req.url !== '/session') {
            res.writeHead(404).end()
            return
          }
          const body = await readFile(resolve(root, 'orbita/.local/viewer.json'), 'utf8')
          const login = await fetch(orbitaTarget + '/api/v1/auth/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body,
            redirect: 'error',
            signal: AbortSignal.timeout(8000),
          })
          if (!login.ok) throw new Error('Viewer unavailable')
          const { access_token, refresh_token } = await login.json()
          res.end(JSON.stringify({ access_token, refresh_token }))
        } catch {
          res.writeHead(503).end('{}')
        }
      })
    },
  }
}

export default defineConfig(({ mode }) => {
  const orbita = mode === 'orbita' || mode === 'orbita-local'
  const target = orbita
    ? mode === 'orbita'
      ? 'http://127.0.0.1:18084'
      : 'http://127.0.0.1:18083'
    : loadEnv(mode, process.cwd(), 'API_TARGET').API_TARGET || 'http://127.0.0.1:8000'
  const proxy = { '/api/v1': { target, changeOrigin: true } }
  return {
    plugins: [react(), tailwindcss(), orbita && orbitaDev(target)],
    server: { proxy, ...(orbita && { host: '127.0.0.1', cors: false }) },
    preview: { proxy },
  }
})
