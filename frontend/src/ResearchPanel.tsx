import { useState } from 'react'
import type { FormEvent } from 'react'
import { finishSession, registerSession, sampleIntervalMs } from './captureApi'
import type { FrameResult, StudySession } from './captureApi'
import { codeHelp, codePattern, consentLabel } from './ParticipantFlow'
import { CameraCard, PreparationChecks } from './Preparation'
import { Notice } from './StudyLayout'
import { useCamera } from './useCamera'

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
  return (
    <div className="last-frame">
      <dl className="frame-identity"><dt>Último frame_id</dt><dd><code>{frame.frame_id}</code></dd></dl>
      {frame.predictions.length > 0 && (
        <ul className="inference-results" aria-label="Resultados de ambos workers">
          {frame.predictions.map((item) => (
            <li key={item.tool}>
              <strong>{item.tool}</strong><span>{statusText[item.status]}</span>
              <dl>
                <div><dt>Rostros</dt><dd>{item.face_count ?? '—'}</dd></div>
                <div><dt>Inferencia</dt><dd>{item.inference_ms === null ? '—' : `${item.inference_ms.toFixed(1)} ms`}</dd></div>
              </dl>
              {item.error_detail && <p className="registration-error">{item.error_detail}</p>}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export default function ResearchPanel() {
  const [consent, setConsent] = useState(false)
  const [code, setCode] = useState('')
  const [study, setStudy] = useState<StudySession>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const camera = useCamera()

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
      setStudy(await finishSession(study.id, counts.skipped, counts.unconfirmed))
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
              <p role="status">{camera.sending ? 'Envío y procesamiento en curso…' : camera.latest ? frameStatus[camera.latest.status] : 'En espera de un fotograma.'}</p>
              <dl className="capture-counts" aria-label="Resumen de captura">
                <div><dt>Procesados</dt><dd>{camera.counts.processed}</dd></div>
                <div><dt>Omitidos</dt><dd>{camera.counts.skipped + camera.counts.dropped}</dd></div>
                <div><dt>Sin confirmar</dt><dd>{camera.counts.unconfirmed}</dd></div>
              </dl>
              <p className="registration-help">Un intento cada {sampleIntervalMs / 1000} segundos. El muestreo y los descartes son comunes a ambos workers.</p>
              {camera.latest && <LastFrame frame={camera.latest} />}
              {!study.ended_at && <PreparationChecks sessionId={study.id} detailed />}
            </section>
            <CameraCard camera={camera} onStart={() => void camera.start(study.id)} activeLabel="Captura activa"
              startLabel="Iniciar captura" stopLabel="Detener captura" disabled={busy || Boolean(study.ended_at)} />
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
