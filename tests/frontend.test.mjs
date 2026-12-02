import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir, readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { after, before, test } from 'node:test'

const require = createRequire(new URL('../frontend/package.json', import.meta.url))
const { chromium } = require('playwright-core')
const baseUrl = process.env.FER_TEST_URL ?? 'http://127.0.0.1:5173'
let browser

before(async () => {
  browser = await chromium.launch({ channel: 'msedge', args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] })
})

after(async () => { await browser?.close() })

async function observeCamera(page) {
  await page.addInitScript(() => {
    const getUserMedia = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices)
    window.testCameraCalls = 0
    navigator.mediaDevices.getUserMedia = async (options) => {
      window.testCameraCalls += 1
      if (options.audio !== false) throw new Error('The app requested audio')
      window.testCameraStream = await getUserMedia(options)
      return window.testCameraStream
    }
  })
}

function cameraStopped(page) {
  return page.evaluate(() => window.testCameraStream.getTracks().every((track) => track.readyState === 'ended'))
}

async function goToIdentification(page) {
  await page.getByRole('button', { name: 'Comenzar' }).click()
  await page.getByRole('checkbox', { name: /doy mi consentimiento/ }).check()
  await page.getByRole('button', { name: 'Aceptar y continuar' }).click()
  await page.getByRole('heading', { name: 'Información del participante' }).waitFor()
}

function nextSession(page, path = '/api/sessions/registration') {
  return page.waitForResponse((res) => new URL(res.url()).pathname === path && res.request().method() === 'POST')
}

test('shows the original brand and stage indicators and gates later screens on consent', async () => {
  const page = await browser.newPage({ viewport: { width: 1366, height: 900 } })
  try {
    await page.goto(baseUrl)
    await page.getByRole('heading', { level: 1, name: /Comparación de herramientas/ }).waitFor()
    assert.equal(await page.locator('.brand img').getAttribute('src'), '/estudio-fer/logo-fer.svg')
    assert.equal(await page.locator('.welcome-card .feature').count(), 3)
    assert.equal(await page.getByText('ETAPA 01 / 08').count(), 1)
    assert.equal(await page.locator('a[href*="investigador"]').count(), 0)
    await page.getByRole('button', { name: 'Comenzar' }).click()
    await page.getByText('ETAPA 02 / 08').waitFor()
    assert.equal(await page.getByRole('button', { name: 'Aceptar y continuar' }).isDisabled(), true)
    await page.getByRole('button', { name: 'Volver' }).click()
    await page.getByText('ETAPA 01 / 08').waitFor()
    await page.goto(`${baseUrl}/#preparacion`)
    await page.getByText('ETAPA 02 / 08').waitFor()
    assert.equal(await page.getByRole('button', { name: 'Verificar cámara' }).count(), 0)
  } finally {
    await page.close()
  }
})

test('shows the historic consent and blank demographics when restoring an older registration', async () => {
  const page = await browser.newPage()
  try {
    await page.addInitScript(() => {
      sessionStorage.setItem('fer.participant.registration', '98cd4640-2f36-4ba3-ba85-868bfed74aa4')
    })
    await page.route('**/api/sessions/registration', (route) => route.fulfill({ json: {
      id: 42, code: 'LEGACY-TS27', age: null, gender: null, started_at: '2026-11-28T12:00:00Z', ended_at: null,
    } }))
    await page.goto(`${baseUrl}/#identificacion`)
    const output = page.locator('output#participant-code')
    await output.waitFor()
    assert.equal(await output.textContent(), 'LEGACY-TS27')
    assert.equal(await page.getByRole('spinbutton').inputValue(), '')
    await page.getByText('Esta sesión anterior se registró sin edad.').waitFor()
    await page.getByRole('button', { name: 'Volver' }).click()
    await page.getByText(/Este equipo guarda tu código pseudónimo, tu aceptación/).waitFor()
    assert.equal(await page.getByText(/Este equipo guarda tu código pseudónimo, tu edad/).count(), 0)
  } finally {
    await page.close()
  }
})

