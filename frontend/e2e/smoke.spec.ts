import { expect, test, type ConsoleMessage } from '@playwright/test'

test('terminalen startar utan fel och visar status från backend', async ({ page }) => {
  const problems: string[] = []
  page.on('console', (msg: ConsoleMessage) => {
    // Webbläsarens egen rad om ett 404-svar räknas inte: en tom datasjö ger med rätta 404.
    // Serverfel fångas i stället nedan, och JavaScript-fel via pageerror.
    if (msg.type() === 'error' && !msg.text().startsWith('Failed to load resource')) {
      problems.push(msg.text())
    }
  })
  page.on('pageerror', (err) => problems.push(err.message))
  page.on('response', (res) => {
    if (res.status() >= 500) problems.push(`${res.status()} ${res.url()}`)
  })
  // Allt ska komma från den egna datorn: inga anrop till CDN eller andra värdar.
  const foreign: string[] = []
  page.on('request', (req) => {
    const host = new URL(req.url()).hostname
    if (!['127.0.0.1', 'localhost'].includes(host)) foreign.push(req.url())
  })

  await page.goto('/')
  await expect(page).toHaveTitle('Quant Terminal')
  await expect(page.getByText('QUANT', { exact: true })).toBeVisible()
  const status = page.getByRole('status', { name: 'Statusrad' })
  await expect(status).toContainText('DATA')
  await expect(status).toContainText('API OK')
  await expect(page.getByLabel('Klocka')).toContainText('STO')

  expect(problems, 'fel i webbläsarens konsol').toEqual([])
  expect(foreign, 'anrop till andra värdar').toEqual([])
})

test('panelerna visas och layouten överlever omladdning', async ({ page }) => {
  await page.goto('/')
  await page.evaluate(() => localStorage.clear())
  await page.reload()
  const tab = (name: string) => page.locator('.dv-tab', { hasText: name })
  for (const name of ['BEVAKNING', 'GRAF NVDA', 'KÖRNINGAR', 'DATASTATUS']) {
    await expect(tab(name)).toBeVisible()
  }
  // Stäng körningspanelen och ladda om: den ska fortfarande vara stängd.
  await tab('KÖRNINGAR').hover()
  await tab('KÖRNINGAR').locator('.dv-default-tab-action').click()
  await expect(tab('KÖRNINGAR')).toHaveCount(0)
  await page.waitForTimeout(500) // layouten sparas efter en kort fördröjning
  await page.reload()
  await expect(tab('BEVAKNING')).toBeVisible()
  await expect(tab('KÖRNINGAR')).toHaveCount(0)
  // Standardlayouten tar tillbaka den.
  await page.getByRole('button', { name: 'STANDARDLAYOUT' }).click()
  await expect(tab('KÖRNINGAR')).toBeVisible()
})

test('kommandofältet öppnar paneler', async ({ page }) => {
  await page.goto('/')
  await page.evaluate(() => localStorage.clear())
  await page.reload()
  const tab = (name: string) => page.locator('.dv-tab', { hasText: name })
  await expect(tab('BEVAKNING')).toBeVisible()
  // Universumet och strategierna hämtas från backend, så förslagen bygger på riktiga data.
  await page.keyboard.press('/')
  const input = page.getByLabel('Kommando')
  await expect(input).toBeFocused()
  await input.fill('am')
  // Klicket kräver att förslaget verkligen går att träffa (inte klipps av toppfältet).
  await page.getByRole('option', { name: /AMD GO/ }).click({ trial: true })
  await page.getByRole('option', { name: /AMD GO/ }).click()
  await expect(tab('GRAF AMD')).toBeVisible()
  await input.fill('BT momentum')
  await input.press('Enter')
  await expect(tab('NY BACKTEST MOMENTUM')).toBeVisible()
  await input.fill('HELP')
  await input.press('Enter')
  await expect(page.getByRole('cell', { name: 'LAYOUT RESET' }).first()).toBeVisible()
  await input.fill('XYZ GO')
  await input.press('Enter')
  await expect(page.getByRole('alert').filter({ hasText: 'Okänd ticker XYZ' })).toBeVisible()
})

