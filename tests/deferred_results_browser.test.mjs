import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { after, before, test } from 'node:test'

const require = createRequire(new URL('../frontend/package.json', import.meta.url))
const { chromium } = require('playwright-core')
const base = process.env.FER_RESULTS_TEST_URL ?? 'http://127.0.0.1:8031'
let browser

before(async () => { browser = await chromium.launch({ channel: 'msedge', args: ['--use-fake-device-for-media-stream'] }) })
after(async () => { await browser?.close() })

async function chooseFixture(page) {
  await page.goto(`${base}/resultados`)
  const run = page.getByLabel('Ejecución de procesamiento')
  await run.selectOption('1')
  await page.getByText('59 registros encontrados · Página 1 de 3', { exact: true }).waitFor()
}

test('compara etiquetas originales, conserva el hueco y pagina los resultados ficticios', async () => {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
  try {
    const requests = []
    page.on('request', (request) => requests.push([request.method(), request.url()]))
    await page.addInitScript(() => {
      navigator.mediaDevices.getUserMedia = () => { throw new Error('La consulta no requiere cámara') }
    })
    await chooseFixture(page)
    await page.getByText(/Hay 1 oportunidad sin fotograma \(56\)/).waitFor()
    const first = page.locator('#frames tr').first()
    assert.match(await first.innerText(), /Happy\b.*Happiness.*Difieren/s)
    await page.getByLabel('Modalidad de comparación').selectOption('homologated')
    await first.getByText('Coinciden').waitFor()
    await page.getByLabel('Por página').selectOption('50')
    await page.getByText('59 registros encontrados · Página 1 de 2', { exact: true }).waitFor()
    await page.getByRole('button', { name: 'Siguiente' }).click()
    await page.getByText('59 registros encontrados · Página 2 de 2', { exact: true }).waitFor()
    assert.deepEqual(await page.locator('#frames tr td:first-child').allTextContents(), ['51', '52', '53', '54', '55', '57', '58', '59', '60'])
    await page.getByLabel('Buscar secuencia').fill('56')
    await page.getByRole('button', { name: 'Buscar', exact: true }).click()
    await page.getByText('No hay fotogramas que coincidan con los filtros.').waitFor()
    assert.ok(requests.every(([method, url]) => method === 'GET' && url.startsWith(`${base}/`)), requests)
    assert.ok(!requests.some(([, url]) => /\.png|\/workers|\/prepare/.test(url)))
  } finally {
    await page.close()
  }
})

test('filtra y muestra solo el intento vigente sin mezclar la ejecución al cambiarla', async () => {
  const page = await browser.newPage()
  try {
    await chooseFixture(page)
    await page.getByLabel('Emoción de EmotiEffLib').selectOption('Contempt')
    await page.getByText('1 registro encontrado · Página 1 de 1', { exact: true }).waitFor()
    await page.getByRole('button', { name: 'Ver detalle del fotograma 4' }).click()
    const detail = page.getByRole('dialog')
    await detail.getByRole('heading', { name: 'Fotograma 4' }).waitFor()
    await detail.getByRole('row', { name: 'Contempt 3.25' }).waitFor()
    await detail.getByText('-0.75', { exact: true }).waitFor()
    await detail.getByText('logits', { exact: true }).waitFor()
    assert.equal(await detail.locator('img, video, canvas').count(), 0)
    await page.keyboard.press('Escape')
    await detail.waitFor({ state: 'hidden' })
    await page.getByLabel('Emoción de EmotiEffLib').selectOption('')
    await page.getByRole('button', { name: 'Ver detalle del fotograma 1', exact: true }).click()
    await detail.getByRole('row', { name: 'Happy 0.8' }).waitFor()
    assert.equal(await detail.getByRole('row', { name: /Disgust/ }).count(), 0)
    await detail.getByRole('button', { name: 'Cerrar' }).click()
    await page.getByLabel('Ejecución de procesamiento').selectOption('2')
    await page.getByText('1 registro encontrado · Página 1 de 1', { exact: true }).waitFor()
    assert.equal(await page.locator('#frames').getByText('Fear', { exact: true }).count(), 2)
    await page.getByLabel('Sesión de captura').selectOption('2')
    await page.getByText('Esta sesión todavía no tiene resultados de procesamiento.').waitFor()
    assert.equal(await page.getByRole('heading', { name: 'Resumen general' }).isVisible(), false)
  } finally {
    await page.close()
  }
})

test('la página conserva Inter, el logotipo y una tabla desplazable en móvil', async () => {
  const page = await browser.newPage({ viewport: { width: 390, height: 840 } })
  try {
    await chooseFixture(page)
    await page.evaluate(() => document.fonts.ready)
    assert.ok(await page.locator('.brand img').evaluate((img) => img.complete && img.naturalWidth > 0))
    assert.ok(await page.evaluate(() => document.fonts.check('400 14px Inter')))
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    const table = page.getByRole('region', { name: 'Tabla de fotogramas' })
    assert.ok(await table.evaluate((element) => element.scrollWidth > element.clientWidth))
    await page.getByRole('heading', { name: 'Rendimiento' }).waitFor()
    if (process.env.FER_RESULTS_SCREENSHOT) {
      await page.setViewportSize({ width: 1440, height: 1020 })
      await page.screenshot({ path: process.env.FER_RESULTS_SCREENSHOT })
    }
  } finally {
    await page.close()
  }
})
