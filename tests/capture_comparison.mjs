import { mkdir } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(new URL('../frontend/package.json', import.meta.url))
const { chromium } = require('playwright-core')
const originalUrl = process.env.FER_REFERENCE_URL ?? 'http://127.0.0.1:5175/'
const appUrl = process.env.FER_TEST_URL ?? 'http://127.0.0.1:5173/'
const output = new URL('../docs/capturas-actividades-2.7-2.9/', import.meta.url)
const stages = [
  ['01-bienvenida', 'Bienvenida'], ['02-consentimiento', 'Información y consentimiento'],
  ['03-identificacion', 'Identificación'], ['04-preparacion', 'Preparación de la prueba'],
]

async function screenshot(page) {
  await page.evaluate(() => document.fonts.ready)
  return (await page.screenshot({ fullPage: true, animations: 'disabled' })).toString('base64')
}

async function getOriginal(browser, viewport) {
  const page = await browser.newPage({ viewport })
  try {
    await page.goto(originalUrl)
    await page.locator('.welcome-card').waitFor()
    const welcome = await screenshot(page)
    await page.locator('#next').click()
    const consent = await screenshot(page)
    await page.locator('#consent').check()
    await page.locator('#next').click()
    const identification = await screenshot(page)
    await page.locator('#age').fill('25')
    await page.locator('#gender').selectOption({ label: 'Prefiero no responder' })
    await page.getByRole('button', { name: 'Continuar', exact: true }).click()
    await page.locator('.preparation-camera').waitFor()
    return [welcome, consent, identification, await screenshot(page)]
  } finally {
    await page.close()
  }
}

async function getAdaptation(browser, viewport) {
  const page = await browser.newPage({ viewport })
  try {
    await page.goto(appUrl)
    await page.locator('.welcome-card').waitFor()
    const welcome = await screenshot(page)
    await page.getByRole('button', { name: 'Comenzar' }).click()
    await page.locator('.consent-layout').waitFor()
    const consent = await screenshot(page)
    await page.getByRole('checkbox').check()
    await page.getByRole('button', { name: 'Aceptar y continuar' }).click()
    await page.locator('#participant-code').waitFor()
    const identification = await screenshot(page)
    await page.locator('#participant-code').fill(`VISUAL-${viewport.width}`)
    await page.getByRole('button', { name: 'Continuar', exact: true }).click()
    await page.getByText('Sistema conectado', { exact: true }).waitFor()
    const preparation = await screenshot(page)
    await page.getByRole('button', { name: 'Terminar preparación' }).click()
    await page.getByText('La sesión de prueba quedó cerrada.', { exact: true }).waitFor()
    return [welcome, consent, identification, preparation]
  } finally {
    await page.close()
  }
}

async function compare(browser, device, viewport) {
  const [original, adaptation] = await Promise.all([getOriginal(browser, viewport), getAdaptation(browser, viewport)])
  const folder = new URL(`${device}/`, output)
  await mkdir(folder, { recursive: true })
  const width = device === 'escritorio' ? 1500 : 850
  const page = await browser.newPage({
    viewport: { width, height: 900 },
    deviceScaleFactor: device === 'escritorio' ? 2 : 1,
  })
  try {
    for (const [index, [filename, title]] of stages.entries()) {
      await page.setContent(`<!doctype html><html lang="es"><meta charset="utf-8"><style>
        body{margin:20px;background:#e6edf3;color:#2c394a;font:15px system-ui}
        h1{font-size:24px;margin:0 0 14px}section{display:grid;grid-template-columns:1fr 1fr;gap:16px}
        figure{margin:0}figcaption{font-weight:600;margin:0 0 8px}
        img{display:block;width:100%;border:1px solid #cdd8e2;box-sizing:border-box}
        </style><h1>${title} · ${viewport.width} × ${viewport.height}</h1><section>
        <figure><figcaption>Original · index.html</figcaption><img alt="Original" src="data:image/png;base64,${original[index]}"></figure>
        <figure><figcaption>Adaptación · React</figcaption><img alt="Adaptación" src="data:image/png;base64,${adaptation[index]}"></figure>
        </section></html>`, { waitUntil: 'load' })
      const height = await page.locator('section').evaluate((section) => Math.ceil(section.getBoundingClientRect().bottom) + 20)
      await page.setViewportSize({ width, height })
      await page.screenshot({ path: fileURLToPath(new URL(`${filename}.png`, folder)), fullPage: true })
    }
  } finally {
    await page.close()
  }
}

const browser = await chromium.launch({ channel: 'msedge' })
try {
  await compare(browser, 'escritorio', { width: 1366, height: 900 })
  await compare(browser, 'movil', { width: 390, height: 844 })
} finally {
  await browser.close()
}
