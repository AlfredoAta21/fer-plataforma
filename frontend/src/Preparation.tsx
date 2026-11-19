import { useEffect, useState } from 'react'
import { prepareWorkers } from './captureApi'
import type { WorkerReadiness } from './captureApi'
import type { useCamera } from './useCamera'

export function CameraCard({
  camera, onStart, activeLabel, startLabel, stopLabel, disabled,
}: {
  camera: ReturnType<typeof useCamera>
  onStart: () => void
  activeLabel: string
  startLabel: string
  stopLabel: string
  disabled?: boolean
}) {
  const active = camera.phase === 'on'
  const requesting = camera.phase === 'requesting'
  const status = requesting ? 'Solicitando permiso…' : active ? activeLabel : camera.error ? 'Error de cámara' : 'Cámara apagada'

  return (
    <section className="card preparation-camera" aria-labelledby="preparation-camera-title">
      <div className="preparation-camera-heading"><h2 id="preparation-camera-title">Verificación de cámara</h2><span>LOCAL</span></div>
      <div className={`preparation-preview ${requesting ? 'is-checking' : ''}`} aria-busy={requesting}>
        <video ref={camera.video} autoPlay playsInline muted aria-label="Vista previa de la cámara" hidden={!active} />
        {!active && (
          <>
            <svg viewBox="0 0 32 32" aria-hidden="true"><path d="m11 8 2-3h6l2 3h5a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V10a2 2 0 0 1 2-2h5Z" /><circle cx="16" cy="16" r="5" /></svg>
            <p>Vista previa de la cámara</p><span>{requesting ? 'Autoriza el acceso en tu navegador.' : 'El dispositivo está apagado.'}</span>
          </>
        )}
      </div>
      <div className={`preparation-camera-status ${active ? 'is-ready' : camera.error ? 'has-error' : ''}`} role="status">
        <span className="preparation-status-dot" aria-hidden="true" />{status}
      </div>
      <p className="preparation-camera-help">El navegador solicitará permiso después de pulsar el botón. Se usa video sin audio.</p>
      {camera.error && <p className="registration-error" role="alert">{camera.error}</p>}
      <button className="btn btn-primary preparation-verify" type="button" disabled={disabled}
        onClick={camera.phase === 'off' ? onStart : camera.stop}>
        {camera.phase === 'off' ? startLabel : stopLabel}
      </button>
    </section>
  )
}

export function PreparationChecks({ sessionId, detailed = false }: { sessionId: number; detailed?: boolean }) {
  const [connection, setConnection] = useState<'checking' | 'online' | 'offline'>('checking')
  const [attempt, setAttempt] = useState(0)
  const [preparing, setPreparing] = useState(false)
  const [workers, setWorkers] = useState<WorkerReadiness[]>([])
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    async function check() {
      try {
        const response = await fetch('/api/health', { cache: 'no-store',
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(4000)]) })
        if (!response.ok) throw new Error('El backend no respondió.')
        const health = await response.json()
        if (health.status !== 'ok' || health.database !== 'ok') throw new Error('SQLite no está disponible.')
        if (!controller.signal.aborted) setConnection('online')
      } catch {
        if (!controller.signal.aborted) setConnection('offline')
      }
    }
    void check()
    return () => controller.abort()
  }, [attempt])

  async function prepare() {
    setPreparing(true)
    setError('')
    setWorkers([])
    try {
      setWorkers(await prepareWorkers(sessionId))
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'La preparación no se pudo completar.')
    } finally {
      setPreparing(false)
    }
  }

  return (
    <section className="preparation-checks" aria-labelledby="preparation-checks-title">
      <h2 id="preparation-checks-title" className="section-label">Conexión y herramientas</h2>
      <p role="status">{connection === 'online' ? 'Sistema conectado' : connection === 'offline' ? 'Sistema no disponible' : 'Comprobando conexión…'}</p>
      <ul className="worker-readiness" aria-label="Preparación de herramientas" aria-live="polite">
        {['Py-Feat', 'EmotiEffLib'].map((name) => {
          const worker = workers.find((item) => item.tool === name)
          const label = preparing ? 'Preparando…' : worker?.status === 'ready' ? 'Listo' : worker?.status === 'error' ? 'Error' : 'Sin preparar'
          return <li key={name}><strong>{name}</strong> <span>{label}</span>{detailed && worker?.detail && <p>{worker.detail}</p>}</li>
        })}
      </ul>
      {error && <p className="registration-error" role="alert">{error}</p>}
      {workers.some((worker) => worker.status === 'error') &&
        <p className="registration-error" role="alert">Una herramienta no pudo prepararse. Informa al investigador.</p>}
      <div className="inline-controls">
        <button className="btn btn-secondary" type="button" disabled={connection !== 'online' || preparing}
          onClick={prepare}>{preparing ? 'Preparando herramientas…' : 'Preparar herramientas'}</button>
        <button className="btn btn-text" type="button" disabled={connection === 'checking'} onClick={() => {
          setConnection('checking')
          setAttempt((current) => current + 1)
        }}>Comprobar conexión</button>
      </div>
    </section>
  )
}
