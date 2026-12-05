import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { createRequire } from 'node:module'
import { setTimeout as pause } from 'node:timers/promises'
import { after, before, test } from 'node:test'

const require = createRequire(new URL('../frontend/package.json', import.meta.url))
const { chromium } = require('playwright-core')
const base = process.env.FER_DEFERRED_TEST_URL ?? 'http://127.0.0.1:8030'
let browser

before(async () => { browser = await chromium.launch({ channel: 'msedge', args: [
  '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream',
] }) })
after(async () => { await browser?.close() })

test('recupera el recibo, omite una oportunidad y espera el PNG en curso al cerrar', async () => {
  const page = await browser.newPage()
  try {
    let uploads = 0
    await page.addInitScript(() => {
      navigator.mediaDevices.getUserMedia = () => { throw new Error('Esta prueba solo debe usar vídeo sintético') }
    })
    await page.route('**/api/deferred/sessions/*/frames/*', async (route) => {
      if (route.request().method() !== 'PUT') return route.continue()
      uploads += 1
      if (uploads === 1) {
        const saved = await route.fetch()
        assert.equal(saved.status(), 200)
        return route.abort()
      }
      if (uploads === 2) await pause(1650)
      return route.continue()
    })
    await page.goto(base)
    assert.equal(await page.getByRole('button', { name: 'Iniciar prueba' }).isDisabled(), true)
    await page.getByLabel('Fuente de captura').selectOption('synthetic')
    await page.getByLabel(/Confirmo el almacenamiento/).check()
    await page.getByRole('button', { name: 'Iniciar prueba' }).click()
    await page.getByRole('status').filter({ hasText: /1 omisión/ }).waitFor()
    await page.getByRole('button', { name: 'Terminar captura' }).click()
    const result = await page.evaluate(() => window.deferredDiagnostic)
    assert.equal(result.session.status, 'finished')
    assert.equal(result.session.source, 'synthetic')
    assert.deepEqual(result.counts, { opportunities: 3, selected: 2, sent: 2, confirmed: 2, skipped: 1, errors: 0 })
    assert.equal(result.session.stored, 2)
    assert.equal(result.samples[0].recovered, true)
    assert.deepEqual(result.samples.map((item) => item.sequence), [1, 2])
    assert.deepEqual(result.omissions, [{ sequence: 3, reason: 'busy' }])
    assert.deepEqual(result.session.client_counts.omissions, result.omissions)
    assert.equal(uploads, 2)
    assert.equal(await page.evaluate(() => document.querySelector('video').srcObject), null)
    assert.deepEqual(await page.evaluate(() => [localStorage.length, sessionStorage.length]), [0, 0])
  } finally {
    await page.close()
  }
})

test('informa la falta de espacio y cierra sin confirmar el PNG fallido', async () => {
  const page = await browser.newPage()
  try {
    let uploads = 0
    await page.route('**/api/deferred/sessions/*/frames/*', async (route) => {
      if (route.request().method() !== 'PUT') return route.continue()
      uploads += 1
      if (uploads === 1) return route.fulfill({ status: 507, json: { detail: 'Espacio insuficiente.' } })
      return route.continue()
    })
    await page.goto(base)
    await page.getByLabel('Fuente de captura').selectOption('synthetic')
    await page.getByLabel(/Confirmo el almacenamiento/).check()
    await page.getByRole('button', { name: 'Iniciar prueba' }).click()
    await page.getByRole('status').filter({ hasText: /1 error/ }).waitFor()
    await page.getByRole('button', { name: 'Terminar captura' }).click()
    const result = await page.evaluate(() => window.deferredDiagnostic)
    assert.equal(result.session.status, 'finished')
    assert.equal(result.counts.errors, 1)
    assert.equal(result.samples[0].error, 'Espacio insuficiente.')
    assert.equal(result.session.client_counts.failures[0].frame_id, result.samples[0].frame_id)
    assert.equal(result.session.stored, 0)
    assert.equal(uploads, 1)
  } finally {
    await page.close()
  }
})

