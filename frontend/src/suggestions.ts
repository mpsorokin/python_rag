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
  [
    'Какие два годовых лимита у разработчика на обучение и персональные лицензии?',
    GraduationCap,
    'HR-011',
    'FIN-006',
  ],

  ['Какие лимиты API у Standard и Business?', Gauge, 'ENG-004', 'ENG-005'],
  ['Сколько хранится заказ в пункте самовывоза бесплатно?', PackageCheck, 'EXT-018'],
  [
    'Сколько возмещают за ДМС семьи сейчас и сколько возмещали в 2025 году?',
    HeartPulse,
    'HR-008',
    'EXT-030',
  ],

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
    'Какова новая медиана ответа товарной страницы и через сколько часов удаляются старые ключи Redis?',
    Database,
    'ENG-011',
    'ENG-012',
  ],
  ['Где получить дубликат электронного чека?', Receipt, 'SUP-013'],
  ['Сколько накладных можно скачать одним пакетом?', Boxes, 'EXT-016'],

  ['Что делать, если позицию отменили после сборки реестра выплат?', Receipt, 'SET-011'],
  [
    'Что делать при разрыве телеметрии между узлами при проверке температурной цепочки?',
    PackageCheck,
    'LOG-091',
  ],
  [
    'По акту SET-B8740 сколько записей без встречной строки и сколько с расхождением?',
    FileCheck2,
    'SET-013',
  ],

  ['Что делать, если в ленте остатков пропущены события?', Boxes, 'INT-075'],
  ['Как отличить склейку гостевой сессии от смены аккаунта?', UsersRound, 'DAT-021'],
  [
    'Какой срок назначения действует для записи SET-018 от 14.09.2026 в 11:59 UTC?',
    Timer,
    'SET-018',
  ],

  ['Как вернуть деньги, если старый эквайер доступен только для чтения?', BadgeEuro, 'SET-025'],
  ['Когда нельзя объединять карточки с одинаковым заводским кодом?', ShoppingCart, 'CAT-015'],
  ['Что делать, если у одного короба не читается транспортная этикетка?', PackageCheck, 'WH-021'],

  [
    'Что делать с купоном, если для части брендов действует запрет на совмещение скидок?',
    ShoppingCart,
    'PRM-018',
  ],
  ['Как вернуть подарок, не раскрывая его стоимость получателю?', HeartPulse, 'RET-041'],
  ['Кто согласует заявку на расходы самого заместителя?', UsersRound, 'PPL-021'],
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
