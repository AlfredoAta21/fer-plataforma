const endpoint = '/api/deferred/sessions'
const intervalMs = 1000

class RequestError extends Error {
  constructor(status, detail) {
    super(detail)
    this.status = status
  }
}

async function request(path, options) {
  const response = await fetch(path, { cache: 'no-store', signal: AbortSignal.timeout(5000), ...options })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new RequestError(response.status, typeof body?.detail === 'string' ? body.detail : `Error HTTP ${response.status}.`)
  }
  return response.json()
}

function post(path, body) {
  return request(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
}

function mayRetry(error) {
  return !(error instanceof RequestError) || [500, 502, 503, 504].includes(error.status)
}

async function sendFrame(path, png, headers) {
  const put = () => request(path, { method: 'PUT', headers, body: png })
  try {
    return { receipt: await put(), recovered: false }
  } catch (error) {
    if (!mayRetry(error)) throw error
    try {
      return { receipt: await request(path), recovered: true }
    } catch (lookup) {
      if (lookup.status !== 404) throw lookup
      return { receipt: await put(), recovered: true }
    }
  }
}

export async function startDeferredCapture(video, { limit, source, consent, onUpdate, onStop }) {
  if (!consent) throw new Error('Confirma el almacenamiento de la prueba.')
  const session = await post(endpoint, { consent, source })
  if (session.source !== source) throw new Error('Reinicia el diagnóstico para que pueda registrar la fuente de captura.')
  const sessionPath = `${endpoint}/${session.session_id}`
  const canvas = document.createElement('canvas')
  const counts = { opportunities: 0, selected: 0, sent: 0, confirmed: 0, skipped: 0, errors: 0 }
  const samples = []
  const omissions = []
  const started = performance.now()
  let bytesStored = 0
  let lastSelected, active, timer, closing, resolveDone, rejectDone
  const done = new Promise((resolve, reject) => { resolveDone = resolve; rejectDone = reject })

  async function capture(sequence) {
    const sample = { frame_id: crypto.randomUUID(), sequence, captured_at: new Date().toISOString() }
    const selectedAt = performance.now()
    sample.observed_interval_ms = lastSelected === undefined ? null : selectedAt - lastSelected
    lastSelected = selectedAt
    counts.selected += 1
    try {
      const scale = Math.min(1, 640 / video.videoWidth, 480 / video.videoHeight)
      canvas.width = Math.max(1, Math.floor(video.videoWidth * scale))
      canvas.height = Math.max(1, Math.floor(video.videoHeight * scale))
      const width = canvas.width, height = canvas.height
      const context = canvas.getContext('2d', { alpha: false })
      if (!context) throw new Error('El navegador no pudo preparar el fotograma.')
      context.drawImage(video, 0, 0, width, height)
      const png = await new Promise((resolve, reject) => {
        canvas.toBlob((blob) => blob ? resolve(blob) : reject(new Error('Falló la codificación PNG.')), 'image/png')
      })
      canvas.width = canvas.height = 1
      const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', await png.arrayBuffer()))
      const sha = Array.from(hash, (byte) => byte.toString(16).padStart(2, '0')).join('')
      const headers = { 'Content-Type': 'image/png', 'X-Frame-Sha256': sha, 'X-Captured-At': sample.captured_at,
        'X-Frame-Width': String(width), 'X-Frame-Height': String(height), 'X-Sequence': String(sequence) }
      if (sample.observed_interval_ms !== null) headers['X-Observed-Interval-Ms'] = String(sample.observed_interval_ms)
      const sendingAt = performance.now()
      counts.sent += 1
      onUpdate(counts, bytesStored)
      const { receipt, recovered } = await sendFrame(`${sessionPath}/frames/${sample.frame_id}`, png, headers)
      if (receipt.sha256 !== sha || receipt.frame_id !== sample.frame_id || receipt.sequence !== sequence ||
          receipt.session_id !== session.session_id || receipt.source !== source || receipt.size_bytes !== png.size ||
          receipt.storage_status !== 'stored' || receipt.processing_status !== 'pending') {
        throw new Error('La confirmación no corresponde al PNG original.')
      }
      counts.confirmed += 1
      bytesStored += receipt.size_bytes
      Object.assign(sample, receipt, { roundtrip_ms: performance.now() - sendingAt, recovered })
    } catch (error) {
      counts.errors += 1
      sample.error = error?.message || 'El fotograma quedó sin confirmar.'
    } finally {
      canvas.width = canvas.height = 1
      samples.push(sample)
      onUpdate(counts, bytesStored)
    }
  }

  function stop(reason) {
    if (closing) return done
    closing = true
    clearTimeout(timer)
    onStop()
    const elapsed = performance.now() - started
    Promise.resolve(active).then(async () => {
      const totals = { ...counts, omissions, failures: samples.filter((sample) => sample.error)
        .map(({ sequence, frame_id, error }) => ({ sequence, frame_id, error: error.slice(0, 300) })) }
      if (reason) totals.stop_reason = reason
      let finished
      try {
        finished = await post(`${sessionPath}/finish`, totals)
      } catch (error) {
        if (!mayRetry(error)) throw error
        finished = await post(`${sessionPath}/finish`, totals)
      }
      return { elapsed_ms: elapsed, session: finished, counts, samples, omissions }
    }).then(resolveDone, rejectDone)
    return done
  }

  function tick() {
    if (closing) return
    const due = Math.min(limit, Math.floor((performance.now() - started) / intervalMs))
    while (counts.opportunities < due) {
      const sequence = ++counts.opportunities
      const reason = sequence < due ? 'timer_delay' : active ? 'busy' :
        (video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA || !video.videoWidth) ? 'no_video' : null
      if (reason) {
        counts.skipped += 1
        omissions.push({ sequence, reason })
      } else {
        active = capture(sequence).finally(() => { active = null })
      }
    }
    onUpdate(counts, bytesStored)
    if (counts.opportunities === limit) stop()
    else timer = setTimeout(tick, Math.max(0, started + (counts.opportunities + 1) * intervalMs - performance.now()))
  }

  timer = setTimeout(tick, intervalMs)
  return { done, stop, sessionId: session.session_id }
}

function syntheticVideo(video) {
  const source = document.createElement('canvas')
  source.width = 640
  source.height = 480
  const context = source.getContext('2d', { alpha: false })
  const pixels = context.createImageData(source.width, source.height)
  let seed = 628385
  for (let i = 0; i < pixels.data.length; i += 4) {
    seed ^= seed << 13; seed ^= seed >>> 17; seed ^= seed << 5
    const noise = seed & 31
    pixels.data[i] = 55 + ((i >> 6) % 16) + noise
    pixels.data[i + 1] = 91 + ((i >> 10) % 32) + noise
    pixels.data[i + 2] = 117 + ((i >> 12) % 32) + noise
    pixels.data[i + 3] = 255
  }
  context.putImageData(pixels, 0, 0)
  const stream = source.captureStream(30)
  let frame = 0
  const timer = setInterval(() => {
    context.putImageData(pixels, 0, 0)
    context.fillStyle = '#80d9c8'
    context.fillRect((frame++ * 7) % 560, 200, 80, 80)
  }, 1000 / 30)
  video.srcObject = stream
  return () => {
    clearInterval(timer)
    stream.getTracks().forEach((track) => track.stop())
    video.srcObject = null
  }
}

const preview = document.querySelector('#preview')
const sourceSelect = document.querySelector('#source')
const consent = document.querySelector('#consent')
const consentText = document.querySelector('#consent-text')
const duration = document.querySelector('#duration')
const activateButton = document.querySelector('#activate')
const deactivateButton = document.querySelector('#deactivate')
const startButton = document.querySelector('#start')
const stopButton = document.querySelector('#stop')
const status = document.querySelector('#status')
const previewStatus = document.querySelector('#preview-status')
const metricIds = { selected: '#captured-count', sent: '#sent-count', confirmed: '#stored-count',
  skipped: '#skipped-count', errors: '#error-count' }
const metrics = Object.entries(metricIds).map(([key, id]) => [key, document.querySelector(id)])
const spaceUsed = document.querySelector('#bytes-used')
const number = new Intl.NumberFormat('es-MX', { maximumFractionDigits: 2 })
const interruptions = {
  camera_disconnected: 'La cámara se desconectó.',
  page_hidden: 'La cámara se apagó al ocultar la pestaña.',
  page_closed: 'La captura se detuvo al abandonar la página.',
}
let activeRun, cameraStream, stopReason
let cameraPhase = 'off', previewGeneration = 0, busy = false, closing = false

function syncControls() {
  const webcam = sourceSelect.value === 'webcam'
  activateButton.hidden = deactivateButton.hidden = !webcam
  activateButton.disabled = busy || !consent.checked || cameraPhase !== 'off'
  deactivateButton.disabled = busy || cameraPhase === 'off'
  deactivateButton.textContent = cameraPhase === 'requesting' ? 'Cancelar activación' : 'Apagar cámara'
  startButton.disabled = busy || !consent.checked || (webcam && cameraPhase !== 'ready')
  stopButton.disabled = !activeRun || closing
  sourceSelect.disabled = busy
  duration.disabled = busy
  consent.disabled = busy
}

function renderMetrics(counts, bytes, stored = counts.confirmed ?? 0) {
  for (const [key, element] of metrics) element.textContent = number.format(key === 'confirmed' ? stored : counts[key] ?? 0)
  spaceUsed.textContent = bytes < 1024 ? `${number.format(bytes)} B` :
    bytes < 1024 ** 2 ? `${number.format(bytes / 1024)} KiB` : `${number.format(bytes / 1024 ** 2)} MiB`
  spaceUsed.title = `${number.format(bytes)} bytes`
}

function releaseCamera() {
  previewGeneration += 1
  if (cameraStream) {
    cameraStream.getTracks().forEach((track) => track.stop())
    if (preview.srcObject === cameraStream) preview.srcObject = null
    cameraStream = undefined
  }
  cameraPhase = 'off'
  if (sourceSelect.value === 'webcam') previewStatus.textContent = 'Cámara apagada.'
  syncControls()
}

function interrupt(reason) {
  if (closing || (!busy && cameraPhase === 'off')) return
  if (cameraPhase !== 'off') releaseCamera()
  if (busy) {
    stopReason = reason
    if (activeRun) void activeRun.stop(reason).catch(() => {})
  }
  status.textContent = interruptions[reason]
}

async function activateCamera() {
  if (sourceSelect.value !== 'webcam' || !consent.checked || busy || cameraPhase !== 'off') return
  if (!navigator.mediaDevices?.getUserMedia) {
    status.textContent = 'El navegador no permite acceder a la cámara en esta página.'
    return
  }
  const attempt = ++previewGeneration
  cameraPhase = 'requesting'
  previewStatus.textContent = 'Esperando permiso de la cámara…'
  status.textContent = 'En espera.'
  syncControls()
  try {
    const media = await navigator.mediaDevices.getUserMedia({
      audio: false, video: { width: { ideal: 640 }, height: { ideal: 480 } },
    })
    if (attempt !== previewGeneration) {
      media.getTracks().forEach((track) => track.stop())
      return
    }
    cameraStream = media
    const tracks = media.getVideoTracks()
    if (!tracks.some((track) => track.readyState === 'live')) throw new Error('No hay una pista de video disponible.')
    for (const track of tracks) track.addEventListener('ended', () => {
      if (attempt === previewGeneration) interrupt('camera_disconnected')
    }, { once: true })
    preview.srcObject = media
    await preview.play()
    if (attempt !== previewGeneration) return
    cameraPhase = 'ready'
    previewStatus.textContent = 'Vista previa de la cámara activa.'
    syncControls()
  } catch (error) {
    if (attempt !== previewGeneration) return
    releaseCamera()
    status.textContent = error.name === 'NotAllowedError' || error.name === 'SecurityError'
      ? 'El permiso de cámara fue rechazado. Puedes habilitarlo en el navegador y volver a intentarlo.'
      : 'No se pudo abrir la cámara. Comprueba que esté conectada y disponible.'
  }
}

function countDetails({ skipped, errors }) {
  return `${skipped} ${skipped === 1 ? 'omisión' : 'omisiones'} y ${errors} ${errors === 1 ? 'error' : 'errores'}.`
}

async function runDiagnostic(limit) {
  const source = sourceSelect.value
  if (busy || ![60, 300, 600].includes(limit) || !consent.checked || (source === 'webcam' && cameraPhase !== 'ready')) {
    throw new Error('Confirma la prueba, activa la cámara si corresponde y elige una duración válida.')
  }
  busy = true
  closing = false
  stopReason = undefined
  status.textContent = 'Abriendo sesión…'
  renderMetrics({}, 0)
  syncControls()
  let stopSource = releaseCamera
  try {
    if (source === 'synthetic') {
      const stopSynthetic = syntheticVideo(preview)
      stopSource = () => { stopSynthetic(); previewStatus.textContent = 'Video sintético detenido.' }
      await preview.play()
      previewStatus.textContent = 'Vista previa sintética a 30 FPS.'
    }
    activeRun = await startDeferredCapture(preview, { limit, source, consent: consent.checked,
      onStop: () => { closing = true; stopSource(); syncControls() },
      onUpdate: (counts, bytes) => {
        renderMetrics(counts, bytes)
        status.textContent = `${counts.confirmed} guardados de ${counts.opportunities} oportunidades. ${countDetails(counts)}`
      },
    })
    if (stopReason) void activeRun.stop(stopReason).catch(() => {})
    else status.textContent = 'Captura iniciada.'
    syncControls()
    const report = await activeRun.done
    renderMetrics(report.counts, report.session.bytes_total, report.session.stored)
    const summary = `Sesión ${report.session.session_id} terminada. ${report.session.stored} PNG guardados. ${countDetails(report.counts)}`
    status.textContent = stopReason ? `${interruptions[stopReason]} ${summary}` : summary
    return report
  } finally {
    stopSource()
    if (source === 'webcam') consent.checked = false
    busy = false
    closing = false
    activeRun = null
    syncControls()
  }
}

sourceSelect.addEventListener('change', () => {
  releaseCamera()
  consent.checked = false
  const webcam = sourceSelect.value === 'webcam'
  consentText.textContent = webcam
    ? 'Autorizo el uso de mi cámara y el almacenamiento local de imágenes faciales para esta prueba técnica personal.'
    : 'Confirmo el almacenamiento local de imágenes sintéticas.'
  previewStatus.textContent = webcam ? 'Cámara apagada.' : 'Video sintético detenido.'
  status.textContent = 'En espera.'
  renderMetrics({}, 0)
  syncControls()
})
consent.addEventListener('change', () => {
  if (!consent.checked && cameraPhase !== 'off') releaseCamera()
  syncControls()
})
activateButton.addEventListener('click', activateCamera)
deactivateButton.addEventListener('click', releaseCamera)
startButton.addEventListener('click', () => {
  window.deferredDiagnostic = runDiagnostic(Number(duration.value) * 60).catch((error) => {
    status.textContent = error.message
    return { error: error.message }
  })
})
stopButton.addEventListener('click', () => { if (activeRun) void activeRun.stop().catch(() => {}) })
window.addEventListener('pagehide', () => interrupt('page_closed'))
document.addEventListener('visibilitychange', () => {
  if (document.hidden && sourceSelect.value === 'webcam') interrupt('page_hidden')
})