test('registers demographics, prepares both real workers and keeps participant camera preview local', async () => {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
  try {
    await observeCamera(page)
    let uploads = 0
    let registrations = 0
    page.on('request', (req) => {
      if (req.method() === 'PUT' && req.url().includes('/frames/')) uploads += 1
      if (req.method() === 'POST' && new URL(req.url()).pathname === '/api/sessions/registration') registrations += 1
    })
    await page.route('**/api/health', (route) => route.fulfill({ status: 503 }))
    await page.goto(baseUrl)
    await goToIdentification(page)
    const input = page.getByRole('spinbutton', { name: '¿Cuántos años tienes?' })
    await input.fill('-1')
    await page.getByRole('button', { name: 'Continuar', exact: true }).click()
    await page.getByRole('alert').filter({ hasText: /edad entera entre 1 y 130/ }).waitFor()
    assert.equal(registrations, 0)
    await input.fill('34')
    await page.getByRole('combobox', { name: /género/ }).selectOption('Otro')
    const created = nextSession(page)
    await page.getByRole('button', { name: 'Continuar', exact: true }).click()
    const creation = await created
    assert.equal(creation.status(), 201)
    assert.equal(creation.request().postDataJSON().consent_version, 'piloto-2026-11-28-r2')
    const study = await creation.json()
    assert.match(study.code, /^P-[0-9]{3,}$/)
    assert.equal(study.gender, 'Otro')
    await page.getByText('ETAPA 04 / 08').waitFor()
    await page.getByText('Sistema no disponible').waitFor()
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
    await page.unroute('**/api/health')
    const health = page.waitForResponse((response) => new URL(response.url()).pathname === '/api/health')
    await page.getByRole('button', { name: 'Comprobar conexión' }).click()
    assert.deepEqual(await (await health).json(), { status: 'ok', database: 'ok' })
    await page.getByText('Sistema conectado').waitFor()
    assert.equal(await page.evaluate(() => window.testCameraCalls), 0)
    const prepared = page.waitForResponse((res) => res.url().endsWith(`/sessions/${study.id}/prepare`), { timeout: 55_000 })
    await page.getByRole('button', { name: 'Preparar herramientas' }).click()
    const readiness = await (await prepared).json()
    assert.deepEqual(readiness.map(({ tool, status }) => [tool, status]), [['Py-Feat', 'ready'], ['EmotiEffLib', 'ready']])
    assert.equal(await page.evaluate(() => window.testCameraCalls), 0)

    await page.getByRole('button', { name: 'Verificar cámara' }).click()
    await page.getByText('Cámara lista', { exact: true }).waitFor()
    const openedAt = Date.now()
    await page.getByRole('list', { name: 'Preparación de herramientas' }).getByText('Disponible', { exact: true }).first().waitFor()
    await new Promise((resolve) => setTimeout(resolve, Math.max(0, 2300 - (Date.now() - openedAt))))
    assert.equal(uploads, 0)
    assert.equal(await page.getByText('Último frame_id').count(), 0)
    await page.getByRole('button', { name: 'Detener verificación' }).click()
    assert.equal(await cameraStopped(page), true)

    await page.getByRole('button', { name: 'Verificar cámara' }).click()
    await page.getByText('Cámara lista', { exact: true }).waitFor()
    await page.getByRole('button', { name: 'Volver' }).click()
    await page.getByText('ETAPA 03 / 08').waitFor()
    assert.equal(await cameraStopped(page), true)
    assert.equal(await page.locator('output#participant-code').textContent(), study.code)
    assert.equal(await input.getAttribute('readonly'), '')
    await page.getByRole('button', { name: 'Continuar', exact: true }).click()
    await page.getByText('ETAPA 04 / 08').waitFor()
    assert.equal(registrations, 1)
    const closed = page.waitForResponse((res) => res.url().endsWith(`/sessions/${study.id}/finish`))
    await page.getByRole('button', { name: 'Terminar preparación' }).click()
    assert.ok((await (await closed).json()).ended_at)
    await page.getByText('La sesión de prueba quedó cerrada.').waitFor()
  } finally {
    await page.close()
  }
})

async function checkParticipantScreen(page, viewportName, filename) {
  await page.evaluate(() => document.fonts.ready)
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  if (process.env.FER_TS27_SCREENSHOTS === '1') {
    const output = new URL(`../docs/capturas-modulo-encuesta-identificacion/${viewportName}/`, import.meta.url)
    await mkdir(output, { recursive: true })
    await page.screenshot({ path: fileURLToPath(new URL(`${filename}.png`, output)), fullPage: true })
  }
}

