import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { finishSession, registerSession } from './captureApi'
import type { StudySession } from './captureApi'
import { CameraCard, PreparationChecks } from './Preparation'
import { Arrow, BackButton, Notice, PageTop } from './StudyLayout'
import { FeatureIcon, StudyIllustration } from './StudyIllustration'
import { useCamera } from './useCamera'

const routes = ['bienvenida', 'consentimiento', 'identificacion', 'preparacion'] as const
type Route = typeof routes[number]

const features = [
  ['video', 'Observa contenido audiovisual', 'Verás una serie de videos en el estudio completo.'],
  ['face', 'Registro de expresiones faciales', 'La cámara se utiliza con tu autorización en las actividades que requieren captura.'],
  ['survey', 'Comparte tu experiencia', 'En el estudio completo se te preguntará cómo te sentiste después de cada video.'],
] as const

const information = [
  ['¿Qué voy a hacer?', 'En este piloto registrarás tu código y podrás verificar la vista previa de la cámara. Durante la preparación la vista previa permanece en tu navegador.'],
  ['¿Tengo que participar?', 'Tu participación es voluntaria. Puedes detener la cámara, regresar o retirar tu consentimiento y cerrar la sesión.'],
  ['¿Qué pasará con mis datos?', 'SQLite conserva tu código, la versión y fecha del consentimiento y las horas de la sesión. En una prueba técnica con captura, también se registran metadatos y resultados. Las imágenes se procesan en memoria local.'],
]

export const consentLabel = 'He leído la información y doy mi consentimiento para el uso de la cámara en este piloto.'
export const codePattern = /^[A-Za-z0-9_-]{3,32}$/
export const codeHelp = 'Usa de 3 a 32 letras, números, guiones o guiones bajos.'

function currentRoute(): Route {
  return routes.find((item) => location.hash === `#${item}`) ?? 'bienvenida'
}

function go(route: Route) {
  location.hash = route
}

export function Welcome() {
  return (
    <>
      <PageTop stage={1} />
      <h1 className="hero-title">Comparación de herramientas para la detección de emociones mediante el análisis de expresiones faciales</h1>
      <p className="subtitle">Durante el estudio observarás videos mientras una cámara registra tus expresiones faciales. Después de cada video, responderás preguntas breves sobre cómo te sentiste.</p>
      <div className="card welcome-card">
        <div className="welcome-copy">
          <div className="section-label">¿EN QUÉ CONSISTE LA PRUEBA?</div>
          {features.map(([icon, title, copy]) => (
            <div className="feature" key={icon}><FeatureIcon name={icon} /><div><strong>{title}</strong><p>{copy}</p></div></div>
          ))}
        </div>
        <div className="visual-panel"><StudyIllustration /><div className="visual-caption">ANÁLISIS DE EXPRESIONES FACIALES</div></div>
      </div>
      <Notice><strong>Estás explorando un prototipo.</strong> En esta fase puedes registrar tu sesión y verificar la cámara local.</Notice>
      <div className="actions"><span className="hint">4 etapas disponibles</span><button className="btn btn-primary" onClick={() => go('consentimiento')}>Comenzar <Arrow /></button></div>
    </>
  )
}

