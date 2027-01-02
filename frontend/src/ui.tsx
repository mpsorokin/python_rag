import { useEffect, useRef, type ReactNode, type ButtonHTMLAttributes } from 'react'
import { AlertCircle, LoaderCircle, X } from 'lucide-react'

export function IconButton({
  label,
  className = '',
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button
      type="button"
      className={'icon ' + className}
      title={label}
      aria-label={label}
      {...props}
    />
  )
}
export function Modal({
  title,
  children,
  close,
  wide = false,
}: {
  title: string
  children: ReactNode
  close: () => void
  wide?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return (
    <dialog
      ref={ref}
      aria-label={title}
      className={wide ? 'wide' : ''}
      onCancel={(e) => {
        e.preventDefault()
        close()
      }}
      onClick={(e) => {
        if (e.target === ref.current) close()
      }}
    >
      <div className="p-5 sm:p-6">
        <header className="mb-5 flex items-center justify-between gap-3">
          <h2 className="break-all">{title}</h2>
          <IconButton label="Закрыть" onClick={close}>
            <X />
          </IconButton>
        </header>
        {children}
      </div>
    </dialog>
  )
}
export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null
  return (
    <div
      role="alert"
      className="my-3 flex items-start gap-2 rounded-xl bg-red-50 p-3 text-sm text-red-800"
    >
      <AlertCircle className="mt-0.5" />
      <span className="wrap-anywhere">
        {error instanceof Error ? error.message : String(error)}
      </span>
    </div>
  )
}
export function Loading() {
  return (
    <div role="status" className="flex items-center justify-center gap-2 py-6 text-muted">
      <LoaderCircle className="animate-spin" /> Загрузка…
    </div>
  )
}
export function Page({
  title,
  subtitle,
  actions,
  children,
}: {
  title: string
  subtitle: string
  actions?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="page">
      <div className="mb-7 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1>{title}</h1>
          <p className="mt-1 text-muted">{subtitle}</p>
        </div>
        {actions}
      </div>
      {children}
    </div>
  )
}
export function Tabs<T extends string>({
  options,
  value,
  onChange,
}: {
  options: Record<T, string>
  value: T
  onChange: (key: T) => void
}) {
  return (
    <div className="tabs">
      {(Object.keys(options) as T[]).map((k) => (
        <button type="button" key={k} aria-pressed={value === k} onClick={() => onChange(k)}>
          {options[k]}
        </button>
      ))}
    </div>
  )
}
export function formatSize(bytes: number) {
  const units = ['Б', 'КБ', 'МБ', 'ГБ', 'ТБ']
  let index = 0
  while (bytes >= 1024 && index < units.length - 1) {
    bytes /= 1024
    index++
  }
  return bytes.toLocaleString('ru', { maximumFractionDigits: 1 }) + ' ' + units[index]
}
export function date(text: string) {
  return new Date(text).toLocaleDateString('ru', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  })
}
export function number(n: number) {
  return n.toLocaleString('ru')
}
export function countFiles(n: number) {
  const form = new Intl.PluralRules('ru').select(n)
  return n + ' ' + (form === 'one' ? 'документ' : form === 'few' ? 'документа' : 'документов')
}

export function Cards({ entries }: { entries: Record<string, string | number> }) {
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {Object.entries(entries).map(([label, value]) => (
        <div className="panel flex flex-col justify-between gap-2 p-4!" key={label}>
          <div className="hint">{label}</div>
          <strong className="text-xl tracking-tight tabular-nums sm:text-2xl">
            {typeof value === 'number' ? number(value) : value}
          </strong>
        </div>
      ))}
    </div>
  )
}