for (const [name, width, height] of [['escritorio', 1366, 900], ['movil', 390, 844]]) {
  test(`validates the four participant screens and withdrawal in ${name}`, async () => {
    const page = await browser.newPage({ viewport: { width, height } })
    try {
      await observeCamera(page)
      let registrations = 0
      page.on('request', (request) => {
        if (request.method() === 'POST' && new URL(request.url()).pathname === '/api/sessions/registration') registrations += 1
      })
      await page.goto(baseUrl)
      const start = page.getByRole('button', { name: 'Comenzar' })
      await start.waitFor()
      await checkParticipantScreen(page, name, '01-bienvenida')
      await start.click()
      const consent = page.getByRole('checkbox', { name: /doy mi consentimiento/ })
      const consentNext = page.getByRole('button', { name: 'Aceptar y continuar' })
      assert.equal(await consent.isChecked(), false)
      assert.equal(await consentNext.isDisabled(), true)
      await checkParticipantScreen(page, name, '02-consentimiento')
      await consent.check()
      await page.evaluate(() => { location.hash = 'identificacion' })
      await page.waitForURL('**/#consentimiento')
      await page.getByRole('button', { name: 'No participar', exact: true }).click()
      await page.getByText('Elegiste no participar. No se inició una sesión.').waitFor()
      assert.equal(registrations, 0)

      await goToIdentification(page)
      const age = page.getByRole('spinbutton', { name: '¿Cuántos años tienes?' })
      const gender = page.getByRole('combobox', { name: /género/ })
      const next = page.getByRole('button', { name: 'Continuar', exact: true })
      assert.equal(await gender.inputValue(), '')
      await page.getByText('Tu código se asignará automáticamente').waitFor()
      assert.equal(await page.locator('input#participant-code').count(), 0)
      assert.deepEqual(await gender.locator('option').allTextContents(), [
        'Sin responder', 'Femenino', 'Masculino', 'No binario', 'Otro', 'Prefiero no responder',
      ])
      await next.click()
      await page.getByText('Escribe tu edad para continuar.').waitFor()
      for (const invalid of ['0', '-1', '18.5', '131']) {
        await age.fill(invalid)
        await next.click()
        assert.equal(await age.getAttribute('aria-invalid'), 'true')
      }
      assert.equal(registrations, 0)
      await age.fill('28')
      await gender.selectOption('Otro')
      assert.deepEqual(await page.locator('form input').evaluateAll((inputs) => inputs.map((input) => input.type)), ['number'])
      await page.getByRole('button', { name: 'Volver' }).click()
      assert.equal(await consent.isChecked(), true)
      await consentNext.click()
      assert.equal(await age.inputValue(), '28')
      assert.equal(await gender.inputValue(), 'Otro')
      await page.reload()
      await consent.waitFor()
      assert.equal(await consent.isChecked(), false)
      await consent.check()
      await consentNext.click()
      assert.equal(await age.inputValue(), '')
      assert.equal(await gender.inputValue(), '')
      await age.fill('28')
      const explicitGender = name === 'escritorio' ? 'Prefiero no responder' : ''
      await gender.selectOption(explicitGender)
      await checkParticipantScreen(page, name, '03-identificacion')
      const created = nextSession(page)
      await next.click()
      const saved = await (await created).json()
      assert.equal(saved.gender, explicitGender || null)
      await page.getByText('Sesión registrada.', { exact: true }).waitFor()
      await page.getByText('Sistema conectado', { exact: true }).waitFor()
      assert.equal(await page.evaluate(() => window.testCameraCalls), 0)
      await checkParticipantScreen(page, name, '04-preparacion')
      await page.getByRole('button', { name: 'Volver' }).click()
      assert.equal(await page.locator('output#participant-code').textContent(), saved.code)
      assert.equal(await age.inputValue(), '28')
      assert.equal(await gender.inputValue(), explicitGender)
      await checkParticipantScreen(page, name, '05-identificacion-registrada')
      await page.getByRole('button', { name: 'Volver' }).click()
      assert.equal(await consent.isDisabled(), true)
      const closed = page.waitForResponse((res) => res.url().endsWith(`/sessions/${saved.id}/finish`))
      await page.getByRole('button', { name: 'Retirar consentimiento y salir' }).click()
      assert.ok((await (await closed).json()).ended_at)
      await page.getByText('Tu sesión se cerró.', { exact: true }).waitFor()
      assert.equal(await page.evaluate(() => sessionStorage.length), 0)
      assert.equal(registrations, 1)
    } finally {
      await page.close()
    }
  })
}

