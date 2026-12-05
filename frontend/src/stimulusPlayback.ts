const prefix = '/api/stimulus-playback'

export type PlaybackStatus = 'ready' | 'open' | 'finished' | 'interrupted' | 'closed'
type StopReason = 'camera_disconnected' | 'page_hidden' | 'page_closed' | 'playback_interrupted'
type Counts = {
  opportunities: number; selected: number; sent: number; confirmed: number; skipped: number; errors: number
  omissions: { sequence: number; reason: 'timer_delay' | 'busy' | 'no_video' }[]
  failures: { sequence: number; frame_id: string; error: string }[]
  stop_reason?: StopReason
}

export async function pilotAvailable() {
  const response = await fetch(prefix + '/availability', { signal: AbortSignal.timeout(3000) })
  return response.ok && (await response.json()).enabled === true
}

export function playbackApi(sessionId: number, registrationId: string) {
  async function request<T>(path: string, init?: RequestInit): Promise<T> {
    const headers = new Headers(init?.headers)
    headers.set('X-Registration-Id', registrationId)
    const response = await fetch(`${prefix}/sessions/${sessionId}${path}`, {
      ...init, headers, cache: 'no-store', signal: AbortSignal.timeout(7000),
    })
    if (!response.ok) throw new Error('No se pudo confirmar el registro local.')
    return response.json() as Promise<T>
  }
  function post<T>(path: string, body: object, keepalive = false) {
    return request<T>(path, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body), keepalive })
  }
  return {
    status: () => request<{ status: PlaybackStatus; video_id: string }>(''),
    media: (videoId: string) => prefix + '/media/' + videoId,
    start: (videoId: string, attemptId: string) => post<{ presentation_id: number }>('/start', {
      consent: true, video_id: videoId, attempt_id: attemptId,
    }),
    finish: (completed: boolean, counts: Counts | null, endedMs?: number) =>
      post<{ status: PlaybackStatus }>('/finish', { completed, counts, ended_ms: endedMs }, true),
    put: (id: string, png: Blob, headers: Record<string, string>) =>
      request<{ frame_id: string; sha256: string }>('/frames/' + id, { method: 'PUT', body: png, headers }),
  }
}

type PlaybackApi = ReturnType<typeof playbackApi>

async function retry<T>(operation: () => Promise<T>) {
  try { return await operation() } catch { return await operation() }
}

export class StimulusRecorder {
  lastTime = 0
  private callback?: number
  private start?: Promise<{ presentation_id: number }>
  private pending?: Promise<void>
  private closing?: Promise<PlaybackStatus>
  private stopped = false
  private endedMs?: number
  private attemptId = crypto.randomUUID()
  private counts: Counts = { opportunities: 0, selected: 0, sent: 0, confirmed: 0, skipped: 0,
    errors: 0, omissions: [], failures: [] }

  constructor(private video: HTMLVideoElement, private camera: HTMLVideoElement, private api: PlaybackApi,
    private videoId: string, private onFailure: () => void) {}

  playing() {
    if (this.stopped || this.callback !== undefined) return
    this.start ??= retry(() => this.api.start(this.videoId, this.attemptId))
    void this.start.catch(() => { if (!this.stopped) this.onFailure() })
    this.callback = this.video.requestVideoFrameCallback(this.onFrame)
  }

  suspend() {
    if (this.callback !== undefined) this.video.cancelVideoFrameCallback(this.callback)
    this.callback = undefined
  }

  private omit(sequence: number, reason: Counts['omissions'][number]['reason']) {
    this.counts.opportunities = sequence
    this.counts.skipped++
    this.counts.omissions.push({ sequence, reason })
  }

  private onFrame = () => {
    this.callback = undefined
    if (this.stopped || this.video.paused || this.video.ended || this.video.seeking) return
    this.callback = this.video.requestVideoFrameCallback(this.onFrame)
    if (this.video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) return
    this.lastTime = this.video.currentTime
    const sequence = Math.floor(this.lastTime)
    if (sequence <= this.counts.opportunities) return
    while (this.counts.opportunities + 1 < sequence) this.omit(this.counts.opportunities + 1, 'timer_delay')
    if (this.pending || this.camera.readyState < HTMLMediaElement.HAVE_CURRENT_DATA || !this.camera.videoWidth) {
      this.omit(sequence, this.pending ? 'busy' : 'no_video')
      return
    }
    this.counts.opportunities = sequence
    this.counts.selected++
    this.pending = this.save(sequence, this.lastTime * 1000).finally(() => { this.pending = undefined })
  }

  private async save(sequence: number, mediaMs: number) {
    const id = crypto.randomUUID()
    const capturedAt = new Date().toISOString()
    const canvas = document.createElement('canvas')
    const scale = Math.min(1, 640 / this.camera.videoWidth, 480 / this.camera.videoHeight)
    const width = Math.max(1, Math.floor(this.camera.videoWidth * scale))
    const height = Math.max(1, Math.floor(this.camera.videoHeight * scale))
    canvas.width = width
    canvas.height = height
    try {
      const context = canvas.getContext('2d', { alpha: false })
      if (!context) throw new Error('No se pudo obtener el fotograma.')
      context.drawImage(this.camera, 0, 0, width, height)
      const png = await new Promise<Blob>((resolve, reject) => {
        canvas.toBlob((blob) => blob ? resolve(blob) : reject(new Error('No se pudo codificar el PNG.')), 'image/png')
      })
      const digest = await crypto.subtle.digest('SHA-256', await png.arrayBuffer())
      const sha = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('')
      const presentation = await this.start
      if (!presentation) throw new Error('No se abrió la presentación.')
      const headers = { 'Content-Type': 'image/png', 'X-Frame-SHA256': sha, 'X-Captured-At': capturedAt,
        'X-Frame-Width': String(width), 'X-Frame-Height': String(height), 'X-Sequence': String(sequence),
        'X-Presentation-Id': String(presentation.presentation_id), 'X-Stimulus-Ms': String(mediaMs) }
      this.counts.sent++
      const receipt = await retry(() => this.api.put(id, png, headers))
      if (receipt.frame_id !== id || receipt.sha256 !== sha) throw new Error('La confirmación no coincide.')
      this.counts.confirmed++
    } catch (error) {
      this.counts.errors++
      this.counts.failures.push({ sequence, frame_id: id, error: error instanceof Error ? error.message : 'Falló el registro.' })
      if (!this.stopped) this.onFailure()
    } finally {
      canvas.width = canvas.height = 1
    }
  }

  finish(completed: boolean, reason?: StopReason) {
    if (this.closing) return this.closing
    this.stopped = true
    this.suspend()
    if (reason) this.counts.stop_reason = reason
    if (completed) {
      this.endedMs = this.video.currentTime * 1000
      const lastOpportunity = Math.floor(this.endedMs / 1000)
      while (this.counts.opportunities < lastOpportunity) this.omit(this.counts.opportunities + 1, 'timer_delay')
    }
    this.closing = this.commitFinish(completed).catch((error: unknown) => {
      this.closing = undefined
      throw error
    })
    return this.closing
  }

  private async commitFinish(completed: boolean) {
    if (!this.start) return 'ready'
    await this.pending
    try { await this.start } catch {
      const { status } = await this.api.status()
      return status === 'open' ? (await this.api.finish(false, null)).status : status
    }
    const result = await retry(() => this.api.finish(completed && !this.counts.errors, this.counts, this.endedMs))
    return result.status
  }
}
