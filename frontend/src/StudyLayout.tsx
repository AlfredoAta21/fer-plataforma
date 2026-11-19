import type { ReactNode } from 'react'

export function StudyLayout({ children, researcher }: { children: ReactNode; researcher: boolean }) {
  return (
    <div className="app-shell">
      <div className="workspace">
        <header className="topbar">
          <a className="brand" href={researcher ? '/#bienvenida' : '#bienvenida'} aria-label="Estudio FER, inicio">
            <img src="/estudio-fer/logo-fer.svg" width="44" height="44" alt="" />
            <span><strong>Estudio FER</strong><small>Análisis de expresiones faciales</small></span>
          </a>
          <span className="header-context">Plataforma de investigación <span className="topbar-divider">/</span> {researcher ? 'Panel técnico' : 'Sesión experimental'}</span>
          <span className="prototype-badge"><i /> Modo prototipo</span>
        </header>
        <main id="main" tabIndex={-1}>{children}</main>
        <footer className="footer">
          <span>Comparación de herramientas de detección de emociones</span>
          <span><span className="lock-icon" aria-hidden="true">◇</span> Procesamiento local</span>
        </footer>
      </div>
    </div>
  )
}

export function PageTop({ stage }: { stage: number }) {
  return (
    <div className="page-top">
      <p className="eyebrow">{stage === 1 ? 'BIENVENIDO AL ESTUDIO' : 'SESIÓN EXPERIMENTAL'}</p>
      <span className="step-counter">ETAPA 0{stage} / 08</span>
    </div>
  )
}

export function Notice({ children }: { children: ReactNode }) {
  return <div className="notice"><span className="small-icon" aria-hidden="true">i</span><div>{children}</div></div>
}

export function Arrow() {
  return <span className="arrow" aria-hidden="true">→</span>
}

export function BackButton({ onClick, disabled }: { onClick: () => void; disabled?: boolean }) {
  return <button type="button" className="btn btn-text" disabled={disabled} onClick={onClick}><span aria-hidden="true">←</span> Volver</button>
}