test('keeps the draft and reopens the same session after a lost save response and an interrupted lookup', async () => {
  const page = await browser.newPage()
  try {
    await observeCamera(page)
    await page.goto(baseUrl)
    await goToIdentification(page)
    const age = page.getByRole('spinbutton', { name: '¿Cuántos años tienes?' })
    const gender = page.getByRole('combobox', { name: /género/ })
    const next = page.getByRole('button', { name: 'Continuar', exact: true })
    const attempts = []
    let committed
    await page.route('**/api/sessions/registration', async (route) => {
      if (route.request().method() !== 'POST') return route.continue()
      attempts.push(route.request().postDataJSON())
      if (attempts.length !== 1) return route.continue()
      const response = await route.fetch()
      committed = await response.json()
      await route.abort()
    })
    await age.fill('43')
    await gender.selectOption('No binario')
    await page.locator('form').evaluate((form) => { form.requestSubmit(); form.requestSubmit() })
    await page.getByText(/No se pudo confirmar el registro/).waitFor()
    assert.equal(attempts.length, 1)
    assert.equal(await age.inputValue(), '43')
    assert.equal(await gender.inputValue(), 'No binario')
    assert.equal(await page.evaluate(() => window.testCameraCalls), 0)
    assert.deepEqual(await page.evaluate(() => Object.values(sessionStorage)), [attempts[0].registration_id])
    assert.ok(committed.id)
    const retried = nextSession(page)
    await next.click()
    assert.deepEqual(await (await retried).json(), committed)
    assert.deepEqual(attempts[0], attempts[1])
    await page.getByText('Sesión registrada.', { exact: true }).waitFor()

    await page.route('**/api/sessions/registration', (route) => route.fulfill({ status: 503 }))
    await page.reload()
    await page.getByText(/No se pudo consultar el registro/).waitFor()
    assert.equal(await page.getByRole('button', { name: 'Verificar cámara' }).count(), 0)
    await page.unroute('**/api/sessions/registration')
    await page.getByRole('button', { name: 'Reintentar consulta' }).click()
    await page.getByText('Sesión registrada.', { exact: true }).waitFor()
    await page.getByText(committed.code, { exact: true }).waitFor()
    await page.getByRole('button', { name: 'Volver' }).click()
    assert.equal(await page.locator('output#participant-code').textContent(), committed.code)
    assert.equal(await age.inputValue(), '43')
    assert.equal(await gender.inputValue(), 'No binario')
    await next.click()
    assert.equal(await page.evaluate(() => window.testCameraCalls), 0)
    assert.equal(attempts.length, 2)
    const closed = page.waitForResponse((res) => res.url().endsWith(`/sessions/${committed.id}/finish`))
    await page.getByRole('button', { name: 'Terminar preparación' }).click()
    assert.ok((await (await closed).json()).ended_at)
    await page.reload()
    await page.getByText('La sesión de prueba quedó cerrada.').waitFor()
    await page.getByRole('button', { name: 'Volver al inicio' }).click()
    await page.getByRole('button', { name: 'Comenzar' }).waitFor()
  } finally {
    await page.close()
  }
})

test('reports denied camera permission without leaving a capture active', async () => {
  const page = await browser.newPage()
  try {
    await page.addInitScript(() => {
      navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('Denied', 'NotAllowedError'))
    })
    await page.goto(baseUrl)
    await goToIdentification(page)
    await page.getByRole('spinbutton', { name: '¿Cuántos años tienes?' }).fill('30')
    await page.getByRole('button', { name: 'Continuar', exact: true }).click()
    await page.getByRole('button', { name: 'Verificar cámara' }).click()
    await page.getByRole('alert').filter({ hasText: 'El permiso de cámara fue denegado.' }).waitFor()
    assert.equal(await page.locator('video').evaluate((video) => video.srcObject), null)
    const closed = page.waitForResponse((res) => res.url().endsWith('/finish'))
    await page.getByRole('button', { name: 'Terminar preparación' }).click()
    assert.ok((await (await closed).json()).ended_at)
  } finally {
    await page.close()
  }
})