test('grafen ritas, eller förklarar att datasjön är tom', async ({ page, request }) => {
  const status = await (await request.get('/api/data/status')).json()
  await page.goto('/')
  await page.evaluate(() => localStorage.clear())
  await page.reload()
  const panel = page.locator('.chart-panel').first()
  await expect(panel.locator('.chart-ticker')).toHaveText('NVDA')
  if (status.current === null) {
    await expect(panel.getByRole('alert')).toContainText('qt data sync')
  } else {
    await expect(panel.locator('canvas').first()).toBeVisible()
    await expect(panel.getByRole('button', { name: '1Y' })).toHaveAttribute('aria-pressed', 'true')
    await panel.getByRole('button', { name: 'MAX' }).click()
    await expect(panel.getByRole('button', { name: 'MAX' })).toHaveAttribute('aria-pressed', 'true')
  }
  // TradingViews attribution (licenskrav) är en länk i grafen, inget som laddas från nätet.
  if (status.current !== null) {
    await expect(panel.locator('a[href*="tradingview.com"]')).toHaveCount(1)
  }
})

test('bevakningslistan visar universumet, eller förklarar att datasjön är tom', async ({
  page,
  request,
}) => {
  const status = await (await request.get('/api/data/status')).json()
  await page.goto('/')
  await page.evaluate(() => localStorage.clear())
  await page.reload()
  const panel = page.locator('.grid-panel').first()
  if (status.current === null) {
    await expect(panel.getByRole('alert')).toContainText('qt data sync')
    return
  }
  await expect(panel.getByRole('gridcell', { name: 'NVDA', exact: true })).toBeVisible()
  await panel.getByRole('button', { name: 'BRANSCH' }).click()
  await expect(panel.getByRole('gridcell', { name: 'SMH', exact: true })).toBeVisible()
  await expect(panel.getByRole('gridcell', { name: 'NVDA', exact: true })).toHaveCount(0)
  await panel.getByRole('button', { name: 'ALLA' }).click()
  await panel.getByLabel('Filtrera bevakningslistan').fill('advanced')
  await expect(panel.getByRole('gridcell', { name: 'AMD', exact: true })).toBeVisible()
  await panel.getByRole('gridcell', { name: 'AMD', exact: true }).click()
  await expect(page.locator('.dv-tab', { hasText: 'GRAF AMD' })).toBeVisible()
})

test('en backtest från terminalen hamnar i registret', async ({ page, request }) => {
  const status = await (await request.get('/api/data/status')).json()
  await page.goto('/')
  await page.evaluate(() => localStorage.clear())
  await page.reload()
  const input = page.getByLabel('Kommando')
  await page.keyboard.press('/')
  await input.fill('BT momentum')
  await input.press('Enter')
  const form = page.locator('.backtest-form')
  await expect(form.getByLabel('top_n')).toHaveValue('5')
  await form.getByLabel('top_n').fill('0')
  await form.getByRole('button', { name: 'KÖR BACKTEST' }).click()
  if (status.current === null) {
    // Tom datasjö: parametern kontrolleras först, sedan förklaras att data saknas.
    await expect(form.getByText('0 är mindre än minsta tillåtna 1')).toBeVisible()
    await form.getByLabel('top_n').fill('3')
    await form.getByRole('button', { name: 'KÖR BACKTEST' }).click()
    await expect(form.getByRole('alert')).toContainText('qt data sync')
    return
  }
  await expect(form.getByText('0 är mindre än minsta tillåtna 1')).toBeVisible()
  await form.getByLabel('top_n').fill('3')
  await form.getByLabel('Start').fill('2020-01-01')
  await form.getByRole('button', { name: 'KÖR BACKTEST' }).click()
  // Körningen öppnas med nyckeltal och kapitalkurva. Den första körningen i en nystartad
  // backend laddar moduler och hela prishistoriken, så den får ta längre tid.
  const run = page.locator('.run-panel').first()
  await expect(run.getByText('Sharpe', { exact: true })).toBeVisible({ timeout: 30_000 })
  await expect(run.getByText('lookback=252 skip=21 top_n=3')).toBeVisible()
  await expect(run.locator('canvas').first()).toBeVisible()
  // Och syns i listan över körningar, precis som i qt bt list.
  const runs = (await (await request.get('/api/backtests')).json()) as {
    params: { top_n: number }
  }[]
  expect(runs[0]!.params.top_n).toBe(3)
  await page.locator('.dv-tab', { hasText: 'KÖRNINGAR' }).click()
  await expect(
    page.locator('.grid-panel').getByText('lookback=252 skip=21 top_n=3').first(),
  ).toBeVisible()
})

