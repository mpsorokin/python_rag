import { useEffect, useRef, useState } from 'react'
import { Check, Monitor, Moon, Palette, Sun } from 'lucide-react'
import { IconButton } from './ui'

const modes = [
  ['light', 'Светлая', Sun],
  ['dark', 'Тёмная', Moon],
  ['system', 'Система', Monitor],
] as const
const accents = {
  teal: 'Бирюзовый',
  blue: 'Синий',
  purple: 'Фиолетовый',
  rose: 'Розовый',
  orange: 'Оранжевый',
}
const root = document.documentElement
const system = matchMedia('(prefers-color-scheme: dark)')

export function Appearance() {
  const [open, setOpen] = useState(false)
  const [mode, setMode] = useState(root.dataset.mode || 'light')
  const [accent, setAccent] = useState(root.dataset.accent || 'teal')
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    function apply() {
      const dark = mode === 'dark' || (mode === 'system' && system.matches)
      root.dataset.mode = mode
      root.dataset.theme = dark ? 'dark' : 'light'
      root.dataset.accent = accent
      document
        .querySelector('meta[name=theme-color]')
        ?.setAttribute('content', dark ? '#11161e' : '#ffffff')
    }
    apply()
    try {
      localStorage.setItem('knowledgehub.appearance', JSON.stringify({ mode, accent }))
    } catch {
      /* Storage may be disabled. */
    }
    system.addEventListener('change', apply)
    return () => system.removeEventListener('change', apply)
  }, [mode, accent])
  useEffect(() => {
    if (!open) return
    function outside(e: Event) {
      if (!box.current?.contains(e.target as Node)) setOpen(false)
    }
    function key(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        setOpen(false)
        box.current?.querySelector('button')?.focus()
      }
    }
    window.addEventListener('pointerdown', outside)
    window.addEventListener('focusin', outside)
    window.addEventListener('keydown', key)
    return () => {
      window.removeEventListener('pointerdown', outside)
      window.removeEventListener('focusin', outside)
      window.removeEventListener('keydown', key)
    }
  }, [open])
  return (
    <div ref={box} className="relative">
      <IconButton
        label="Оформление"
        aria-expanded={open}
        aria-controls={open ? 'appearance' : undefined}
        onClick={() => setOpen(!open)}
      >
        <Palette size={19} />
      </IconButton>
      {open && (
        <section aria-label="Оформление" className="panel appearance" id="appearance">
          <strong>Тема</strong>
          <div className="theme-options">
            {modes.map(([key, label, Icon]) => (
              <button key={key} aria-pressed={key === mode} onClick={() => setMode(key)}>
                <Icon />
                {label}
              </button>
            ))}
          </div>
          <strong>Акцентный цвет</strong>
          <div className="mt-3 flex justify-between">
            {Object.entries(accents).map(([key, label]) => (
              <button
                key={key}
                data-swatch={key}
                aria-label={label}
                title={label}
                aria-pressed={key === accent}
                onClick={() => setAccent(key)}
              >
                {key === accent && <Check size={19} />}
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  )
}