test('samples a synthetic camera in the separate researcher panel and displays persisted real worker responses', async () => {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
  try {
    await observeCamera(page)
    await page.goto(`${baseUrl}/investigador`)
    await page.getByRole('heading', { name: 'Panel técnico de pruebas' }).waitFor()
    await page.getByLabel('Código de participante').fill(`TEST-${Date.now()}`)
    await page.getByRole('checkbox', { name: /doy mi consentimiento/ }).check()
    const created = nextSession(page, '/api/sessions')
    await page.getByRole('button', { name: 'Registrar sesión', exact: true }).click()
    const study = await (await created).json()
    assert.equal(await page.evaluate(() => window.testCameraCalls), 0)
    const initialized = page.waitForResponse((res) => res.url().endsWith(`/sessions/${study.id}/prepare`), { timeout: 55_000 })
    await page.getByRole('button', { name: 'Preparar herramientas' }).click()
    const warm = await (await initialized).json()
    assert.ok(warm.every((worker) => worker.status === 'ready' && worker.setup_ms > 0 && worker.warmup_ms > 0))
    await page.getByRole('list', { name: 'Preparación de herramientas' }).getByText('Disponible', { exact: true }).first().waitFor()
    await page.getByLabel('Intervalo de muestreo', { exact: true }).selectOption('1000')
    await page.getByLabel('Resolución máxima', { exact: true }).selectOption('320x240')
    const sent = page.waitForResponse((res) => res.request().method() === 'PUT' && res.url().includes('/frames/'), { timeout: 50_000 })
    await page.getByRole('button', { name: 'Iniciar captura' }).click()
    const response = await sent
    assert.equal(response.status(), 200)
    const frame = await response.json()
    assert.equal(frame.session_id, study.id)
    assert.equal(frame.status, 'complete')
    assert.equal(frame.sha256, response.request().headers()['x-frame-sha256'])
    assert.ok(frame.capture_ms > 0)
    assert.deepEqual(frame.predictions.map(({ status }) => status), ['no_face', 'no_face'])
    await page.getByText(frame.frame_id, { exact: true }).waitFor()
    assert.equal(response.request().headers()['x-sample-interval-ms'], '1000')
    assert.equal(response.request().headers()['x-require-ready'], 'true')
    assert.equal(frame.width, 320)
    assert.equal(frame.height, 240)
    const results = page.getByRole('list', { name: 'Resultados de ambos workers' })
    assert.equal(await results.getByText('Sin rostro', { exact: true }).count(), 2)
    for (const result of frame.predictions) await results.getByText(`${result.inference_ms.toFixed(1)} ms`, { exact: true }).first().waitFor()
    const persisted = await page.request.get(`${baseUrl}/api/sessions/${study.id}/frames/${frame.frame_id}`)
    assert.deepEqual((await persisted.json()).predictions, frame.predictions)
    await page.getByRole('button', { name: 'Detener captura' }).click()
    assert.equal(await cameraStopped(page), true)
    assert.equal(await page.getByRole('heading', { name: 'Último fotograma procesado' }).count(), 0)
    await page.getByRole('button', { name: 'Iniciar captura' }).click()
    await page.getByText('Captura activa', { exact: true }).waitFor()
    await page.evaluate(() => window.testCameraStream.getVideoTracks()[0].dispatchEvent(new Event('ended')))
    await page.getByRole('alert').filter({ hasText: 'La cámara se desconectó.' }).waitFor()
    assert.equal(await cameraStopped(page), true)
    const closed = page.waitForResponse((res) => res.url().endsWith(`/sessions/${study.id}/finish`))
    await page.getByRole('button', { name: 'Finalizar sesión' }).click()
    assert.ok((await (await closed).json()).ended_at)
    await page.getByText('Sesión técnica cerrada.', { exact: true }).waitFor()
  } finally {
    await page.close()
  }
})

test('releases a late camera permission after verification was cancelled', async () => {
  const page = await browser.newPage()
  try {
    await page.addInitScript(() => {
      navigator.mediaDevices.getUserMedia = () => new Promise((resolve) => {
        window.completeCameraPermission = () => {
          const canvas = document.createElement('canvas')
          canvas.width = canvas.height = 20
          window.testCameraStream = canvas.captureStream()
          resolve(window.testCameraStream)
        }
      })
    })
    await page.goto(baseUrl)
    await goToIdentification(page)
    await page.getByRole('spinbutton', { name: '¿Cuántos años tienes?' }).fill('30')
    await page.getByRole('button', { name: 'Continuar', exact: true }).click()
    await page.getByRole('button', { name: 'Verificar cámara' }).click()
    await page.getByRole('button', { name: 'Detener verificación' }).click()
    await page.evaluate(() => window.completeCameraPermission())
    await page.waitForFunction(() => window.testCameraStream.getTracks().every((track) => track.readyState === 'ended'))
    assert.equal(await page.locator('video').evaluate((video) => video.srcObject), null)
    const closed = page.waitForResponse((res) => res.url().endsWith('/finish'))
    await page.getByRole('button', { name: 'Terminar preparación' }).click()
    assert.ok((await (await closed).json()).ended_at)
  } finally {
    await page.close()
  }
})

