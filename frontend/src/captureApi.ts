export const sampleIntervalMs = 2000
export type CaptureConfig = { intervalMs: number; width: number; height: number }
export const defaultCaptureConfig: CaptureConfig = { intervalMs: sampleIntervalMs, width: 640, height: 480 }
export const consentVersion = 'piloto-2026-11-16-r2'
export const participantConsentVersion = 'piloto-2026-11-28-r2'
export const genderOptions = ['Femenino', 'Masculino', 'No binario', 'Otro', 'Prefiero no responder'] as const
export type Gender = typeof genderOptions[number]

export type StudySession = { id: number; started_at: string; ended_at: string | null }
export type Registration = StudySession & { code: string; age: number | null; gender: Gender | null }
export type FrameResult = {
  frame_id: string
  session_id: number
  sha256: string
  captured_at: string
  width: number
  height: number
  capture_ms: number | null
  receive_ms: number | null
  persistence_ms: number | null
  roundtrip_ms?: number
  status: 'processing' | 'complete' | 'error' | 'dropped_busy'
  predictions: {
    tool: string
    status: 'pending' | 'ok' | 'no_face' | 'multiple_faces' | 'error'
    face_count: number | null
    inference_ms: number | null
    error_detail: string | null
    predicted_emotion: string | null
    original_scores: Record<string, number> | null
    regions: { box: [number, number, number, number]; crop: [number, number, number, number] | null; score: number }[] | null
    timings: Record<string, number> | null
  }[]
}
export type WorkerReadiness = {
  tool: string
  status: 'uninitialized' | 'loading' | 'ready' | 'processing' | 'error'
  setup_ms: number | null
  detail: string | null
  warmup_ms: number | null
}

export async function getWorkers() {
  const response = await fetch('/api/workers', { cache: 'no-store', signal: AbortSignal.timeout(4000) })
  if (!response.ok) throw new Error('No se pudo consultar el estado de las herramientas.')
  return await response.json() as WorkerReadiness[]
}

export class SessionRequestError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

async function request<T>(path: string, options: RequestInit): Promise<T> {
  const response = await fetch(`/api/sessions${path}`, options)
  if (response.ok) return response.json()
  const data = await response.json().catch(() => null)
  throw new SessionRequestError(typeof data?.detail === 'string' ? data.detail : `La solicitud no se completó (${response.status}).`, response.status)
}

export function registerSession(code: string) {
  return request<StudySession>('', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code, consent: true, consent_version: consentVersion }),
    signal: AbortSignal.timeout(12_000),
  })
}

export function registerParticipant(registrationId: string, age: number, gender: Gender | null) {
  return request<Registration>('/registration', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, cache: 'no-store', signal: AbortSignal.timeout(12_000),
    body: JSON.stringify({ age, gender, consent: true, consent_version: participantConsentVersion, registration_id: registrationId }),
  })
}

export async function getRegistration(registrationId: string): Promise<Registration | undefined> {
  try {
    return await request<Registration>('/registration', {
      headers: { 'X-Registration-Id': registrationId }, cache: 'no-store', signal: AbortSignal.timeout(5000),
    })
  } catch (error) {
    if (error instanceof SessionRequestError && error.status === 404) return undefined
    throw error
  }
}

export function prepareWorkers(sessionId: number) {
  return request<WorkerReadiness[]>(`/${sessionId}/prepare`, {
    method: 'POST', signal: AbortSignal.timeout(55_000),
  })
}

export function finishSession(sessionId: number, skipped: number, unconfirmed: number,
  counters?: { selected: number; sent: number; received: number; pairs: number }) {
  return request<StudySession>(`/${sessionId}/finish`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    signal: AbortSignal.timeout(12_000),
    body: JSON.stringify({ skipped_samples: skipped, unconfirmed_samples: unconfirmed,
      ...(counters && { selected_samples: counters.selected, sent_samples: counters.sent,
        received_samples: counters.received, complete_pairs: counters.pairs }) }),
  })
}

export async function captureFrame(sessionId: number, video: HTMLVideoElement, canvas: HTMLCanvasElement,
  options: { config: CaptureConfig; onSelected: (id: string) => void; onSent: (blob: Blob) => void } = {
    config: defaultCaptureConfig, onSelected: () => {}, onSent: () => {},
  }) {
  const started = performance.now()
  const frameId = crypto.randomUUID()
  const capturedAt = new Date().toISOString()
  options.onSelected(frameId)
  const scale = Math.min(1, options.config.width / video.videoWidth, options.config.height / video.videoHeight)
  canvas.width = Math.floor(video.videoWidth * scale)
  canvas.height = Math.floor(video.videoHeight * scale)
  const context = canvas.getContext('2d', { alpha: false })
  if (!context) throw new Error('El navegador no pudo preparar el fotograma.')
  context.drawImage(video, 0, 0, canvas.width, canvas.height)
  const blob = await new Promise<Blob>((resolve, reject) => {
    canvas.toBlob((image) => image ? resolve(image) : reject(new Error('La codificación PNG falló.')), 'image/png')
  })
  const digest = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer())
  const sha = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
  const headers = {
    'Content-Type': 'image/png', 'X-Frame-Sha256': sha, 'X-Captured-At': capturedAt,
    'X-Frame-Width': String(canvas.width), 'X-Frame-Height': String(canvas.height),
    'X-Capture-Ms': String(performance.now() - started),
    'X-Sample-Interval-Ms': String(options.config.intervalMs), 'X-Require-Ready': 'true',
  }
  const endpoint = `/${sessionId}/frames/${frameId}`
  // The canvas has already handed ownership of the immutable PNG to the request.
  canvas.width = canvas.height = 1
  let result: FrameResult
  try {
    options.onSent(blob)
    result = await request<FrameResult>(endpoint, { method: 'PUT', headers, body: blob, signal: AbortSignal.timeout(60_000) })
  } catch (error) {
    result = await request<FrameResult>(endpoint, { method: 'GET', signal: AbortSignal.timeout(4000) }).catch(() => { throw error })
  }
  if (result.session_id !== sessionId || result.frame_id !== frameId || result.sha256 !== sha) {
    throw new Error('El servidor no confirmó la identidad del fotograma.')
  }
  // A recovered receipt may still be processing. Wait for the terminal paired result.
  const deadline = performance.now() + 50_000
  while (result.status === 'processing' && performance.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 500))
    result = await request<FrameResult>(endpoint, { method: 'GET', signal: AbortSignal.timeout(4000) })
    if (result.frame_id !== frameId || result.sha256 !== sha || result.session_id !== sessionId) {
      throw new Error('El servidor no confirmó la identidad del fotograma.')
    }
  }
  return { ...result, roundtrip_ms: performance.now() - started }
}
