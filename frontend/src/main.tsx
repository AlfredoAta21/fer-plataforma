import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import './reference-base.css'
import './reference-active.css'
import './styles.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
