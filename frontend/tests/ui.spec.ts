import { expect, test, type Page } from '@playwright/test'
import type { Doc } from '../src/types'

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })
async function home(page: Page) {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Что хотите узнать?' })).toBeVisible()
  await expect(page.locator('.suggestion')).toHaveCount(3)
  await page.evaluate(() => document.fonts.ready)
}
test('Демо на компьютере, цитаты, оценка и проверка', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await home(page)
  await page.screenshot({ path: info.outputPath('desktop.png') })
  await page.locator('.suggestion').first().click()
  await button(page, 'Отправить').click()
  await expect(page.locator('.answer')).toContainText('3 недели')
  await page.locator('.source-button').click()
  await expect(page.getByRole('dialog')).toContainText('vacation-policy.md')
  await button(page, 'Открыть документ').click()
  await expect(page.getByRole('dialog')).toContainText('Ежегодный отпуск')
  await page.keyboard.press('Escape')
  await button(page, 'Полезно').click()
  await expect(button(page, 'Полезно')).toHaveAttribute('aria-pressed', 'true')
  await button(page, 'Проверить').click()
  await button(page, 'Подтвердить ответ').click()
  await expect(page.locator('.answer')).toContainText('Проверено')
  await page.screenshot({ path: info.outputPath('answer.png') })
  await button(page, 'Другой вариант').click()
  await expect(page.locator('.answer')).toHaveCount(2)
})
test('Мобильная навигация, библиотека и лаборатория', async ({ page }, info) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await home(page)
  await page.screenshot({ path: info.outputPath('mobile.png') })
  const checkWidth = async () =>
    expect(await page.locator('main>div').evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0)
  await checkWidth()
  await button(page, 'Панель навигации').click()
  await page.getByRole('button', { name: /Документы.*10/ }).click()
  await expect(page.locator('.doc-row')).toHaveCount(10)
  await checkWidth()
  await button(page, 'Добавить документ').click()
  await page.locator('input[type=file]').setInputFiles({
    name: 'demo.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('Станция на озере находится у пирса №7.'),
  })
  await button(page, 'Загрузить').click()
  await expect(page.locator('.doc-row')).toHaveCount(11)
  await button(page, 'Панель навигации').click()
  await button(page, 'Лаборатория').click()
  await page.getByRole('textbox', { name: 'Запрос' }).fill('Станция')
  await button(page, 'Сравнить').click()
  await expect(page.locator('article')).toHaveCount(2)
  await checkWidth()
  await page.setViewportSize({ width: 320, height: 645 })
  await checkWidth()
})
test('Разовый запрос, остановка, отсутствие данных, история', async ({ page }) => {
  await home(page)
  await button(page, 'Параметры чата').click()
  await page.getByLabel('Без истории').check()
  await button(page, 'Готово').click()
  await page.getByRole('textbox').fill('SEV1')
  await button(page, 'Отправить').click()
  await button(page, 'Остановить').click()
  await expect(button(page, 'Отправить')).toBeVisible()
  await expect(page.locator('.answer')).toHaveCount(0)
  await page.getByRole('textbox').fill('Квазары')
  await page.getByRole('textbox').press('Enter')
  await expect(page.locator('.answer')).toContainText('Недостаточно данных')
  await expect(page.locator('.history-row')).toHaveCount(5)
  await page.getByRole('button', { name: 'Срок действия JWT', exact: true }).click()
  await expect(page.locator('.answer')).toContainText('15 minutes')
})
test('Оформление на компьютере и телефоне, сохранение и системная тема', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await home(page)
  await button(page, 'Оформление').click()
  await button(page, 'Тёмная').click()
  const html = page.locator('html')
  await expect(html).toHaveAttribute('data-theme', 'dark')
  const colors = new Set<string>()
  for (const name of ['Бирюзовый', 'Синий', 'Розовый', 'Оранжевый', 'Фиолетовый']) {
    await button(page, name).click()
    await expect(button(page, name)).toHaveAttribute('aria-pressed', 'true')
    colors.add(await html.evaluate((el) => getComputedStyle(el).getPropertyValue('--action')))
  }
  expect(colors.size).toBe(5)
  await page.reload()
  await expect(html).toHaveAttribute('data-theme', 'dark')
  await expect(html).toHaveAttribute('data-accent', 'purple')
  await expect(page.locator('.suggestion')).toHaveCount(3)
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({ path: info.outputPath('dark.png') })
  await button(page, 'Оформление').click()
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(button(page, 'Бирюзовый')).toBeInViewport()
  await button(page, 'Синий').click()
  await page.screenshot({ path: info.outputPath('palette.png'), animations: 'disabled' })
  await page.emulateMedia({ colorScheme: 'light' })
  await button(page, 'Система').click()
  await expect(html).toHaveAttribute('data-theme', 'light')
  await page.emulateMedia({ colorScheme: 'dark' })
  await expect(html).toHaveAttribute('data-theme', 'dark')
  await button(page, 'Светлая').click()
  await expect(html).toHaveAttribute('data-theme', 'light')
})
test('15 разных примеров, новый чат и ручная смена подборки', async ({ page }) => {
  await home(page)
  const expected = [
    ['3 недели', 'Подпись токена', '300 requests', 'Restricted', '2 MB'],
    ['понедельника', 'одну неделю', '30 июня', 'orbctl rollback', '35 ms'],
    ['5 минут', '15 minutes', 'OrderLockedError', 'reviews weekly', '15 секунд'],
  ]
  const seen = new Set<string>()
  for (const [index, column] of expected.entries()) {
    for (const text of column) {
      await expect(page.locator('.suggestion')).toHaveCount(3)
      const option = page.locator('.suggestion').nth(index)
      seen.add(await option.innerText())
      await option.click()
      await button(page, 'Отправить').click()
      await expect(page.locator('.answer')).toContainText(text)
      await expect(page.locator('.source-button').first()).toBeVisible()
      await page.locator('.new-chat').click()
    }
  }
  expect(seen.size).toBe(15)
  await expect(page.locator('.suggestion').first()).toContainText('отпуск')
  await button(page, 'Обновить').click()
  await expect(page.locator('.suggestion').first()).toContainText('ORB-4010')
})
test('Поиск файлов для чата и сводка демо на телефоне', async ({ page }, info) => {
  await page.setViewportSize({ width: 360, height: 800 })
  await home(page)
  await button(page, 'Все документы').click()
  await page.getByLabel('Поиск по названию').fill('vacation')
  await page.getByLabel('vacation-policy.md').check()
  await button(page, 'Готово').click()
  await page.locator('.suggestion').first().click()
  await button(page, 'Отправить').click()
  await expect(page.locator('.answer')).toContainText('3 недели')
  await button(page, 'Панель навигации').click()
  await button(page, 'Админка').click()
  await page.getByLabel('Метрика').selectOption('chunks')
  await expect(page.locator('dl dd').first()).toHaveText('1')
  await expect(page.getByText(/^Всего [1-9]/)).toBeVisible()
  expect(await page.locator('main>div').evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0)
  await page.screenshot({ path: info.outputPath('mobile-dashboard.png') })
})