function simulateCamera(page, mode = 'ready') {
  return page.addInitScript((behavior) => {
    window.cameraRequests = []
    navigator.mediaDevices.getUserMedia = async (constraints) => {
      window.cameraRequests.push(constraints)
      if (behavior === 'denied') throw new DOMException('Simulated permission rejection', 'NotAllowedError')
      if (behavior === 'wait') await new Promise((resolve) => { window.grantCamera = resolve })
      const canvas = document.createElement('canvas')
      canvas.width = 1280
      canvas.height = 720
      const ctx = canvas.getContext('2d')
      ctx.fillStyle = '#375675'
      ctx.fillRect(0, 0, 1280, 720)
      window.fakeCamera = canvas.captureStream(30)
      let x = 0
      const timer = setInterval(() => {
        if (window.fakeCamera.getVideoTracks()[0].readyState === 'ended') return clearInterval(timer)
        ctx.fillStyle = '#82dbc4'
        ctx.fillRect(x++ % 1280, 300, 2, 100)
      }, 1000 / 30)
      return window.fakeCamera
    }
  }, mode)
}

async function startWebcamPreview(page) {
  await page.getByLabel(/Autorizo el uso de mi cámara/).check()
  await page.getByRole('button', { name: 'Activar cámara' }).click()
  await page.getByText('Vista previa de la cámara activa.').waitFor()
}

test('solicita permiso explícito y guarda PNG de cámara simulada a 1 FPS con su SHA-256', async () => {
  const page = await browser.newPage()
  try {
    await simulateCamera(page)
    const sent = new Map()
    const requests = []
    await page.exposeFunction('inspectSentPng', (frameId, bytes) => { sent.set(frameId, Buffer.from(bytes)) })
    await page.addInitScript(() => {
      const fetchLocal = window.fetch.bind(window)
      window.fetch = async (input, options) => {
        if (options?.method === 'PUT' && options.body instanceof Blob) {
          const bytes = new Uint8Array(await options.body.arrayBuffer())
          await window.inspectSentPng(String(input).split('/').at(-1), Array.from(bytes))
        }
        return fetchLocal(input, options)
      }
    })
    page.on('request', (request) => {
      const path = new URL(request.url()).pathname
      requests.push([request.method(), path])
    })
    await page.goto(base)
    assert.equal(await page.getByLabel('Fuente de captura').inputValue(), 'webcam')
    assert.equal(await page.getByRole('button', { name: 'Activar cámara' }).isDisabled(), true)
    assert.equal(await page.getByRole('button', { name: 'Iniciar prueba' }).isDisabled(), true)
    assert.equal(await page.evaluate(() => window.cameraRequests.length), 0)
    await page.getByLabel(/Autorizo el uso de mi cámara/).check()
    assert.equal(await page.evaluate(() => window.cameraRequests.length), 0)
    assert.equal(await page.getByRole('button', { name: 'Iniciar prueba' }).isDisabled(), true)
    await page.getByRole('button', { name: 'Activar cámara' }).click()
    await page.getByText('Vista previa de la cámara activa.').waitFor()
    assert.deepEqual(await page.evaluate(() => window.cameraRequests), [
      { audio: false, video: { width: { ideal: 640 }, height: { ideal: 480 } } },
    ])
    assert.equal(await page.locator('video').evaluate((video) => video.videoWidth), 1280)
    assert.ok(requests.every(([method]) => method === 'GET'))

    await page.getByRole('button', { name: 'Iniciar prueba' }).click()
    await page.waitForFunction(() => document.querySelector('#stored-count').textContent === '3')
    await page.getByRole('button', { name: 'Terminar captura' }).click()
    const result = await page.evaluate(() => window.deferredDiagnostic)
    assert.equal(result.session.source, 'webcam')
    assert.equal(result.session.status, 'finished')
    assert.ok(result.session.ended_at)
    assert.equal(result.session.stored, 3)
    assert.equal(result.counts.skipped, 0)
    assert.equal(result.counts.errors, 0)
    assert.equal(result.session.bytes_total, result.samples.reduce((sum, sample) => sum + sample.size_bytes, 0))
    assert.equal(await page.locator('#captured-count').textContent(), '3')
    assert.equal(await page.locator('#sent-count').textContent(), '3')
    assert.match(await page.locator('#bytes-used').getAttribute('title'), /[1-9][\d,]* bytes/)
    assert.equal(await page.evaluate(() => window.fakeCamera.getVideoTracks()[0].readyState), 'ended')
    assert.equal(await page.locator('video').evaluate((video) => video.srcObject), null)
    assert.equal(await page.getByLabel(/Autorizo el uso de mi cámara/).isChecked(), false)
    assert.deepEqual(result.samples.map((sample) => sample.sequence), [1, 2, 3])
    for (const sample of result.samples) {
      assert.equal(sample.source, 'webcam')
      assert.equal(sample.processing_status, 'pending')
      assert.deepEqual([sample.width, sample.height], [640, 360])
      assert.equal(sample.sample_interval_ms, 1000)
      assert.equal(sample.sha256, createHash('sha256').update(sent.get(sample.frame_id)).digest('hex'))
      const receipt = await page.request.get(`${base}/api/deferred/sessions/${result.session.session_id}/frames/${sample.frame_id}`)
      assert.equal((await receipt.json()).sha256, sample.sha256)
    }
    for (const item of result.samples.slice(1)) {
      assert.ok(item.observed_interval_ms >= 850 && item.observed_interval_ms <= 1150, item.observed_interval_ms)
    }
    const audit = await (await page.request.get(`${base}/api/deferred/audit`)).json()
    assert.equal(audit.valid, audit.records)
    assert.ok(requests.every(([, path]) => !/\/prepare|\/workers/.test(path)))
  } finally {
    await page.close()
  }
})