test('strategilabbet visar källkoden och kör ett svep i realtid', async ({ page, request }) => {
  const status = await (await request.get('/api/data/status')).json()
  const foreign: string[] = []
  page.on('request', (req) => {
    const host = new URL(req.url()).hostname
    if (!['127.0.0.1', 'localhost'].includes(host)) foreign.push(req.url())
  })
  await page.goto('/')
  await page.evaluate(() => localStorage.clear())
  await page.reload()
  await page.keyboard.press('/')
  const input = page.getByLabel('Kommando')
  await input.fill('LAB momentum')
  await input.press('Enter')
  const lab = page.locator('.lab')
  // Monaco är paketerad med appen: källkoden visas utan anrop till andra värdar.
  await expect(lab.locator('.lab-source .monaco-editor')).toBeVisible()
  await expect(lab.locator('.lab-source .view-lines')).toContainText('class SectorMomentum')
  await expect(lab.getByText('9 varianter', { exact: true })).toBeVisible()
  await lab.getByRole('button', { name: 'KÖR SVEP' }).click()
  if (status.current === null) {
    await expect(lab.getByRole('alert')).toContainText('qt data sync')
  } else {
    // Förloppet kommer över WebSocket, sedan visas resultattabellen.
    await expect(lab.getByText(/9 varianter · .* s · \d+ processer/)).toBeVisible({
      timeout: 60_000,
    })
    await expect(lab.locator('.lab-results .ag-row')).toHaveCount(9)
  }
  expect(foreign, 'anrop till andra värdar').toEqual([])
})

test('rapporten visar värmekartan och går att skriva ut', async ({ page, request, baseURL }) => {
  const status = await (await request.get('/api/data/status')).json()
  test.skip(status.current === null, 'tom datasjö: ingen körning att visa')
  const problems: string[] = []
  page.on('console', (msg: ConsoleMessage) => {
    if (msg.type() === 'error' && !msg.text().startsWith('Failed to load resource')) {
      problems.push(msg.text())
    }
  })
  page.on('pageerror', (err) => problems.push(err.message))
  const foreign: string[] = []
  page.on('request', (req) => {
    const host = new URL(req.url()).hostname
    if (!['127.0.0.1', 'localhost'].includes(host)) foreign.push(req.url())
  })
  const created = await request.post('/api/backtests', {
    data: { strategy: 'momentum', params: { top_n: 3 }, start: '2020-01-01' },
    headers: { Origin: baseURL!.replace(/\/$/, '') },
  })
  expect(created.status(), await created.text()).toBe(201)
  const run = (await created.json()) as { id: string }

  await page.goto('/')
  await page.evaluate(() => localStorage.clear())
  await page.reload()
  await page.keyboard.press('/')
  const input = page.getByLabel('Kommando')
  await input.fill(`REPORT ${run.id}`)
  await input.press('Enter')
  const report = page.locator('.report-panel')
  const heatmap = report.getByRole('table', { name: 'Avkastning per månad' })
  await expect(heatmap).toBeVisible({ timeout: 30_000 })
  await expect(heatmap.getByRole('rowheader', { name: '2021' })).toBeVisible()
  await expect(report.getByText('Hur säker är Sharpe?')).toBeVisible()
  await expect(report.locator('.report-list .ag-row').first()).toBeVisible()
  await expect(report.locator('canvas').first()).toBeVisible()

  // Vid utskrift syns bara rapporten, med graferna som SVG.
  await page.emulateMedia({ media: 'print' })
  const printed = page.locator('#print-root')
  await expect(printed).toBeVisible()
  await expect(printed.getByRole('img', { name: 'Kapitalkurva' })).toBeVisible()
  await expect(page.getByRole('status', { name: 'Statusrad' })).toBeHidden()
  await page.emulateMedia({ media: 'screen' })

  expect(problems, 'fel i webbläsarens konsol').toEqual([])
  expect(foreign, 'anrop till andra värdar').toEqual([])
})

