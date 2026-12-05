import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { finishSession, genderOptions, getRegistration, registerParticipant, SessionRequestError } from './captureApi'
import type { Registration, StudySession } from './captureApi'
import { CameraCard, PreparationChecks } from './Preparation'
import { Arrow, BackButton, Notice, PageTop } from './StudyLayout'
import { FeatureIcon, StudyIllustration } from './StudyIllustration'
import { useCamera } from './useCamera'
import StimulusScreen from './StimulusScreen'
import { pilotAvailable } from './stimulusPlayback'

const routes = ['bienvenida', 'consentimiento', 'identificacion', 'preparacion', 'estimulo'] as const
type Route = typeof routes[number]

const features = [
  ['video', 'Observa contenido audiovisual', 'Verás una serie de videos en el estudio completo.'],
  ['face', 'Registro de expresiones faciales', 'La cámara se utiliza con tu autorización en las actividades que requieren captura.'],
  ['survey', 'Comparte tu experiencia', 'En el estudio completo se te preguntará cómo te sentiste después de cada video.'],
] as const

const information = [
  ['¿Cuál es el propósito y qué haré?', 'El estudio compara dos herramientas de análisis facial con lo que las personas dicen haber sentido. Durante el estudio completo verás videos, los fotogramas de la cámara se procesarán en este equipo y responderás sobre tus emociones. En este piloto completarás un formulario breve y podrás verificar la cámara.'],
  ['¿Tengo que participar?', 'Tu participación es voluntaria. Puedes elegir No participar, detener la vista previa o volver a esta pantalla para retirar tu consentimiento y cerrar la sesión.'],
  ['¿Qué datos se guardan en el piloto?', 'Este equipo guarda tu código pseudónimo, tu edad y, si eliges responder, tu género. También guarda tu aceptación con su versión, fecha y hora, y el inicio y cierre de la sesión. En preparación, la vista previa de la cámara permanece en el navegador y no se graba.'],
]

const legacyInformation = [
  ['¿Cuál es el propósito y qué haré?', 'El estudio compara dos herramientas de análisis facial con lo que las personas dicen haber sentido. Durante el estudio completo verás videos, los fotogramas de la cámara se procesarán en este equipo y responderás sobre tus emociones. En este piloto registrarás tu código y podrás verificar la cámara.'],
  information[1],
  ['¿Qué datos se guardan en el piloto?', 'Este equipo guarda tu código pseudónimo, tu aceptación con su versión, fecha y hora, y el inicio y cierre de la sesión. En preparación, la vista previa de la cámara permanece en el navegador y no se graba.'],
]

export const consentLabel = 'He leído la información y doy mi consentimiento para el uso de la cámara en este piloto.'
const participantConsentLabel = 'He leído la información y doy mi consentimiento para participar en este piloto. Entiendo que la cámara requiere mi permiso.'
export const codePattern = /^[A-Za-z0-9_-]{3,32}$/
export const codeHelp = 'Usa de 3 a 32 letras, números, guiones o guiones bajos. Por ejemplo, TEST-001.'
const registrationKey = 'fer.participant.registration'
const invitationPattern = /^#invitacion=([0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})$/i

function readRegistrationId() {
  const invitation = location.hash.match(invitationPattern)?.[1]
  if (invitation) return invitation
  try { return sessionStorage.getItem(registrationKey) } catch { return null }
}

function storeRegistrationId(id: string | null) {
  try {
    if (id) sessionStorage.setItem(registrationKey, id)
    else sessionStorage.removeItem(registrationKey)
  } catch { /* La pestaña conserva el identificador en memoria. */ }
}

function currentRoute(): Route {
  return routes.find((item) => location.hash === `#${item}`) ?? 'bienvenida'
}

function go(route: Route) {
  location.hash = route
}

function Welcome({ study, status, recovery, retry }: {
  study?: StudySession; status: string; recovery: 'ready' | 'checking' | 'failed'; retry: () => void
}) {
  return (
    <>
      <PageTop stage={1} />
      <h1 className="hero-title">Comparación de herramientas para la detección de emociones mediante el análisis de expresiones faciales</h1>
      <p className="subtitle">El estudio compara dos herramientas que analizan expresiones faciales. Durante el estudio completo observarás videos y responderás preguntas breves sobre cómo te sentiste.</p>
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
      {status && <p role="status">{status}</p>}
      {recovery === 'checking' && <p role="status">Consultando el registro de esta pestaña…</p>}
      {recovery === 'failed' && <p className="registration-error" role="alert">No se pudo consultar el registro. Comprueba la conexión con el sistema local.</p>}
      <div className="actions"><span className="hint">4 etapas disponibles</span>
        {recovery === 'failed'
          ? <button className="btn btn-primary" onClick={retry}>Reintentar consulta <Arrow /></button>
          : <button className="btn btn-primary" disabled={recovery === 'checking'} onClick={() => go(study ? 'preparacion' : 'consentimiento')}>
            {study?.ended_at ? 'Ver cierre de la sesión' : study ? 'Retomar preparación' : 'Comenzar'} <Arrow />
          </button>}
      </div>
    </>
  )
}

