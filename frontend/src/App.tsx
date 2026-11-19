import { lazy, Suspense } from 'react'
import ParticipantFlow from './ParticipantFlow'
import { StudyLayout } from './StudyLayout'

const ResearchPanel = lazy(() => import('./ResearchPanel'))

export default function App() {
  const researcher = /^\/investigador\/?$/.test(location.pathname)
  return (
    <StudyLayout researcher={researcher}>
      {researcher
        ? <Suspense fallback={<p role="status">Abriendo el panel técnico…</p>}><ResearchPanel /></Suspense>
        : <ParticipantFlow />}
    </StudyLayout>
  )
}
