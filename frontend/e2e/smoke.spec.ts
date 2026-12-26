import { expect, test, type ConsoleMessage } from '@playwright/test'

test('terminalen startar utan fel och visar status från backend', async ({ page }) => {
  const problems: string[] = []
  page.on('console', (msg: ConsoleMessage) => {
    if (msg.type() === 'error') problems.push(msg.text())
  })
  page.on('pageerror', (err) => problems.push(err.message))
  // Allt ska komma från den egna datorn: inga anrop till CDN eller andra värdar.
  const foreign: string[] = []
  page.on('request', (req) => {
    const host = new URL(req.url()).hostname
    if (!['127.0.0.1', 'localhost'].includes(host)) foreign.push(req.url())
  })

  await page.goto('/')
  await expect(page).toHaveTitle('Quant Terminal')
  await expect(page.getByText('QUANT', { exact: true })).toBeVisible()
  const status = page.getByRole('status')
  await expect(status).toContainText('DATA')
  await expect(status).toContainText('API OK')
  await expect(page.getByLabel('Klocka')).toContainText('STO')

  expect(problems, 'fel i webbläsarens konsol').toEqual([])
  expect(foreign, 'anrop till andra värdar').toEqual([])
})
