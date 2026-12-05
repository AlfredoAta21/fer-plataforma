import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { BackButton, Notice, PageTop } from './StudyLayout'
import { playbackApi, StimulusRecorder } from './stimulusPlayback'

type Phase = 'loading' | 'ready' | 'permission' | 'camera' | 'playing' | 'paused' | 'buffering'
  | 'closing' | 'retry' | 'finished' | 'interrupted' | 'recover' | 'unavailable'
type Reason = NonNullable<Parameters<StimulusRecorder['finish']>[1]>

export default function StimulusScreen({ sessionId, registrationId, onBack, onHome }: {
  sessionId: number; registrationId: string; onBack: () => void; onHome: () => void
}) {
  const api = useMemo(() => playbackApi(sessionId, registrationId), [sessionId, registrationId])
  const video = useRef<HTMLVideoElement>(null)
  const camera = useRef<HTMLVideoElement>(null)
  const recorder = useRef<StimulusRecorder | null>(null)
  const stream = useRef<MediaStream | null>(null)
  const permission = useRef(0)
  const mounted = useRef(false)
  const closing = useRef(false)
  const finishIntent = useRef<{ completed: boolean; reason?: Reason } | undefined>(undefined)
  const [phase, setPhase] = useState<Phase>('loading')
  const [videoId, setVideoId] = useState('')
  const [consent, setConsent] = useState(false)
  const [error, setError] = useState('')
  const [progress, setProgress] = useState(0)

  const releaseCamera = useCallback(() => {
    permission.current++
    stream.current?.getTracks().forEach(track => track.stop())
    stream.current = null
    if (camera.current) camera.current.srcObject = null
  }, [])

  const close = useCallback(async (completed: boolean, reason?: Reason) => {
    if (closing.current) return
    closing.current = true
    finishIntent.current ??= { completed, reason }
    const intent = finishIntent.current
    recorder.current?.suspend()
    video.current?.pause()
    releaseCamera()
    if (mounted.current) {
      setPhase('closing')
      setError('')
    }
    try {
      const status = await recorder.current?.finish(intent.completed, intent.reason) ?? 'ready'
      if (mounted.current) setPhase(status === 'finished' ? 'finished' : 'interrupted')
    } catch {
      if (mounted.current) {
        setError('No se pudo confirmar el cierre. Intenta confirmar de nuevo.')
        setPhase('retry')
      }
    } finally {
      closing.current = false
    }
  }, [releaseCamera])

  useEffect(() => {
    let cancelled = false
    mounted.current = true
    api.status().then(({ status, video_id }) => {
      if (cancelled) return
      if (status === 'ready') setVideoId(video_id)
      setPhase(status === 'open' ? 'recover' : status === 'closed' ? 'interrupted' : status)
    }).catch(() => { if (!cancelled) setPhase('unavailable') })
    function interrupt(reason: Reason) {
      if (recorder.current) void close(false, reason)
      else {
        releaseCamera()
        if (mounted.current) setPhase(current => current === 'permission' || current === 'camera' ? 'ready' : current)
      }
    }
    function hide() { if (document.hidden) interrupt('page_hidden') }
    function leave() { interrupt('page_closed') }
    document.addEventListener('visibilitychange', hide)
    window.addEventListener('pagehide', leave)
    return () => {
      cancelled = true
      mounted.current = false
      document.removeEventListener('visibilitychange', hide)
      window.removeEventListener('pagehide', leave)
      leave()
    }
  }, [api, close, releaseCamera])

  async function authorizeCamera() {
    if (!consent || phase !== 'ready' || !camera.current) return
    const attempt = ++permission.current
    const preview = camera.current
    setPhase('permission')
    setError('')
    try {
      const media = await navigator.mediaDevices.getUserMedia({
        audio: false, video: { width: { ideal: 640 }, height: { ideal: 480 } },
      })
      if (attempt !== permission.current) {
        media.getTracks().forEach(track => track.stop())
        return
      }
      stream.current = media
      for (const track of media.getVideoTracks()) track.addEventListener('ended', () => {
        if (attempt !== permission.current) return
        if (recorder.current) void close(false, 'camera_disconnected')
        else {
          releaseCamera()
          setPhase('ready')
          setError('La cámara se desconectó.')
        }
      }, { once: true })
      preview.srcObject = media
      await preview.play()
      if (attempt === permission.current) setPhase('camera')
    } catch (failure) {
      if (attempt !== permission.current) return
      releaseCamera()
      setPhase('ready')
      setError(failure instanceof DOMException && failure.name === 'NotAllowedError'
        ? 'El permiso de cámara fue rechazado.' : 'No se pudo activar la cámara.')
    }
  }

  function play() {
    if (!video.current || !camera.current || !stream.current?.active || !consent || closing.current) return
    setError('')
    void video.current.play().catch(() => {
      if (recorder.current) void close(false, 'playback_interrupted')
      else setError('No se pudo reproducir el video. Intenta de nuevo.')
    })
  }

  function playing() {
    if (!video.current || !camera.current || !stream.current?.active || closing.current || finishIntent.current) return
    recorder.current ??= new StimulusRecorder(video.current, camera.current, api, videoId,
      () => { void close(false, 'playback_interrupted') })
    recorder.current.playing()
    setPhase('playing')
  }

  function preventSeek() {
    const player = video.current
    if (!player) return
    const allowed = recorder.current?.lastTime ?? 0
    if (Math.abs(player.currentTime - allowed) > 0.05) player.currentTime = allowed
  }

  async function recover() {
    setPhase('closing')
    try {
      const { status } = await api.finish(false, null)
      setPhase(status === 'finished' ? 'finished' : 'interrupted')
    } catch {
      setError('No se pudo confirmar el cierre de la presentación.')
      setPhase('recover')
    }
  }

  const done = phase === 'finished' || phase === 'interrupted'
  const watch = videoId && !done
  return (
    <>
      <PageTop stage={5} />
      <h1>Observa el siguiente video</h1>
      {!done && <p className="subtitle">Mira el video con el sonido activado y mantén el rostro visible.</p>}
      {watch && <section className="card stimulus-card" aria-label="Reproductor del estímulo">
        <video ref={video} className="stimulus-video" src={api.media(videoId)} playsInline preload="metadata"
          disablePictureInPicture disableRemotePlayback onContextMenu={event => event.preventDefault()}
          onPlaying={playing} onSeeking={preventSeek}
          onSeeked={() => { if (!video.current?.paused && !video.current?.seeking) recorder.current?.playing() }}
          onTimeUpdate={event => {
            const player = event.currentTarget
            if (Number.isFinite(player.duration) && player.duration > 0) setProgress(player.currentTime / player.duration)
          }}
          onPause={() => {
            recorder.current?.suspend()
            if (recorder.current && !closing.current && !video.current?.ended && !finishIntent.current) setPhase('paused')
          }}
          onWaiting={() => {
            recorder.current?.suspend()
            if (!closing.current && !video.current?.paused && !finishIntent.current) setPhase('buffering')
          }}
          onEnded={() => { void close(true) }}
          onError={() => {
            if (recorder.current) void close(false, 'playback_interrupted')
            else { releaseCamera(); setPhase('unavailable') }
          }} />
        <progress className="stimulus-progress" max={1} value={progress} aria-label="Progreso del video" />
        <video ref={camera} hidden muted playsInline aria-hidden="true" />
        {(phase === 'ready' || phase === 'permission') && <>
          <label className="consent-choice"><input type="checkbox" checked={consent} disabled={phase === 'permission'}
            onChange={event => setConsent(event.target.checked)} />
            <span>Autorizo que se guarden imágenes de mi rostro en este equipo durante la reproducción de esta prueba.</span>
          </label>
          <button type="button" className="btn btn-secondary" disabled={!consent || phase === 'permission'}
            onClick={() => void authorizeCamera()}>{phase === 'permission' ? 'Solicitando permiso…' : 'Autorizar cámara'}</button>
        </>}
        {(phase === 'camera' || phase === 'paused') && <button type="button" className="btn btn-primary"
          onClick={play}>{phase === 'paused' ? 'Reanudar video' : 'Reproducir video'}</button>}
        {(phase === 'playing' || phase === 'buffering') && <>
          <button type="button" className="btn btn-secondary" onClick={() => video.current?.pause()}>Pausar video</button>
          <button type="button" className="btn btn-text" onClick={() => void close(false, 'playback_interrupted')}>Terminar prueba</button>
        </>}
        {phase === 'buffering' && <p role="status">Esperando a que continúe el video…</p>}
      </section>}
      {phase === 'loading' && <p role="status">Cargando el video…</p>}
      {phase === 'unavailable' && <Notice>El video no está disponible. Informa al investigador.</Notice>}
      {phase === 'closing' && <p role="status">Confirmando el almacenamiento y el cierre…</p>}
      {phase === 'retry' && <button className="btn btn-primary" onClick={() => void close(false)}>Confirmar cierre</button>}
      {phase === 'recover' && <Notice>Hay una reproducción anterior sin cerrar.
        <button className="btn btn-secondary" onClick={() => void recover()}>Cerrar la reproducción anterior</button>
      </Notice>}
      {error && <p className="registration-error" role="alert">{error}</p>}
      {phase === 'finished' && <Notice>El video terminó y se confirmó el cierre del almacenamiento local.</Notice>}
      {phase === 'interrupted' && <Notice>La reproducción se interrumpió.</Notice>}
      <div className="actions">
        {(!recorder.current && (phase === 'ready' || phase === 'camera' || phase === 'permission' || phase === 'unavailable'))
          && <BackButton onClick={onBack} />}
        {done && <button className="btn btn-primary" onClick={onHome}>Volver al inicio</button>}
      </div>
    </>
  )
}
