import { useCallback, useEffect, useRef, useState } from 'react'
import { captureFrame, sampleIntervalMs } from './captureApi'
import type { FrameResult } from './captureApi'

const initialCounts = { processed: 0, skipped: 0, dropped: 0, unconfirmed: 0 }

export function useCamera() {
  const [phase, setPhase] = useState<'off' | 'requesting' | 'on'>('off')
  const [error, setError] = useState('')
  const [sending, setSending] = useState(false)
  const [latest, setLatest] = useState<FrameResult>()
  const [counts, setCounts] = useState(initialCounts)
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

  async function start(sessionIdForCapture?: number) {
    if (phase !== 'off' || !video.current) return
    const attempt = ++generation.current
    const preview = video.current
    setError('')
    setPhase('requesting')
    try {
      const media = await navigator.mediaDevices.getUserMedia({
        audio: false, video: { width: { ideal: 640 }, height: { ideal: 480 } },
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
      if (sessionIdForCapture === undefined) return

      const canvas = document.createElement('canvas')
      interval.current = window.setInterval(() => {
        if (inFlight.current || preview.readyState < HTMLMediaElement.HAVE_CURRENT_DATA || !preview.videoWidth) {
          increment('skipped')
          return
        }
        setSending(true)
        setError('')
        inFlight.current = captureFrame(sessionIdForCapture, preview, canvas).then((result) => {
          setLatest(result)
          if (result.status === 'dropped_busy') increment('dropped')
          if (result.status === 'complete' || result.status === 'error') increment('processed')
        }).catch((failure) => {
          increment('unconfirmed')
          setError(failure instanceof Error ? failure.message : 'El envío del fotograma quedó sin confirmar.')
        }).finally(() => {
          canvas.width = canvas.height = 1
          inFlight.current = null
          setSending(false)
        })
      }, sampleIntervalMs)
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

  return { video, phase, error, sending, latest, counts, start, stop, finishCapture }
}