test('Статистика, выгрузка, доступ и журнал владельца', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 1040 })
  const member = { user_id: 'u2', email: 'member@example.com', role: 'viewer' }
  const period = { spent_usd: '1.2', limit_usd: '4', status: 'ok' }
  const list = (items: unknown[]) => ({ items, total: items.length })
  await page.route('**/api/v1/**', async (route) => {
    const url = new URL(route.request().url())
    const day = url.searchParams.get('to')
    const items = Array.from({ length: 7 }, (_, i) => ({
      day: new Date(Date.now() - i * 86400000).toISOString().slice(0, 10),
      calls: [8, 5, 11, 3, 7, 10, 6][i],
      cost_usd: '0.2',
      input_tokens: 120,
      output_tokens: 30,
    }))
    const payload: Record<string, unknown> = {
      login: { access_token: 'test', refresh_token: 'test' },
      me: { id: 'u1', email: 'owner@example.com' },
      workspaces: list([
        {
          id: 'test',
          name: 'Орбита',
          role: 'owner',
          settings: { search_mode: 'hybrid', retrieval_top_k: 20, context_top_k: 5 },
        },
      ]),
      conversations: list([]),
      documents: list([
        {
          id: 'doc',
          filename: 'отчёт.pdf',
          status: 'failed',
          searchable: false,
          format: 'pdf',
          size_bytes: 2700,
          created_at: new Date().toISOString(),
        } satisfies Doc,
      ]),
      status: { version: 1, error: { message: 'Ошибка чтения' } },
      sql: { total: 0, by_format: {} },
      usage: {
        items,
        total: { calls: 50, input_tokens: 840, output_tokens: 210, cost_usd: '1.4' },
        budget: { day: period, month: period, reserved_usd: '0' },
      },
      analytics: {
        feedback: { positive: 4, negative: 1 },
        operations: [],
        storage: { size_bytes: 2700, max_size_bytes: 10000, documents: 1, max_documents: 1 },
        chats: [{ day, replies: { answered: 11, insufficient_context: 2 } }],
      },
      members: list([{ user_id: 'u1', email: 'owner@example.com', role: 'owner' }, member]),
      audit: list([
        { id: 'e', action: 'member.role', result: 'denied', created_at: new Date().toISOString() },
      ]),
    }
    const key = url.pathname.split('/').at(-1)!
    if (key === 'u2' && route.request().method() === 'PATCH') {
      member.role = route.request().postDataJSON().role
      return route.fulfill({ json: member })
    }
    return route.fulfill({ json: payload[key] })
  })
  await home(page)
  await button(page, 'Войти').click()
  await page.getByLabel('Электронная почта').fill('owner@example.com')
  await page.getByLabel('Пароль').fill('mock')
  await page.getByRole('dialog').getByRole('button', { name: 'Войти' }).click()
  await button(page, 'Админка').click()
  await expect(page.locator('.daily-chart button')).toHaveCount(30)
  await expect(page.getByText('Лимит документов исчерпан.')).toBeVisible()
  await button(page, '7 дней').click()
  await expect(page.locator('.daily-chart button')).toHaveCount(7)
  await page.locator('.daily-chart button').last().focus()
  await page.keyboard.press('ArrowLeft')
  await expect(page.locator('.daily-chart button').nth(5)).toBeFocused()
  await page.getByLabel('График').selectOption('usd')
  await expect(page.getByRole('group', { name: 'Расходы' })).toBeVisible()
  await page.getByLabel('График').selectOption('calls')
  await page.mouse.move(0, 0)
  await page.locator('.daily-chart button').nth(5).blur()
  await page.screenshot({ path: info.outputPath('admin.png'), animations: 'disabled' })
  const file = page.waitForEvent('download')
  await button(page, 'Скачать CSV').click()
  expect((await file).suggestedFilename()).toMatch(/knowledgehub-.*\.csv/)
  await button(page, '90 дней').click()
  await expect(page.locator('.daily-chart button')).toHaveCount(90)
  await page.setViewportSize({ width: 320, height: 710 })
  expect(await page.locator('main>div').evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0)
  await button(page, 'База знаний').click()
  await page.getByText('отчёт.pdf').click()
  await expect(page.getByRole('dialog')).toContainText('Ошибка чтения')
  await page.keyboard.press('Escape')
  await button(page, 'Участники').click()
  await button(page, 'Изменить роль').click()
  await page.getByLabel('Новая роль').selectOption('member')
  await button(page, 'Подтвердить изменение').click()
  await expect(page.getByText('Участник', { exact: true })).toBeVisible()
  await button(page, 'Журнал').click()
  await page.getByLabel('Только отказы').check()
  await expect(page.getByText('Отказ', { exact: true })).toBeVisible()
})
test('Интеграция с изолированным FastAPI на порту 18082', async ({ page }, info) => {
  test.skip(process.env.KH_E2E_DEMO !== '1', 'Нужен Docker-стенд с тестовыми провайдерами')
  const failures: string[] = []
  page.on('response', (r) => {
    if (r.url().includes('/api/v1/') && !r.ok()) failures.push(r.status() + ' ' + r.url())
  })
  await home(page)
  await button(page, 'Войти').click()
  await button(page, 'Регистрация').click()
  await page.getByLabel('Электронная почта').fill('ui-' + crypto.randomUUID() + '@example.com')
  await page.getByLabel('Пароль').fill(crypto.randomUUID())
  await button(page, 'Создать аккаунт').click()
  await button(page, 'Создать пространство').click()
  await page.getByLabel('Новое пространство').fill('Орбита QA')
  await button(page, 'Создать').click()
  await button(page, 'Добавить первый документ').click()
  await page.locator('input[type=file]').setInputFiles({
    name: 'guide.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('The onboarding handbook says that access tokens expire after 15 minutes.'),
  })
  await button(page, 'Загрузить').click()
  await expect(page.locator('.doc-row')).toContainText('Готов', { timeout: 20000 })
  await page.locator('.doc-row').click()
  await button(page, 'Задать вопрос').click()
  await page.getByRole('textbox').fill('When do access tokens expire?')
  await button(page, 'Отправить').click()
  await expect(page.locator('.answer')).toContainText('15 minutes', { timeout: 15000 })
  await page.screenshot({ path: info.outputPath('api.png') })
  await button(page, 'Полезно').click()
  await expect(button(page, 'Полезно')).toHaveAttribute('aria-pressed', 'true')
  await button(page, 'Поиск').click()
  await page.getByRole('textbox', { name: 'Запрос' }).fill('access')
  await button(page, 'Найти фрагменты').click()
  await expect(page.locator('article')).toContainText('onboarding')
  await button(page, 'Лаборатория').click()
  await page.getByRole('textbox', { name: 'Запрос' }).fill('tokens')
  await button(page, 'Сравнить').click()
  await expect(page.locator('article')).toHaveCount(2)
  await button(page, 'Оценка качества').click()
  await button(page, 'Запустить keyword').click()
  await expect(page.getByLabel('ID эксперимента')).toHaveValue(/[a-f0-9-]{36}/)
  await expect(page.locator('.page h3').last()).toContainText(/queued|running|completed/)
  await button(page, 'Админка').click()
  await expect(page.getByText('Бюджет', { exact: true })).toBeVisible()
  await button(page, 'База знаний').click()
  await expect(page.getByText('Всего 1', { exact: true })).toBeVisible()
  await button(page, 'Настройки').click()
  await page.getByLabel('Размер выдачи').fill('15')
  await button(page, 'Сохранить').click()
  await expect(page.getByText('Настройки сохранены')).toBeVisible()
  await button(page, 'Админка').click()
  await button(page, 'Участники').click()
  await expect(page.locator('.page')).toContainText('@example.com')
  await button(page, 'Журнал').click()
  await expect(page.locator('.page')).toContainText('Успешно')
  await page.getByRole('button', { name: /Документы.*1/ }).click()
  await page.locator('.doc-row').click()
  await button(page, 'Переиндексировать').click()
  await expect(page.getByRole('dialog')).toContainText('Версия 2', { timeout: 15000 })
  await expect(page.getByRole('dialog')).toContainText('Готов', { timeout: 15000 })
  await button(page, 'Удалить').click()
  await button(page, 'Удалить документ').click()
  await expect(page.locator('.doc-row')).toHaveCount(0)
  await page.locator('.history-row button').first().click()
  await page.locator('.source-button').click()
  await expect(page.getByRole('dialog')).toContainText('15 minutes')
  await page.keyboard.press('Escape')
  await page.locator('.profile').click()
  await button(page, 'Выйти').click()
  await expect(button(page, 'Войти')).toBeVisible()
  expect(failures).toEqual([])
})