function ConsentScreen({ accepted, registered, historical, closing, error, onConsent, onContinue, onWithdraw }: {
  accepted: boolean; registered: boolean; historical: boolean; closing: boolean; error: string
  onConsent: (value: boolean) => void; onContinue: () => void; onWithdraw: () => void
}) {
  return (
    <>
      <PageTop stage={2} />
      <h1>Antes de comenzar</h1>
      <p className="subtitle">Conoce en qué consiste tu participación.</p>
      <div className="card consent-layout">
        <div className="consent-information" aria-label="Información para el participante">
          {(historical ? legacyInformation : information).map(([title, copy], index) => (
            <section className="consent-section" key={title}><span className="consent-number">0{index + 1}</span><div><h2>{title}</h2><p>{copy}</p></div></section>
          ))}
        </div>
        <section className="consent-decision" aria-labelledby="decision-title">
          <div><h2 id="decision-title">Tu decisión es importante</h2><p className="consent-description">Revisa cómo funciona la prueba antes de continuar.</p></div>
          <label className="consent-choice"><input type="checkbox" checked={accepted} disabled={registered || closing}
            aria-describedby="consent-provisional" onChange={(event) => onConsent(event.target.checked)} /><span>{participantConsentLabel}</span></label>
          <div className="consent-notes">
            <p id="consent-provisional">Consentimiento provisional, pendiente de revisión metodológica.</p>
            <button className="btn btn-secondary" disabled={closing} onClick={onWithdraw}>
              {closing ? 'Saliendo…' : registered ? 'Retirar consentimiento y salir' : 'No participar'}
            </button>
            {error && <p className="registration-error" role="alert">{error}</p>}
          </div>
        </section>
      </div>
      <div className="actions"><BackButton onClick={() => go('bienvenida')} disabled={closing} />
        <button className="btn btn-primary" disabled={!accepted || closing} onClick={onContinue}>Aceptar y continuar <Arrow /></button>
      </div>
    </>
  )
}

function IdentificationScreen({ study, age, gender, onAge, onGender, submit, busy, ageError, genderError, error, recover }: {
  study?: Registration; age: string; gender: string; onAge: (value: string) => void; onGender: (value: string) => void
  submit: (event: FormEvent<HTMLFormElement>) => void; busy: boolean; ageError: string; genderError: string
  error: string; recover: () => void
}) {
  return (
    <div className="registration-screen">
      <PageTop stage={3} />
      <div className="registration-intro"><h1>Información del participante</h1>
        <p>Antes de comenzar, te pediremos algunos datos generales que nos ayudarán a organizar y analizar los resultados de la investigación. No es necesario proporcionar tu nombre ni información que permita identificarte directamente.</p></div>
      <form className="card registration-card participant-card" noValidate onSubmit={submit}>
        <section className="participant-code-section" aria-labelledby="participant-code-label">
          <h2 className="section-label" id="participant-code-label">TU CÓDIGO DE PARTICIPANTE</h2>
          <div className="participant-code-block">
            {study ? <><output id="participant-code" aria-labelledby="participant-code-label">{study.code}</output>
              <span className="participant-assigned">Registrado</span></> : <p>Tu código se asignará automáticamente</p>}
          </div>
        </section>
        <div className="participant-question">
          <label className="field" htmlFor="participant-age">¿Cuántos años tienes?
            <input id="participant-age" name="age" type="number" inputMode="numeric" min={1} max={130} step={1}
              value={study ? study.age ?? '' : age} onChange={(event) => onAge(event.target.value)}
              placeholder="Escribe tu edad en años" autoComplete="off" required={!study} readOnly={Boolean(study) || busy}
              aria-invalid={ageError ? true : undefined} aria-describedby="age-help age-error" />
          </label>
          <p className="registration-help" id="age-help">{study?.age === null ? 'Esta sesión anterior se registró sin edad.' : 'Edad en años cumplidos.'}</p>
          <p className="registration-error" id="age-error" role="alert">{ageError}</p>
        </div>
        <div className="participant-question">
          <label className="field" htmlFor="participant-gender">¿Con qué género te identificas? (opcional)
            <select id="participant-gender" name="gender" value={study ? study.gender ?? '' : gender}
              onChange={(event) => onGender(event.target.value)} disabled={Boolean(study) || busy}
              aria-invalid={genderError ? true : undefined} aria-describedby="gender-error">
              <option value="">Sin responder</option>
              {genderOptions.map((option) => <option key={option} value={option}>{option}</option>)}
            </select>
          </label>
          <p className="registration-error" id="gender-error" role="alert">{genderError}</p>
        </div>
        <div className="registration-privacy">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 5 6v5c0 4.5 3 8 7 10 4-2 7-5.5 7-10V6l-7-3Z" /><path d="m9 12 2 2 4-4" /></svg>
          <p>Tus respuestas se guardan en este equipo junto con el código y el consentimiento de esta sesión.</p>
        </div>
        <button className="btn btn-primary registration-submit" type="submit" disabled={busy}>{busy ? 'Registrando…' : 'Continuar'} <Arrow /></button>
        {error && <div><p className="registration-error" role="alert">{error}</p>
          <button type="button" className="btn btn-secondary" disabled={busy} onClick={recover}>Consultar sesión guardada</button></div>}
      </form>
      <div className="registration-back"><BackButton onClick={() => go('consentimiento')} disabled={busy} /></div>
    </div>
  )
}