test('informa que se rechazó el permiso y mantiene el almacenamiento deshabilitado', async () => {
  const page = await browser.newPage()
  try {
    await simulateCamera(page, 'denied')
    await page.goto(base)
    await page.getByLabel(/Autorizo el uso de mi cámara/).check()
    await page.getByRole('button', { name: 'Activar cámara' }).click()
    await page.getByRole('status').filter({ hasText: /permiso de cámara fue rechazado/ }).waitFor()
    assert.equal(await page.evaluate(() => window.cameraRequests.length), 1)
    assert.equal(await page.getByRole('button', { name: 'Activar cámara' }).isEnabled(), true)
    assert.equal(await page.getByRole('button', { name: 'Iniciar prueba' }).isDisabled(), true)
    assert.equal(await page.locator('video').evaluate((video) => video.srcObject), null)
  } finally {
    await page.close()
  }
})

test('cierra la sesión y guarda la causa al desconectar la cámara simulada', async () => {
  const page = await browser.newPage()
  try {
    await simulateCamera(page)
    await page.goto(base)
    await startWebcamPreview(page)
    await page.getByRole('button', { name: 'Iniciar prueba' }).click()
    await page.waitForFunction(() => document.querySelector('#stored-count').textContent === '1')
    await page.evaluate(() => window.fakeCamera.getVideoTracks()[0].dispatchEvent(new Event('ended')))
    const result = await page.evaluate(() => window.deferredDiagnostic)
    assert.equal(result.session.status, 'finished')
    assert.equal(result.session.client_counts.stop_reason, 'camera_disconnected')
    assert.equal(result.session.stored, 1)
    await page.getByRole('status').filter({ hasText: /La cámara se desconectó.*Sesión/ }).waitFor()
    assert.equal(await page.evaluate(() => window.fakeCamera.getVideoTracks()[0].readyState), 'ended')
    assert.equal(await page.locator('video').evaluate((video) => video.srcObject), null)
  } finally {
    await page.close()
  }
})

test('libera una pista que llega después de cancelar la solicitud de permiso', async () => {
  const page = await browser.newPage()
  try {
    await simulateCamera(page, 'wait')
    await page.goto(base)
    await page.getByLabel(/Autorizo el uso de mi cámara/).check()
    await page.getByRole('button', { name: 'Activar cámara' }).click()
    await page.getByRole('button', { name: 'Cancelar activación' }).click()
    await page.evaluate(() => window.grantCamera())
    await page.waitForFunction(() => window.fakeCamera?.getVideoTracks()[0].readyState === 'ended')
    assert.equal(await page.locator('video').evaluate((video) => video.srcObject), null)
    assert.equal(await page.getByRole('button', { name: 'Iniciar prueba' }).isDisabled(), true)
  } finally {
    await page.close()
  }
})

test('cambiar de fuente libera la vista previa y requiere una nueva autorización', async () => {
  const page = await browser.newPage()
  try {
    await simulateCamera(page)
    await page.goto(base)
    await startWebcamPreview(page)
    await page.getByLabel('Fuente de captura').selectOption('synthetic')
    assert.equal(await page.evaluate(() => window.fakeCamera.getVideoTracks()[0].readyState), 'ended')
    assert.equal(await page.getByLabel(/Confirmo el almacenamiento/).isChecked(), false)
    assert.equal(await page.getByRole('button', { name: 'Iniciar prueba' }).isDisabled(), true)
    assert.equal(await page.locator('video').evaluate((video) => video.srcObject), null)
    assert.equal(await page.evaluate(() => window.deferredDiagnostic), undefined)
  } finally {
    await page.close()
  }
})