test('draws real detections over a separate synthetic snapshot and preserves its original hash', async () => {
  const page = await browser.newPage({ viewport: { width: 1366, height: 1000 } })
  try {
    const face = await readFile(new URL('./fixtures/synthetic-face.png', import.meta.url))
    await page.addInitScript((base64) => {
      navigator.mediaDevices.getUserMedia = async () => {
        const image = new Image()
        image.src = 'data:image/png;base64,' + base64
        await image.decode()
        const canvas = document.createElement('canvas')
        canvas.width = 640
        canvas.height = 480
        const draw = canvas.getContext('2d')
        draw.fillStyle = '#b9cdc0'
        draw.fillRect(0, 0, 640, 480)
        draw.drawImage(image, 192, 112)
        window.testCameraStream = canvas.captureStream(10)
        window.testCameraCanvas = canvas
        return window.testCameraStream
      }
    }, face.toString('base64'))
    await page.goto(`${baseUrl}/investigador`)
    await page.getByLabel('Código de participante').fill(`SYNTH-${Date.now()}`)
    await page.getByRole('checkbox').check()
    await page.getByRole('button', { name: 'Registrar sesión', exact: true }).click()
    assert.equal(await page.getByLabel('Intervalo de muestreo', { exact: true }).inputValue(), '2000')
    assert.equal(await page.getByLabel('Resolución máxima', { exact: true }).inputValue(), '640x480')
    const initialized = page.waitForResponse((response) => response.url().endsWith('/prepare'), { timeout: 55_000 })
    await page.getByRole('button', { name: 'Preparar herramientas' }).click()
    assert.ok((await (await initialized).json()).every((worker) => worker.status === 'ready'))
    const sent = page.waitForResponse((res) => res.request().method() === 'PUT' && res.url().includes('/frames/'))
    await page.getByRole('button', { name: 'Iniciar captura' }).click()
    const frame = await (await sent).json()
    assert.deepEqual(frame.predictions.map((prediction) => prediction.face_count), [1, 1])
    await page.getByRole('heading', { name: 'Último fotograma procesado' }).waitFor()
    const boxes = page.locator('.snapshot-image svg rect')
    assert.equal(await boxes.count(), 2)
    for (const prediction of frame.predictions) {
      const rect = page.locator(`.snapshot-image rect[data-tool="${prediction.tool}"]`)
      assert.equal(Number(await rect.getAttribute('x')), prediction.regions[0].box[0])
      assert.equal(Number(await rect.getAttribute('width')), prediction.regions[0].box[2])
    }
    const fingerprint = await page.locator('.snapshot-image img').evaluate(async (image) => {
      const bytes = await (await fetch(image.src)).arrayBuffer()
      const hash = await crypto.subtle.digest('SHA-256', bytes)
      return Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, '0')).join('')
    })
    assert.equal(fingerprint, frame.sha256)
    await page.getByLabel('Mostrar cajas delimitadoras').uncheck()
    assert.equal(await page.locator('.snapshot-image svg').count(), 0)
    await page.getByLabel('Mostrar cajas delimitadoras').check()
    const output = new URL('../docs/captura-deteccion-facial/', import.meta.url)
    await mkdir(output, { recursive: true })
    await page.evaluate(() => document.fonts.ready)
    await page.screenshot({ path: fileURLToPath(new URL('panel-escritorio.png', output)), fullPage: true })
    await page.setViewportSize({ width: 390, height: 844 })
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
    await page.screenshot({ path: fileURLToPath(new URL('panel-movil.png', output)), fullPage: true })
    await page.getByRole('button', { name: 'Detener captura' }).click()
    assert.equal(await cameraStopped(page), true)
    await page.getByRole('button', { name: 'Finalizar sesión' }).click()
    await page.getByText('Sesión técnica cerrada.', { exact: true }).waitFor()
  } finally {
    await page.close()
  }
})