function ConsentScreen({ accepted, registered, closing, error, onConsent, onWithdraw }: {
  accepted: boolean; registered: boolean; closing: boolean; error: string
  onConsent: (value: boolean) => void; onWithdraw: () => void
}) {
  return (
    <>
      <PageTop stage={2} />
      <h1>Antes de comenzar</h1>
      <p className="subtitle">Conoce en qué consiste tu participación.</p>
      <div className="card consent-layout">
        <div className="consent-information" aria-label="Información para el participante">
          {information.map(([title, copy], index) => (
            <section className="consent-section" key={title}><span className="consent-number">0{index + 1}</span><div><h2>{title}</h2><p>{copy}</p></div></section>
          ))}
        </div>
        <section className="consent-decision" aria-labelledby="decision-title">
          <div><h2 id="decision-title">Tu decisión es importante</h2><p className="consent-description">Revisa cómo funciona la prueba antes de continuar.</p></div>
          <label className="consent-choice"><input type="checkbox" checked={accepted} disabled={registered}
            aria-describedby="consent-provisional" onChange={(event) => onConsent(event.target.checked)} /><span>{consentLabel}</span></label>
          <div className="consent-notes">
            <p id="consent-provisional">Consentimiento provisional, pendiente de revisión metodológica.</p>
            {registered && <button className="btn btn-text" disabled={closing} onClick={onWithdraw}>Retirar consentimiento</button>}
            {error && <p className="registration-error" role="alert">{error}</p>}
          </div>
        </section>
      </div>
      <div className="actions"><BackButton onClick={() => go('bienvenida')} disabled={closing} />
        <button className="btn btn-primary" disabled={!accepted || closing} onClick={() => go('identificacion')}>Aceptar y continuar <Arrow /></button>
      </div>
    </>
  )
}

function IdentificationScreen({ code, onCode, submit, registered, busy, error }: {
  code: string; onCode: (value: string) => void; submit: (event: FormEvent<HTMLFormElement>) => void
  registered: boolean; busy: boolean; error: string
}) {
  return (
    <div className="registration-screen">
      <PageTop stage={3} />
      <div className="registration-intro"><h1>Antes de iniciar, identifícate con tu código</h1><p>Esta información nos ayudará a organizar los resultados de la investigación.</p></div>
      <form className="card registration-card participant-card" noValidate onSubmit={submit}>
        <section className="participant-code-section" aria-labelledby="participant-code-label">
          <h2 className="section-label" id="participant-code-label">TU CÓDIGO DE PARTICIPANTE</h2>
          <div className="participant-code-block">
            <label className="field" htmlFor="participant-code">Código de participante
              <input id="participant-code" type="text" value={code} onChange={(event) => onCode(event.target.value)}
                maxLength={32} autoComplete="off" autoCapitalize="characters" spellCheck={false} readOnly={registered}
                aria-invalid={error ? true : undefined} aria-describedby="code-help code-error" required />
            </label>
            {registered && <span className="participant-assigned">Registrado</span>}
          </div>
          <p className="registration-help" id="code-help">{codeHelp}</p>
          <p className="registration-error" id="code-error" role="alert">{error}</p>
        </section>
        <div className="registration-privacy">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 5 6v5c0 4.5 3 8 7 10 4-2 7-5.5 7-10V6l-7-3Z" /><path d="m9 12 2 2 4-4" /></svg>
          <p>Usa el código asignado. El registro se guarda de forma local junto con el consentimiento.</p>
        </div>
        <button className="btn btn-primary registration-submit" type="submit" disabled={busy}>{busy ? 'Registrando…' : 'Continuar'} <Arrow /></button>
      </form>
      <div className="registration-back"><BackButton onClick={() => go('consentimiento')} disabled={busy} /></div>
    </div>
  )
}

