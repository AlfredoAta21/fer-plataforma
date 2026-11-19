export const sampleIntervalMs = 2000
export const consentVersion = 'piloto-2026-11-16-r2'

export type StudySession = { id: number; started_at: string; ended_at: string | null }
export type FrameResult = {
  frame_id: string
  session_id: number
  sha256: string
  status: 'processing' | 'complete' | 'error' | 'dropped_busy'
  predictions: {
    tool: string
    status: 'pending' | 'ok' | 'no_face' | 'multiple_faces' | 'error'
    face_count: number | null
    inference_ms: number | null
    error_detail: string | null
  }[]
}
export type WorkerReadiness = {
  tool: string
  status: 'ready' | 'error'
  setup_ms: number | null
  detail: string | null
}

async function request<T>(path: string, options: RequestInit): Promise<T> {
  const response = await fetch(`/api/sessions${path}`, options)
  if (response.ok) return response.json()
  const data = await response.json().catch(() => null)
  throw new Error(typeof data?.detail === 'string' ? data.detail : `La solicitud no se completó (${response.status}).`)
}

export function registerSession(code: string) {
  return request<StudySession>('', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code, consent: true, consent_version: consentVersion }),
  })
}

export function prepareWorkers(sessionId: number) {
  return request<WorkerReadiness[]>(`/${sessionId}/prepare`, {
    method: 'POST', signal: AbortSignal.timeout(55_000),
  })
}

export function finishSession(sessionId: number, skipped: number, unconfirmed: number) {
  return request<StudySession>(`/${sessionId}/finish`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ skipped_samples: skipped, unconfirmed_samples: unconfirmed }),
  })
}

export async function captureFrame(sessionId: number, video: HTMLVideoElement, canvas: HTMLCanvasElement) {
  const started = performance.now()
  const frameId = crypto.randomUUID()
  const capturedAt = new Date().toISOString()
  const scale = Math.min(1, 640 / video.videoWidth, 480 / video.videoHeight)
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
  }
  const endpoint = `/${sessionId}/frames/${frameId}`
  // The canvas has already handed ownership of the immutable PNG to the request.
  canvas.width = canvas.height = 1
  let result: FrameResult
  try {
    result = await request<FrameResult>(endpoint, { method: 'PUT', headers, body: blob, signal: AbortSignal.timeout(60_000) })
  } catch (error) {
    result = await request<FrameResult>(endpoint, { method: 'GET', signal: AbortSignal.timeout(4000) }).catch(() => { throw error })
  }
  if (result.session_id !== sessionId || result.frame_id !== frameId || result.sha256 !== sha) {
    throw new Error('El servidor no confirmó la identidad del fotograma.')
  }
  return result
}
