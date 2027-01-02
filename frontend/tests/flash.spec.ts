import { expect, test } from '@playwright/test'

// This opt-in test makes at most three real application requests. Keep bulk evaluation local.
test('MiniMax M3.1 Flash · три вопроса через интерфейс', async ({ page }, info) => {
  test.skip(process.env.KH_FLASH !== '1', 'Только при явном выборе MiniMax')
  test.setTimeout(210000)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/')
  await expect(page.locator('.demo-badge')).toContainText('M3.1 Flash')
  await expect(page.locator('.disclaimer')).toContainText('MiniMax')
  await expect(page.locator('.suggestion')).toHaveCount(3)
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({ path: info.outputPath('flash.png') })
  const checks = [
    {
      id: '155',
      question: 'Какие два годовых лимита у разработчика на обучение и персональные лицензии?',
      terms: ['900', '250'],
      docs: ['HR-011', 'FIN-006'],
    },
    {
      id: '169',
      question:
        'За сколько минут подтвердить SEV1 и с каким интервалом выпускать публичные обновления?',
      terms: ['5', '20'],
      docs: ['OPS-018', 'OPS-019'],
    },
    {
      id: '001',
      question: 'Какой годовой отпуск у сотрудника со стажем три года?',
      terms: ['31'],
      docs: ['HR-001'],
    },
  ]
  for (const { id, question, terms, docs } of checks) {
    await page.getByLabel('Вопрос', { exact: true }).fill(question)
    await page.getByRole('button', { name: 'Отправить', exact: true }).click()
    await expect(page.locator('.send')).toHaveAttribute('aria-label', 'Отправить', {
      timeout: 65000,
    })
    const answer = page.locator('.answer').last()
    await expect(answer).toBeVisible()
    console.log(id, (await answer.innerText()).slice(0, 350))
    for (const term of terms) await expect(answer).toContainText(term)
    for (const file of docs)
      await expect(page.locator('.source-button').filter({ hasText: file }).first()).toBeVisible()
    if (id === '155') await page.screenshot({ path: info.outputPath('flash-answer.png') })
    await page.locator('.new-chat').click()
  }
})