function PreparationScreen({ study, closing, error, close, reset }: {
  study: StudySession; closing: boolean; error: string; close: () => void; reset: () => void
}) {
  const camera = useCamera()
  const instructions = [
    ['Observa los videos', 'Esta indicación se aplicará cuando se incorporen los estímulos al estudio.'],
    ['Mantén tu rostro visible', 'Colócate frente a la computadora de manera cómoda y natural.'],
    ['Comprueba la iluminación', 'Procura que la luz permita distinguir tu rostro en la vista previa.'],
  ]
  return (
    <>
      <PageTop stage={4} />
      <h1>Preparemos todo para comenzar</h1>
      <p className="subtitle">Revisa las indicaciones y comprueba que tu cámara esté lista.</p>
      {study.ended_at ? (
        <><Notice><strong>La sesión de prueba quedó cerrada.</strong> Puedes volver al inicio.</Notice>
          <div className="actions end-actions"><button className="btn btn-primary" onClick={reset}>Volver al inicio <Arrow /></button></div></>
      ) : (
        <>
          <div className="preparation-layout">
            <div>
              <section className="preparation-instructions" aria-labelledby="preparation-label">
                <h2 id="preparation-label">ANTES DE EMPEZAR</h2>
                <ol className="preparation-list">{instructions.map(([title, copy], index) => (
                  <li key={title}><span className="preparation-number" aria-hidden="true">0{index + 1}</span><div><h3>{title}</h3><p>{copy}</p></div></li>
                ))}</ol>
              </section>
              <PreparationChecks sessionId={study.id} />
            </div>
            <CameraCard camera={camera} onStart={() => void camera.start()} activeLabel="Cámara lista"
              startLabel="Verificar cámara" stopLabel="Detener verificación" disabled={closing} />
          </div>
          <p className="preparation-information">Durante la preparación puedes ver tu cámara en este navegador. La vista previa permanece en el dispositivo.</p>
          {error && <p className="registration-error" role="alert">{error}</p>}
          <div className="actions">
            <BackButton onClick={() => go('identificacion')} disabled={closing} />
            <button className="btn btn-primary" disabled={closing} onClick={() => { camera.stop(); close() }}>
              {closing ? 'Cerrando…' : 'Terminar preparación'} <Arrow />
            </button>
          </div>
        </>
      )}
    </>
  )
}

export default function ParticipantFlow() {
  const [route, setRoute] = useState(currentRoute)
  const [accepted, setAccepted] = useState(false)
  const [code, setCode] = useState('')
  const [study, setStudy] = useState<StudySession>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  let screen = route
  if (!accepted && (screen === 'identificacion' || screen === 'preparacion')) screen = 'consentimiento'
  if (!study && screen === 'preparacion') screen = 'identificacion'

  useEffect(() => {
    function update() { setRoute(currentRoute()); setError('') }
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])

  useEffect(() => {
    if (screen !== route) {
      history.replaceState(null, '', `#${screen}`)
      setRoute(screen)
    }
    document.querySelector<HTMLElement>('#main')?.focus({ preventScroll: true })
    window.scrollTo(0, 0)
  }, [route, screen])

  function reset() {
    setStudy(undefined)
    setAccepted(false)
    setCode('')
    go('bienvenida')
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!accepted || busy) return
    if (study) { go('preparacion'); return }
    const candidate = code.trim()
    if (!codePattern.test(candidate)) {
      setError(codeHelp)
      document.querySelector<HTMLInputElement>('#participant-code')?.focus()
      return
    }
    const normalizedCode = candidate.toUpperCase()
    setBusy(true)
    setError('')
    try {
      setStudy(await registerSession(normalizedCode))
      setCode(normalizedCode)
      if (currentRoute() === 'identificacion') go('preparacion')
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'No se pudo registrar la sesión.')
    } finally {
      setBusy(false)
    }
  }

  async function close(withdraw: boolean) {
    if (!study || study.ended_at || busy) return
    setBusy(true)
    setError('')
    try {
      const closed = await finishSession(study.id, 0, 0)
      if (withdraw) reset()
      else setStudy(closed)
    } catch {
      setError('No se pudo registrar el cierre. Vuelve a intentarlo con la cámara apagada.')
    } finally {
      setBusy(false)
    }
  }

  if (screen === 'consentimiento') return <ConsentScreen accepted={accepted} registered={Boolean(study && !study.ended_at)}
    closing={busy} error={error} onConsent={setAccepted} onWithdraw={() => void close(true)} />
  if (screen === 'identificacion') return <IdentificationScreen code={code} onCode={(value) => { setCode(value); setError('') }}
    submit={submit} registered={Boolean(study)} busy={busy} error={error} />
  if (screen === 'preparacion' && study) return <PreparationScreen study={study} closing={busy} error={error}
    close={() => void close(false)} reset={reset} />
  return <Welcome />
}
