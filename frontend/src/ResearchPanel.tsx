import { useState } from 'react'
import type { FormEvent } from 'react'
import { defaultCaptureConfig, finishSession, getWorkers, registerSession } from './captureApi'
import type { FrameResult, StudySession } from './captureApi'
import { codeHelp, codePattern, consentLabel } from './ParticipantFlow'
import { CameraCard, PreparationChecks } from './Preparation'
import { Notice } from './StudyLayout'
import { useCamera } from './useCamera'
import { DetectionSnapshot } from './DetectionSnapshot'

const statusText = {
  pending: 'Pendiente', ok: 'Procesado', no_face: 'Sin rostro', multiple_faces: 'Varios rostros', error: 'Error',
}
const frameStatus = {
  processing: 'Recepción confirmada. Procesamiento en curso.',
  complete: 'Procesamiento registrado',
  error: 'Procesamiento registrado con error',
  dropped_busy: 'Omitido para las dos herramientas',
}

function LastFrame({ frame }: { frame: FrameResult }) {
  function ms(value: number | null | undefined) { return value == null ? '—' : `${value.toFixed(1)} ms` }
  return (
    <div className="last-frame">
      <dl className="frame-identity"><dt>Último frame_id</dt><dd><code>{frame.frame_id}</code></dd></dl>
      <p className="registration-help">Capturado {frame.captured_at} · {frame.width} × {frame.height}</p>
      <details><summary>Integridad del fotograma</summary><code className="frame-hash">{frame.sha256}</code></details>
      {frame.predictions.length > 0 && (
        <ul className="inference-results" aria-label="Resultados de ambos workers">
          {frame.predictions.map((item) => (
            <li key={item.tool}>
              <strong>{item.tool}</strong><span>{statusText[item.status]}</span>
              <dl>
                <div><dt>Rostros</dt><dd>{item.face_count ?? '—'}</dd></div>
                <div><dt>Detección</dt><dd>{ms(item.timings?.detection_ms)}</dd></div>
                <div><dt>Clasificación</dt><dd>{ms(item.timings?.classification_ms)}</dd></div>
                <div><dt>Total de inferencia</dt><dd>{ms(item.inference_ms)}</dd></div>
              </dl>
              {item.predicted_emotion && <p className="original-prediction">Etiqueta original <strong>{item.predicted_emotion}</strong></p>}
              {item.original_scores && <details><summary>Puntuaciones originales</summary>
                <dl>{Object.entries(item.original_scores).map(([name, score]) =>
                  <div key={name}><dt>{name}</dt><dd>{String(score)}</dd></div>)}</dl>
              </details>}
              {item.regions && item.regions.length > 0 && <details><summary>Regiones en píxeles</summary>
                {item.regions.map((region, index) => <p className="region-coordinates" key={index}>
                  Caja {region.box.map((value) => value.toFixed(1)).join(', ')}
                  {region.crop && <> · Recorte {region.crop.map((value) => value.toFixed(1)).join(', ')}</>}
                </p>)}
              </details>}
              {item.error_detail && <p className="registration-error">{item.error_detail}</p>}
            </li>
          ))}
        </ul>
      )}
      <p className="registration-help">Captura {ms(frame.capture_ms)} · Recepción {ms(frame.receive_ms)} · Persistencia {ms(frame.persistence_ms)}</p>
      <p className="registration-help">Tiempo total de captura y solicitud {ms(frame.roundtrip_ms)}</p>
    </div>
  )
}