test('walk-forward körs från terminalen med förlopp', async ({ page, request }) => {
  const status = await (await request.get('/api/data/status')).json()
  const foreign: string[] = []
  page.on('request', (req) => {
    const host = new URL(req.url()).hostname
    if (!['127.0.0.1', 'localhost'].includes(host)) foreign.push(req.url())
  })
  await page.goto('/')
  await page.evaluate(() => localStorage.clear())
  await page.reload()
  await page.keyboard.press('/')
  const input = page.getByLabel('Kommando')
  await input.fill('WF momentum')
  await input.press('Enter')
  const wf = page.locator('.wf')
  await expect(wf.getByText('9 varianter per fönster', { exact: true })).toBeVisible()
  await expect(wf.locator('.wf-config .monaco-editor')).toBeVisible()
  await wf.getByRole('button', { name: 'KÖR WALK-FORWARD' }).click()
  if (status.current === null) {
    await expect(wf.getByRole('alert')).toContainText('qt data sync')
  } else {
    // Förloppet visas medan analysen körs. En tidigare sparad analys kan synas redan innan,
    // så testet väntar på att den nya blir klar.
    const progress = wf.getByLabel('Förlopp')
    await expect(progress).toBeVisible()
    await expect(progress).toBeHidden({ timeout: 120_000 })
    await expect(wf.getByRole('button', { name: 'KÖR WALK-FORWARD' })).toBeEnabled()
    const windows = wf.getByRole('table', { name: 'Fönster' })
    await expect(windows).toBeVisible()
    await expect(windows.locator('tbody tr').first()).toContainText('lookback=')
    await expect(wf.getByText(/effektivitet/)).toBeVisible()
    await expect(wf.locator('canvas').first()).toBeVisible()
  }
  expect(foreign, 'anrop till andra värdar').toEqual([])
})

test('körningen jämförs med NautilusTrader', async ({ page, request, baseURL }) => {
  const status = await (await request.get('/api/data/status')).json()
  test.skip(status.current === null, 'tom datasjö: ingen körning att jämföra')
  const created = await request.post('/api/backtests', {
    data: { strategy: 'momentum', params: { top_n: 3 }, start: '2020-01-01' },
    headers: { Origin: baseURL!.replace(/\/$/, '') },
  })
  expect(created.status(), await created.text()).toBe(201)
  const run = (await created.json()) as { id: string }
  await page.goto('/')
  await page.evaluate(() => localStorage.clear())
  await page.reload()
  await page.keyboard.press('/')
  const input = page.getByLabel('Kommando')
  await input.fill(`RUN ${run.id}`)
  await input.press('Enter')
  const panel = page.locator('.run-panel')
  await expect(panel.getByText(/testperioden från \d{4}-\d{2}-\d{2}/)).toBeVisible()
  await panel.getByRole('button', { name: 'JÄMFÖR MOTORER' }).click()
  await expect(panel.getByRole('table', { name: 'Motorjämförelse' })).toBeVisible({
    timeout: 60_000,
  })
  await expect(panel.getByText('Inom gränserna: motorerna ger samma bild.')).toBeVisible()
})