function PreparationScreen({ study, closing, error, close, reset }: {
  study: Registration; closing: boolean; error: string; close: () => void; reset: () => void
}) {
  const camera = useCamera()
  const [pilot, setPilot] = useState<boolean>()
  useEffect(() => {
    let active = true
    pilotAvailable().then((enabled) => { if (active) setPilot(enabled) })
      .catch(() => { if (active) setPilot(false) })
    return () => { active = false }
  }, [])
  const instructions = [
    ['Observa los videos', pilot ? 'Mira el video con el sonido activado.' : 'Esta indicación se aplicará cuando se incorporen los estímulos al estudio.'],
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
          <Notice><strong>Sesión registrada.</strong> Tu código de participante es <strong>{study.code}</strong>.</Notice>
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
            <button className="btn btn-primary" disabled={closing || pilot === undefined}
              onClick={() => { camera.stop(); if (pilot) go('estimulo'); else close() }}>
              {closing ? 'Cerrando…' : pilot ? 'Continuar al video' : 'Terminar preparación'} <Arrow />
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
  const [consentConfirmed, setConsentConfirmed] = useState(false)
  const [age, setAge] = useState('')
  const [gender, setGender] = useState('')
  const [study, setStudy] = useState<Registration>()
  const [busy, setBusy] = useState(false)
  const [ageError, setAgeError] = useState('')
  const [genderError, setGenderError] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [savedRegistrationId] = useState(readRegistrationId)
  const registrationId = useRef(savedRegistrationId)
  const [recovery, setRecovery] = useState<'ready' | 'checking' | 'failed'>(savedRegistrationId ? 'checking' : 'ready')
  const operation = useRef(false)
  let screen = route
  if (recovery !== 'ready') screen = 'bienvenida'
  else if (study?.ended_at && route !== 'bienvenida') screen = 'preparacion'
  else if (!consentConfirmed && (screen === 'identificacion' || screen === 'preparacion' || screen === 'estimulo')) screen = 'consentimiento'
  else if (!study && (screen === 'preparacion' || screen === 'estimulo')) screen = 'identificacion'

  useEffect(() => {
    const id = registrationId.current
    if (recovery !== 'checking' || !id) return
    if (invitationPattern.test(location.hash)) {
      storeRegistrationId(id)
      history.replaceState(null, '', `${location.pathname}#bienvenida`)
    }
    let cancelled = false
    getRegistration(id).then((saved) => {
      if (cancelled) return
      if (saved) {
        setStudy(saved)
        setAccepted(true)
        setConsentConfirmed(true)
      }
      setRecovery('ready')
    }).catch(() => { if (!cancelled) setRecovery('failed') })
    return () => { cancelled = true }
  }, [recovery])

  useEffect(() => {
    function update() {
      const next = currentRoute()
      setRoute(next)
      setError('')
      if (next !== 'bienvenida') setNotice('')
    }
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])

  useEffect(() => {
    if (recovery === 'ready' && screen !== route && currentRoute() === route) {
      history.replaceState(null, '', `#${screen}`)
      setRoute(screen)
    }
    document.querySelector<HTMLElement>('#main')?.focus({ preventScroll: true })
    window.scrollTo(0, 0)
  }, [recovery, route, screen])

  function reset(message = '') {
    registrationId.current = null
    storeRegistrationId(null)
    setStudy(undefined)
    setAccepted(false)
    setConsentConfirmed(false)
    setAge('')
    setGender('')
    setAgeError('')
    setGenderError('')
    setError('')
    setNotice(message)
    go('bienvenida')
  }

  function confirmConsent() {
    if (!accepted || operation.current) return
    setConsentConfirmed(true)
    go('identificacion')
  }

  async function runOperation(action: () => Promise<void>) {
    if (operation.current) return
    operation.current = true
    setBusy(true)
    setError('')
    try { await action() } finally {
      operation.current = false
      setBusy(false)
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!consentConfirmed || operation.current) return
    if (study) { go('preparacion'); return }
    const ageValue = Number(age)
    const ageInput = event.currentTarget.querySelector<HTMLInputElement>('#participant-age')
    if (!/^[0-9]+$/.test(age) || ageValue < 1 || ageValue > 130) {
      setAgeError(!age && !ageInput?.validity.badInput ? 'Escribe tu edad para continuar.' : 'Escribe una edad entera entre 1 y 130 años.')
      ageInput?.focus()
      return
    }
    const selectedGender = genderOptions.find((option) => option === gender)
    if (gender && !selectedGender) {
      setGenderError('Elige una opción de la lista o deja la pregunta sin responder.')
      event.currentTarget.querySelector<HTMLSelectElement>('#participant-gender')?.focus()
      return
    }
    setAgeError('')
    setGenderError('')
    void runOperation(async () => {
      try {
        const id = registrationId.current ?? crypto.randomUUID()
        registrationId.current = id
        storeRegistrationId(id)
        setStudy(await registerParticipant(id, ageValue, selectedGender ?? null))
        if (currentRoute() === 'identificacion') go('preparacion')
      } catch (failure) {
        setError(failure instanceof SessionRequestError && failure.status === 409 ? failure.message
          : 'No se pudo confirmar el registro. Tus respuestas siguen en el formulario. Intenta continuar de nuevo o consulta la sesión guardada.')
      }
    })
  }

  function recoverSaved() {
    const id = registrationId.current
    if (!id) return
    void runOperation(async () => {
      try {
        const saved = await getRegistration(id)
        if (!saved) {
          setError('Aún no hay una sesión confirmada. Puedes intentar continuar de nuevo.')
          return
        }
        setAgeError('')
        setGenderError('')
        setStudy(saved)
        go('preparacion')
      } catch {
        setError('No se pudo consultar la sesión. Comprueba la conexión con el sistema local.')
      }
    })
  }

  function close(withdraw: boolean) {
    void runOperation(async () => {
      try {
        const id = registrationId.current
        const current = study ?? (id ? await getRegistration(id) : undefined)
        if (!current) {
          reset('Elegiste no participar. No se inició una sesión.')
          return
        }
        const closed = current.ended_at ? current : await finishSession(current.id, 0, 0)
        if (withdraw) reset('Tu sesión se cerró.')
        else setStudy({ ...current, ...closed })
      } catch {
        setError('No se pudo confirmar la salida. Comprueba la conexión con el sistema local y vuelve a intentarlo.')
      }
    })
  }

  if (screen === 'consentimiento') return <ConsentScreen accepted={accepted} registered={Boolean(study)} historical={study?.age === null}
    closing={busy} error={error} onConsent={(value) => { setAccepted(value); if (!value) setConsentConfirmed(false) }}
    onContinue={confirmConsent} onWithdraw={() => close(true)} />
  if (screen === 'identificacion') return <IdentificationScreen study={study} age={age} gender={gender}
    onAge={(value) => { setAge(value); setAgeError('') }} onGender={(value) => { setGender(value); setGenderError('') }}
    submit={submit} busy={busy} ageError={ageError} genderError={genderError} error={error} recover={recoverSaved} />
  if (screen === 'preparacion' && study) return <PreparationScreen study={study} closing={busy} error={error}
    close={() => close(false)} reset={() => reset()} />
  if (screen === 'estimulo' && study && registrationId.current)
    return <StimulusScreen sessionId={study.id} registrationId={registrationId.current}
      onBack={() => go('preparacion')} onHome={() => reset()} />
  return <Welcome study={study} status={notice} recovery={recovery} retry={() => setRecovery('checking')} />
}