export default function ResearchPanel() {
  const [consent, setConsent] = useState(false)
  const [code, setCode] = useState('')
  const [study, setStudy] = useState<StudySession>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [ready, setReady] = useState(false)
  const [config, setConfig] = useState({ ...defaultCaptureConfig })
  const camera = useCamera()

  async function start() {
    setError('')
    try {
      const current = await getWorkers()
      if (current.length !== 2 || current.some((worker) => worker.status !== 'ready')) {
        setReady(false)
        throw new Error('Prepara y calienta las dos herramientas antes de iniciar la captura.')
      }
      await camera.start(study?.id, config)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'No se pudo comprobar la preparación.')
    }
  }

  async function register(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!consent || busy) return
    if (!codePattern.test(code.trim())) { setError(codeHelp); return }
    setBusy(true)
    setError('')
    try {
      setStudy(await registerSession(code.trim().toUpperCase()))
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'No se pudo registrar la sesión técnica.')
    } finally {
      setBusy(false)
    }
  }

  async function close() {
    if (!study || busy || study.ended_at) return
    setBusy(true)
    setError('')
    try {
      const counts = await camera.finishCapture()
      setStudy(await finishSession(study.id, counts.skipped, counts.unconfirmed, counts))
    } catch {
      setError('No se pudo registrar el cierre. Vuelve a intentarlo con la cámara apagada.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <div className="page-top"><p className="eyebrow">INVESTIGACIÓN</p><span className="step-counter">ACTIVIDADES 2.8 Y 2.9</span></div>
      <h1>Panel técnico de pruebas</h1>
      <p className="subtitle">Verifica la captura local y observa el procesamiento de Py-Feat y EmotiEffLib sobre la misma entrada.</p>
      {!study ? (
        <form className="card technician-registration" onSubmit={register} noValidate>
          <h2>Registrar una sesión técnica</h2>
          <p className="subtitle">El panel guarda el código, el consentimiento, los metadatos de los fotogramas y las predicciones. Las imágenes se procesan en memoria. Consentimiento provisional, pendiente de revisión metodológica.</p>
          <label className="consent-choice"><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} />
            <span>{consentLabel}</span></label>
          <label className="field">Código de participante<input type="text" value={code}
            onChange={(event) => { setCode(event.target.value); setError('') }} maxLength={32}
            autoComplete="off" required aria-describedby="technician-code-help" /></label>
          <p className="registration-help" id="technician-code-help">{codeHelp}</p>
          <button className="btn btn-primary" type="submit" disabled={!consent || busy}>{busy ? 'Registrando…' : 'Registrar sesión'}</button>
        </form>
      ) : (
        <>
          {study.ended_at && <Notice><strong>Sesión técnica cerrada.</strong> Los resultados permanecen visibles hasta salir del panel.</Notice>}
          <div className="preparation-layout">
            <section className="card technician-metrics" aria-labelledby="technician-metrics-title">
              <h2 id="technician-metrics-title">Captura y procesamiento</h2>
              <p className="registration-help">Sesión técnica {study.id}</p>
              <p role="status">{camera.sending ? 'Envío y procesamiento en curso…' : camera.latest ? frameStatus[camera.latest.status] : 'En espera de un fotograma.'}</p>
              <dl className="capture-counts" aria-label="Resumen de captura">
                <div><dt>Seleccionados</dt><dd>{camera.counts.selected}</dd></div>
                <div><dt>Enviados</dt><dd>{camera.counts.sent}</dd></div>
                <div><dt>Recibidos</dt><dd>{camera.counts.received}</dd></div>
                <div><dt>Pares completos</dt><dd>{camera.counts.pairs}</dd></div>
                <div><dt>Omitidos</dt><dd>{camera.counts.skipped + camera.counts.dropped}</dd></div>
                <div><dt>Sin confirmar</dt><dd>{camera.counts.unconfirmed}</dd></div>
                <div><dt>Pares con error</dt><dd>{camera.counts.errors}</dd></div>
              </dl>
              <fieldset className="capture-settings" disabled={camera.phase !== 'off' || camera.sending || busy || Boolean(study.ended_at)}>
                <legend>Configuración de esta prueba técnica</legend>
                <label className="field">Intervalo de muestreo
                  <select aria-label="Intervalo de muestreo" value={config.intervalMs} onChange={(event) => setConfig({ ...config, intervalMs: Number(event.target.value) })}>
                    {[500, 1000, 1500, 2000, 3000].map((value) => <option key={value} value={value}>{value / 1000} s</option>)}
                  </select>
                </label>
                <label className="field">Resolución máxima
                  <select aria-label="Resolución máxima" value={`${config.width}x${config.height}`} onChange={(event) => {
                    const [width, height] = event.target.value.split('x').map(Number)
                    setConfig({ ...config, width, height })
                  }}>
                    <option value="640x480">640 × 480</option><option value="480x360">480 × 360</option><option value="320x240">320 × 240</option>
                  </select>
                </label>
              </fieldset>
              <p className="registration-help">Intervalo {config.intervalMs / 1000} s · Captura {camera.resolution.width || '—'} × {camera.resolution.height || '—'} · La configuración se aplica a esta prueba.</p>
              {!camera.latest && camera.lastSelected && <p className="frame-identity">Último seleccionado <code>{camera.lastSelected}</code></p>}
              {camera.latest && <LastFrame frame={camera.latest} />}
              {camera.failures.length > 0 && <details className="capture-errors"><summary>Errores registrados en esta prueba</summary>
                <ul>{camera.failures.map((failure, index) => <li key={index}><code>{failure.frameId}</code> · {failure.detail}</li>)}</ul>
              </details>}
              {!study.ended_at && <PreparationChecks sessionId={study.id} detailed disabled={camera.phase !== 'off' || camera.sending} onReadyChange={setReady} />}
            </section>
            <div>
              <CameraCard camera={camera} onStart={() => void start()} activeLabel="Captura activa"
                startLabel="Iniciar captura" stopLabel="Detener captura"
                disabled={busy || Boolean(study.ended_at) || (camera.phase === 'off' && (!ready || camera.sending))} />
              {camera.latest && camera.snapshot?.frameId === camera.latest.frame_id &&
                <DetectionSnapshot frame={camera.latest} url={camera.snapshot.url} />}
            </div>
          </div>
          <div className="actions end-actions">
            {study.ended_at
              ? <a className="btn btn-secondary" href="/investigador">Nueva sesión técnica</a>
              : <button className="btn btn-primary" onClick={() => void close()} disabled={busy}>{busy ? 'Cerrando…' : 'Finalizar sesión'}</button>}
          </div>
        </>
      )}
      {error && <p className="registration-error" role="alert">{error}</p>}
    </>
  )
}
