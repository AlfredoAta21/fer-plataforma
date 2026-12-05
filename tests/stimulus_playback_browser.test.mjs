import assert from 'node:assert/strict'
import { spawn, execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { mkdtemp, mkdir, writeFile, rm } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { createServer as tcpServer } from 'node:net'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { test } from 'node:test'
import { setTimeout as delay } from 'node:timers/promises'
import { fileURLToPath, pathToFileURL } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
const python = join(root, '.venv-backend', 'Scripts', 'python.exe')
const require = createRequire(new URL('../frontend/package.json', import.meta.url))
const { chromium } = require('playwright-core')
const { createServer } = await import(pathToFileURL(require.resolve('vite')).href)

async function freePort() {
  const server = tcpServer()
  await new Promise((done, fail) => { server.on('error', fail); server.listen(0, '127.0.0.1', done) })
  const { port } = server.address()
  await new Promise((done) => server.close(done))
  return port
}

async function syntheticMp4(browser) {
  const page = await browser.newPage()
  try {
    await page.setContent('<button type="button">Generar estímulo sintético</button>')
    await page.evaluate(() => {
      document.querySelector('button').onclick = () => {
        window.clip = (async () => {
          const canvas = document.createElement('canvas')
          canvas.width = 160
          canvas.height = 90
          const context = canvas.getContext('2d')
          const media = canvas.captureStream(20)
          const audio = new AudioContext()
          await audio.resume()
          const oscillator = audio.createOscillator()
          const gain = audio.createGain()
          gain.gain.value = 0.02
          const output = audio.createMediaStreamDestination()
          oscillator.connect(gain).connect(output)
          oscillator.start()
          media.addTrack(output.stream.getAudioTracks()[0])
          const writer = new MediaRecorder(media, { mimeType: 'video/mp4;codecs=avc1.42001E,mp4a.40.2' })
          const chunks = []
          writer.ondataavailable = event => chunks.push(event.data)
          let frame = 0
          const paint = setInterval(() => {
            context.fillStyle = frame++ % 2 ? '#426790' : '#385b7f'
            context.fillRect(0, 0, 160, 90)
          }, 50)
          const finished = new Promise(done => { writer.onstop = done })
          writer.start()
          await new Promise(done => setTimeout(done, 5300))
          writer.stop()
          await finished
          clearInterval(paint)
          media.getTracks().forEach(track => track.stop())
          await audio.close()
          const blob = new Blob(chunks, { type: 'video/mp4' })
          const url = URL.createObjectURL(blob)
          const video = document.createElement('video')
          try {
            await new Promise((done, fail) => {
              video.onloadedmetadata = done
              video.onerror = fail
              video.src = url
            })
            return { duration: video.duration, bytes: Array.from(new Uint8Array(await blob.arrayBuffer())) }
          } finally {
            URL.revokeObjectURL(url)
          }
        })()
      }
    })
    await page.getByRole('button').click()
    const clip = await page.evaluate(() => window.clip)
    return { duration: clip.duration, bytes: Buffer.from(clip.bytes) }
  } finally {
    await page.close()
  }
}

test('reproduce con audio, mantiene 1 FPS de video y espera el último PNG', { timeout: 70000 }, async () => {
  const browser = await chromium.launch({ channel: 'msedge',
    args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] })
  const work = await mkdtemp(join(tmpdir(), 'fer-video-browser-'))
  let backend
  let vite
  try {
    const { bytes, duration } = await syntheticMp4(browser)
    assert.ok(bytes.length > 1000)
    assert.equal(Math.floor(duration), 5)
    const materials = join(work, 'materials')
    const folder = join(materials, 'videoclips', 'Pruebas')
    const images = join(work, 'images')
    const database = join(work, 'study.sqlite3')
    await mkdir(folder, { recursive: true })
    await writeFile(join(folder, 'prueba.mp4'), bytes)
    await writeFile(join(materials, 'catalogo_estimulos.json'), JSON.stringify({ version: 1, estimulos: [{
      id: 'pilot-demo', titulo: 'Título reservado', ruta_relativa: 'videoclips/Pruebas/prueba.mp4',
      formato: 'MP4', estado_seleccion: 'candidato', tamano_bytes: bytes.length, duracion_segundos: duration,
      sha256: createHash('sha256').update(bytes).digest('hex'), emocion_objetivo: 'miedo',
    }] }))
    const apiPort = await freePort()
    const apiUrl = `http://127.0.0.1:${apiPort}`
    backend = spawn(python, ['-m', 'uvicorn', 'backend.app.main:app', '--host', '127.0.0.1',
      '--port', String(apiPort)], { cwd: root, env: { ...process.env, FER_DB_PATH: database,
      FER_STIMULUS_ROOT: materials, FER_STIMULUS_ID: 'pilot-demo', FER_STIMULUS_CAPTURE_ROOT: images },
    windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'] })
    let errors = ''
    backend.stderr.on('data', data => { errors += data })
    for (let attempt = 0; attempt < 50; attempt++) {
      if (await fetch(apiUrl + '/api/health').then(r => r.ok).catch(() => false)) break
      assert.ok(attempt < 49 && backend.exitCode === null, errors)
      await delay(150)
    }
    const webPort = await freePort()
    const frontend = resolve(root, 'frontend')
    vite = await createServer({ root: frontend, configFile: join(frontend, 'vite.config.ts'),
      server: { port: webPort, proxy: { '/api': apiUrl } } })
    await vite.listen()
    const page = await browser.newPage()
    await page.addInitScript(() => {
      const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices)
      window.cameraRequests = []
      navigator.mediaDevices.getUserMedia = async (options) => {
        window.cameraRequests.push(options)
        const stream = await real(options)
        window.cameraTracks = stream.getTracks()
        return stream
      }
    })
    const packets = []
    const requests = []
    const responses = []
    page.on('request', request => requests.push(request.url()))
    page.on('response', response => {
      if (response.request().method() === 'PUT' && response.url().includes('/frames/')) responses.push(response.status())
    })
    let releaseLast
    const holdLast = new Promise(done => { releaseLast = done })
    await page.route('**/api/stimulus-playback/sessions/*/frames/*', async route => {
      const headers = route.request().headers()
      packets.push({ sequence: Number(headers['x-sequence']), mediaMs: Number(headers['x-stimulus-ms']),
        hash: headers['x-frame-sha256'], bytes: route.request().postDataBuffer() })
      if (headers['x-sequence'] === '5') await holdLast
      await route.continue()
    })
    await page.goto(`http://127.0.0.1:${webPort}`)
    await page.getByRole('button', { name: 'Comenzar' }).click()
    await page.getByRole('checkbox').check()
    await page.getByRole('button', { name: 'Aceptar y continuar' }).click()
    await page.getByLabel('¿Cuántos años tienes?').fill('25')
    await page.getByRole('button', { name: 'Continuar', exact: true }).click()
    await page.getByRole('button', { name: 'Continuar al video' }).click()
    const authorize = page.getByRole('button', { name: 'Autorizar cámara' })
    await authorize.waitFor()
    const playbackRequestStart = requests.length
    assert.equal(await authorize.isDisabled(), true)
    assert.deepEqual(await page.evaluate(() => window.cameraRequests), [])
    await page.getByRole('checkbox', { name: /Autorizo/ }).check()
    await authorize.click()
    await page.getByRole('button', { name: 'Reproducir video' }).waitFor()
    assert.equal(await page.evaluate(() => window.cameraRequests[0].audio), false)
    assert.equal(packets.length, 0)
    const stimulus = page.locator('.stimulus-video')
    await page.getByRole('button', { name: 'Reproducir video' }).click()
    await page.waitForFunction(() => document.querySelector('.stimulus-video').currentTime > 1.25)
    assert.ok(await stimulus.evaluate(video => !video.muted && video.webkitAudioDecodedByteCount > 0))
    await page.getByRole('button', { name: 'Pausar video' }).click()
    assert.equal(packets.length, 1)
    const pausedAt = await stimulus.evaluate(video => video.currentTime)
    await stimulus.evaluate(video => { video.currentTime = 3.5 })
    await delay(1300)
    assert.ok(Math.abs(await stimulus.evaluate(video => video.currentTime) - pausedAt) < 0.3)
    assert.equal(packets.length, 1)
    await page.getByRole('button', { name: 'Reanudar video' }).click()
    await page.getByText('Confirmando el almacenamiento y el cierre…').waitFor()
    assert.equal(packets.length, 5)
    assert.equal(responses.length, 4)
    releaseLast()
    await page.getByText('El video terminó y se confirmó el cierre del almacenamiento local.').waitFor()
    assert.deepEqual(responses, [200, 200, 200, 200, 200])
    assert.deepEqual(packets.map(packet => packet.sequence), [1, 2, 3, 4, 5])
    for (const packet of packets) {
      assert.ok(packet.mediaMs >= packet.sequence * 1000 && packet.mediaMs < packet.sequence * 1000 + 250)
      assert.equal(createHash('sha256').update(packet.bytes).digest('hex'), packet.hash)
    }
    assert.ok(await page.evaluate(() => window.cameraTracks.every(track => track.readyState === 'ended')))
    assert.ok(requests.some(url => /\/media\/[0-9a-f-]{36}$/.test(url)))
    assert.ok(!requests.some(url => /prueba\.mp4|miedo|\/prepare/.test(url)))
    assert.ok(!requests.slice(playbackRequestStart).some(url => /\/workers|\/api\/sessions\/\d+\/frames/.test(url)))
    const audit = JSON.parse(execFileSync(python, ['-m', 'backend.app.process_deferred', '--database', database,
      '--images', images, '--json', 'verify', '1'], { cwd: root, encoding: 'utf8', windowsHide: true }))
    assert.equal(audit.valid, 5)
  } finally {
    await browser.close()
    await vite?.close()
    if (backend?.exitCode === null) {
      const exited = new Promise(done => backend.once('exit', done))
      backend.kill()
      await exited
    }
    assert.equal(dirname(resolve(work)), resolve(tmpdir()))
    await rm(work, { recursive: true, force: true, maxRetries: 4, retryDelay: 250 })
  }
})
