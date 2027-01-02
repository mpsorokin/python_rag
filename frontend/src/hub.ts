import { createContext, useContext } from 'react'
import type { Demo } from './demo'
import type { Live } from './api/live'
import type { Answer, Doc, Workspace } from './types'
export type PageName = 'chat' | 'documents' | 'search' | 'lab' | 'analytics' | 'settings'
export const titles: Record<PageName, string> = {
  chat: 'Чат с документами',
  documents: 'Документы',
  search: 'Поиск',
  lab: 'Лаборатория',
  analytics: 'Аналитика',
  settings: 'Настройки',
}
export type Hub = {
  api: Live | Demo
  workspace: Workspace
  userId?: string
  recordAnswer: (answer: Answer) => void
  docs: Doc[]
  docsLoading: boolean
  docsError: Error | null
  openDoc: (doc: Doc) => void
  upload: () => void
  login: () => void
  go: (page: PageName, chat?: string, doc?: string) => void
  notify: (message: string) => void
}
export const Context = createContext<Hub | null>(null)
export function useHub() {
  return useContext(Context)!
}
