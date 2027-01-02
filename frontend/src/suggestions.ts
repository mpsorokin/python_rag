import {
  AlarmClock,
  BadgeEuro,
  Boxes,
  CalendarDays,
  ChartNoAxesCombined,
  CircleHelp,
  Database,
  FileCheck2,
  Gauge,
  GraduationCap,
  Headphones,
  HeartPulse,
  KeyRound,
  Laptop,
  PackageCheck,
  Receipt,
  Rocket,
  Search,
  ShieldCheck,
  ShoppingCart,
  Timer,
  TriangleAlert,
  UsersRound,
  Webhook,
  type LucideIcon,
} from 'lucide-react'

// Each group mixes topics. A compound prompt needs all of its documents to be available.
type Suggestion = readonly [question: string, icon: LucideIcon, ...files: string[]]
export const orbitaPrompts: Suggestion[] = [
  ['Когда подать заявление на отпуск?', CalendarDays, 'HR-002'],
  ['Кто отвечает за платежи и сколько живёт ключ идемпотентности?', KeyRound, 'ENG-013', 'ENG-014'],
  ['Сколько составляют суточные в 2026 году?', BadgeEuro, 'FIN-001'],

  ['Что проверить при ошибке ORB-4012?', TriangleAlert, 'SUP-002'],
  ['Когда запускают мобильный кабинет продавца?', Rocket, 'PRD-008'],
  ['Сравни бюджеты на обучение и лицензии разработчика', GraduationCap, 'HR-011', 'FIN-006'],

  ['Какие лимиты API у Standard и Business?', Gauge, 'ENG-004', 'ENG-005'],
  ['Сколько хранится заказ в пункте самовывоза бесплатно?', PackageCheck, 'EXT-018'],
  ['Какую долю семейного ДМС оплачивает компания?', HeartPulse, 'HR-008'],

  ['Кто ведёт пилот умного поиска и какая метрика у QUICK-17?', Search, 'MTG-001', 'PRD-007'],
  ['До какого момента можно оспорить отзыв?', CircleHelp, 'PRD-014'],
  ['Как часто обновляют страницу статуса при SEV1?', AlarmClock, 'OPS-019'],

  ['Сколько гарнитур передали по акту ORB-ACT-31?', Headphones, 'EXT-038'],
  ['Какой срок у NDA после окончания договора?', FileCheck2, 'LEG-001'],
  ['Как часто меняют ключи подписи и когда обновляют JWKS?', ShieldCheck, 'SEC-004', 'SEC-005'],

  ['Когда начинается смена и сколько выходных дают за дежурство?', UsersRound, 'OPS-012', 'HR-014'],
  ['Сколько корзин может сохранить покупатель?', ShoppingCart, 'PRD-002'],
  ['Какой таймаут ответа на вебхук?', Webhook, 'ENG-008'],

  ['Сколько вернут за стол и кресло для работы дома?', Laptop, 'HR-015'],
  ['Чем отличаются ошибки ORB-5030 и ORB-5031?', TriangleAlert, 'SUP-006', 'SUP-007'],
  ['Как часто обновляется выручка в кабинете продавца?', ChartNoAxesCombined, 'PRD-006'],

  [
    'Как изменилась медиана ответа и когда истекают старые ключи Redis?',
    Database,
    'ENG-011',
    'ENG-012',
  ],
  ['Где получить дубликат электронного чека?', Receipt, 'SUP-013'],
  ['Сколько накладных можно скачать одним пакетом?', Boxes, 'EXT-016'],
]

export const demoPrompts: Suggestion[] = [
  ['Как оформить ежегодный отпуск?', CalendarDays, 'vacation-policy.md'],
  ['В какие дни разрешены выкладки?', Rocket, 'deploy-runbook.md'],
  ['Какое время реакции на инцидент SEV1?', ShieldCheck, 'incident-response.md'],
  ['Что означает ошибка ORB-4010?', TriangleAlert, 'error-codes.md'],
  ['Сколько длится дежурство?', Timer, 'incident-response.md'],
  ['Как долго действует access token?', KeyRound, 'authentication.md'],
  ['Как различаются планы Standard и Business?', Gauge, 'api-limits.md'],
  ['Когда сгорают перенесённые дни отпуска?', CalendarDays, 'vacation-policy.md'],
  ['Как работает cancel_order в SDK?', Boxes, 'sdk-reference.md'],
  ['Что входит в класс Restricted?', ShieldCheck, 'security-policy.md'],
  ['Как выполняется откат через orbctl rollback?', Rocket, 'deploy-runbook.md'],
  ['Что происходит после попадания в dead letter queue?', Database, 'adr-007-queue.md'],
  ['Каков лимит JSON и размер файла?', FileCheck2, 'api-limits.md'],
  [
    'Как кеширование изменило median response time и расход памяти Redis?',
    Timer,
    'adr-012-cache.md',
  ],
  ['Что делать при ошибке ORB-5030?', TriangleAlert, 'error-codes.md'],
]
