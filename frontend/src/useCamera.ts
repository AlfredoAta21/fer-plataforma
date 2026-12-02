import { useCallback, useEffect, useRef, useState } from 'react'
import { captureFrame, defaultCaptureConfig } from './captureApi'
import type { CaptureConfig, FrameResult } from './captureApi'

const initialCounts = { processed: 0, selected: 0, sent: 0, received: 0, pairs: 0, errors: 0,
  skipped: 0, dropped: 0, unconfirmed: 0 }

export function useCamera() {
  const [phase, setPhase] = useState<'off' | 'requesting' | 'on'>('off')
  const [error, setError] = useState('')
  const [sending, setSending] = useState(false)
  const [latest, setLatest] = useState<FrameResult>()
  const [counts, setCounts] = useState(initialCounts)
  const [lastSelected, setLastSelected] = useState('')
  const [resolution, setResolution] = useState({ width: 0, height: 0 })
  const [snapshot, setSnapshot] = useState<{ url: string; frameId: string }>()
  const [failures, setFailures] = useState<{ frameId: string; detail: string }[]>([])
  const snapshotUrl = useRef<string | undefined>(undefined)
  const video = useRef<HTMLVideoElement>(null)
  const stream = useRef<MediaStream | null>(null)
  const interval = useRef<number | undefined>(undefined)
  const inFlight = useRef<Promise<void> | null>(null)
  const generation = useRef(0)
  const totals = useRef(initialCounts)

  function increment(key: keyof typeof initialCounts) {
    totals.current = { ...totals.current, [key]: totals.current[key] + 1 }
    setCounts(totals.current)
  }

  const stop = useCallback(() => {
    generation.current += 1
    window.clearInterval(interval.current)
    stream.current?.getTracks().forEach((track) => track.stop())
    stream.current = null
    if (video.current) video.current.srcObject = null
    if (snapshotUrl.current) URL.revokeObjectURL(snapshotUrl.current)
    snapshotUrl.current = undefined
    setSnapshot(undefined)
    setPhase('off')
  }, [])

  useEffect(() => {
    function hide() {
      if (document.hidden) stop()
    }
    window.addEventListener('pagehide', stop)
    document.addEventListener('visibilitychange', hide)
    return () => {
      window.removeEventListener('pagehide', stop)
      document.removeEventListener('visibilitychange', hide)
      stop()
    }
  }, [stop])

  async function start(sessionIdForCapture?: number, config: CaptureConfig = defaultCaptureConfig) {
    if (phase !== 'off' || !video.current || inFlight.current) return
    if (config.width > 640 || config.height > 480 || config.width < 1 || config.height < 1 || config.intervalMs < 500) {
      setError('La configuración de captura está fuera de los límites del piloto.')
      return
    }
    const attempt = ++generation.current
    const preview = video.current
    setError('')
    setPhase('requesting')
    try {
      const media = await navigator.mediaDevices.getUserMedia({
        audio: false, video: { width: { ideal: config.width }, height: { ideal: config.height } },
      })
      if (attempt !== generation.current) {
        media.getTracks().forEach((track) => track.stop())
        return
      }
      stream.current = media
      for (const track of media.getVideoTracks()) {
        track.addEventListener('ended', () => {
          if (attempt !== generation.current) return
          stop()
          setError('La cámara se desconectó.')
        }, { once: true })
      }
      preview.srcObject = media
      await preview.play()
      if (attempt !== generation.current) return
      setPhase('on')
      const scale = Math.min(1, config.width / preview.videoWidth, config.height / preview.videoHeight)
      setResolution({ width: Math.floor(preview.videoWidth * scale), height: Math.floor(preview.videoHeight * scale) })
      if (sessionIdForCapture === undefined) return

      const canvas = document.createElement('canvas')
      interval.current = window.setInterval(() => {
        if (inFlight.current || preview.readyState < HTMLMediaElement.HAVE_CURRENT_DATA || !preview.videoWidth) {
          increment('skipped')
          return
        }
        setSending(true)
        setError('')
        let sentImage: Blob | undefined
        let selectedId = ''
        inFlight.current = captureFrame(sessionIdForCapture, preview, canvas, {
          config, onSelected: (id) => { selectedId = id; increment('selected'); setLastSelected(id) },
          onSent: (blob) => { increment('sent'); sentImage = blob },
        }).then((result) => {
          setLatest(result)
          setResolution({ width: result.width, height: result.height })
          increment('received')
          if (result.status === 'dropped_busy') increment('dropped')
          if (result.status === 'complete' || result.status === 'error') increment('processed')
          if (result.status === 'complete' && result.predictions.length === 2) increment('pairs')
          if (result.status === 'error') {
            increment('errors')
            stop()
            setError('La captura se detuvo por un error de procesamiento. Revisa y prepara las herramientas.')
          }
          if (result.status === 'processing') {
            stop()
            setError('El fotograma fue recibido, pero su procesamiento sigue pendiente. Consulta su registro antes de continuar.')
          }
          for (const prediction of result.predictions) {
            if (prediction.error_detail) setFailures((previous) => [...previous.slice(-19),
              { frameId: result.frame_id, detail: `${prediction.tool}: ${prediction.error_detail}` }])
          }
          if (sentImage && attempt === generation.current) {
            if (snapshotUrl.current) URL.revokeObjectURL(snapshotUrl.current)
            snapshotUrl.current = URL.createObjectURL(sentImage)
            setSnapshot({ url: snapshotUrl.current, frameId: result.frame_id })
          }
        }).catch((failure) => {
          increment('unconfirmed')
          const detail = failure instanceof Error ? failure.message : 'El envío del fotograma quedó sin confirmar.'
          setError(detail)
          setFailures((previous) => [...previous.slice(-19), { frameId: selectedId, detail }])
        }).finally(() => {
          canvas.width = canvas.height = 1
          inFlight.current = null
          setSending(false)
        })
      }, config.intervalMs)
    } catch (failure) {
      if (attempt !== generation.current) return
      stop()
      const denied = failure instanceof DOMException && failure.name === 'NotAllowedError'
      setError(denied ? 'El permiso de cámara fue denegado.' : 'No se pudo abrir la cámara. Verifica que esté disponible.')
    }
  }

  async function finishCapture() {
    stop()
    await inFlight.current
    return totals.current
  }

  return { video, phase, error, sending, latest, counts, lastSelected, resolution, snapshot, failures, start, stop, finishCapture }
}
