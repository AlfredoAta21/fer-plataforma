const api = '/api/deferred/results'
const toolNames = { pyfeat: 'Py-Feat', emotiefflib: 'EmotiEffLib' }
const sourceNames = { webcam: 'Cámara web', synthetic: 'Video sintético' }
const captureStates = { open: 'Abierta', finished: 'Finalizada', interrupted: 'Interrumpida' }
const runStates = { pending: 'Pendiente', running: 'En curso', interrupted: 'Interrumpida',
  completed: 'Completada', completed_with_errors: 'Completada con errores' }
const outcomeStates = { ok: 'Resultado utilizable', no_face: 'Sin rostro', multiple_faces: 'Múltiples rostros',
  error: 'Error', pending: 'Pendiente' }
const agreementNames = { match: 'Coinciden', difference: 'Difieren', not_comparable: 'No comparable' }
const integrityStates = { verified: 'UUID, fecha y SHA-256 confirmados por ambas herramientas',
  partially_verified: 'Confirmada por una herramienta', not_confirmed: 'Sin confirmación registrada',
  integrity_error: 'Error de integridad registrado' }
const number = new Intl.NumberFormat('es-MX', { maximumFractionDigits: 2 })
const dateTime = new Intl.DateTimeFormat('es-MX', { dateStyle: 'medium', timeStyle: 'medium' })
const absent = '—'

const byId = (id) => document.getElementById(id)
const sessionSelect = byId('session')
const runSelect = byId('run')
const report = byId('report')
const dialog = byId('detail')
const filterIds = ['mode', 'agreement', 'pyfeat', 'emotiefflib', 'status', 'sequence', 'page-size']
const input = Object.fromEntries(filterIds.map((id) => [id, byId(id)]))
const requests = {}
let sessions = [], runs = [], page = 1, pages = 1

function node(tag, content, className) {
  const element = document.createElement(tag)
  if (content !== undefined) element.textContent = content
  if (className) element.className = className
  return element
}

function options(select, items, placeholder) {
  select.replaceChildren(...(placeholder === undefined ? [] : [new Option(placeholder, '')]),
    ...items.map(([value, text]) => new Option(text, value)))
}

function setMessage(id, message, error = false) {
  const element = byId(id)
  element.textContent = message ?? ''
  element.hidden = !message
  element.classList.toggle('error', error)
}

function beginRequest(key) {
  requests[key]?.abort()
  requests[key] = new AbortController()
  return requests[key]
}

async function get(path, signal) {
  const response = await fetch(`${api}${path}`, { cache: 'no-store', signal })
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(typeof error?.detail === 'string' ? error.detail : 'No se pudieron consultar los resultados.')
  }
  return response.json()
}

function valueText(value, unit = '') {
  return value == null ? absent : `${number.format(value)}${unit}`
}

function info(label, value, note) {
  const entry = node('div')
  entry.append(node('dt', label), node('dd', value ?? absent, 'value'))
  if (note) entry.append(node('dd', note, 'note'))
  return entry
}

function timeText(row) {
  return valueText(row.relative_ms / 1000, ' s')
}

function timeOrigin(row) {
  return row.time_origin === 'presentation' ? 'Desde el estímulo' : 'Desde el primer PNG'
}

function resetView() {
  for (const key of ['run', 'page', 'detail']) requests[key]?.abort()
  if (dialog.open) dialog.close()
  report.hidden = true
  byId('frames').replaceChildren()
  byId('metrics').replaceChildren()
  byId('performance').replaceChildren()
  byId('performance-table').hidden = true
  byId('inference-chart').hidden = true
}

function sessionData(session, run) {
  byId('session-data').hidden = !session
  byId('session-data').replaceChildren(...(!session ? [] : [
    info('Fuente', sourceNames[session.source] ?? session.source),
    info('Fecha de captura', dateTime.format(new Date(session.started_at))),
    info('Fotogramas almacenados', valueText(session.stored)),
    info('Captura', captureStates[session.capture_status] ?? session.capture_status),
    info('Procesamiento', runStates[run?.status ?? session.processing_status] ?? 'Sin ejecución'),
  ]))
}

function renderSummary(data) {
  const definitions = [
    ['Oportunidades de captura', data.opportunities], ['Fotogramas almacenados', data.stored],
    ['Fotogramas omitidos', data.skipped, data.skipped == null && data.gaps ? `${data.gaps} huecos observados` : null],
    ['Procesados por ambas', data.processed_pairs, `${number.format(data.terminal_pairs)} pares terminales`],
    ['Predicciones utilizables', data.usable_predictions], ['Pares emocionales utilizables', data.usable_pairs],
    ['Errores de procesamiento', data.errors],
  ]
  byId('metrics').replaceChildren(...definitions.map(([label, value, note]) => {
    const entry = info(label, valueText(value), note)
    entry.className = 'metric'
    return entry
  }))
  const skipped = data.skipped ?? data.gaps
  const gaps = skipped === 1 ? 'Hay 1 oportunidad sin fotograma' : `Hay ${number.format(skipped)} oportunidades sin fotograma`
  const sequences = data.omitted_sequences.length ? ` (${data.omitted_sequences.join(', ')})` : ''
  setMessage('omissions', skipped ? `${gaps}${sequences}. Se conserva la secuencia original.` : '')
  for (const key of Object.keys(toolNames)) {
    options(input[key], data.labels[key].map((label) => [label, label]), 'Todas')
  }
}

function renderPerformance(data) {
  const chart = byId('inference-chart')
  const tools = Object.keys(toolNames)
  const measured = tools.filter((key) => data[key].inference_ms)
  chart.replaceChildren()
  chart.hidden = measured.length === 0
  if (measured.length) {
    chart.append(node('h3', 'Media de inferencia por fotograma (ms)'))
    const max = Math.max(1, ...measured.map((key) => data[key].inference_ms.mean))
    for (const key of measured) {
      const bar = node('div', undefined, 'bar-row')
      const meter = node('meter')
      meter.max = max
      meter.value = data[key].inference_ms.mean
      meter.setAttribute('aria-label', `Inferencia media de ${toolNames[key]}`)
      bar.append(node('span', toolNames[key]), meter, node('span', valueText(meter.value, ' ms')))
      chart.append(bar)
    }
  }
  const metrics = [
    ['Fotogramas procesados', (item) => item.processed], ['Predicciones utilizables', (item) => item.usable],
    ['Sin rostro', (item) => item.no_face], ['Múltiples rostros', (item) => item.multiple_faces], ['Errores', (item) => item.errors],
    ...[['Media', 'mean'], ['Mediana', 'median'], ['P95', 'p95'], ['Mínimo', 'min'], ['Máximo', 'max']].map(([label, key]) =>
      [`Inferencia · ${label}`, (item) => item.inference_ms?.[key], ' ms']),
    ['Tiempo total de etapa', (item) => item.stage_ms == null ? null : item.stage_ms / 1000, ' s'],
    ['Fotogramas procesados por segundo', (item) => item.frames_per_second],
  ]
  byId('performance').replaceChildren(...metrics.map(([label, read, unit]) => {
    const row = node('tr')
    const heading = node('th', label)
    heading.scope = 'row'
    row.append(heading, ...tools.map((key) => node('td', valueText(read(data[key]), unit), 'numeric')))
    return row
  }))
  byId('performance-table').hidden = false
}

async function loadRun() {
  resetView()
  const run = runs.find((item) => String(item.run_id) === runSelect.value)
  const session = sessions.find((item) => String(item.session_id) === sessionSelect.value)
  sessionData(session, run)
  if (!run) return
  const { signal } = beginRequest('run')
  setMessage('selection-message', 'Cargando la ejecución…')
  setMessage('performance-message', 'Consultando tiempos guardados…')
  for (const key of ['agreement', 'status', 'sequence']) input[key].value = ''
  try {
    const summary = await get(`/runs/${run.run_id}/summary`, signal)
    if (signal.aborted) return
    renderSummary(summary)
    setMessage('selection-message', summary.terminal_results ? '' : 'La ejecución todavía no tiene resultados disponibles.')
    report.hidden = false
    void loadFrames(1)
    const perf = await get(`/runs/${run.run_id}/performance`, signal)
    if (signal.aborted) return
    renderPerformance(perf)
    setMessage('performance-message', '')
  } catch (error) {
    if (!signal.aborted) setMessage(report.hidden ? 'selection-message' : 'performance-message', error.message, true)
  }
}

async function loadSession() {
  resetView()
  const session = sessions.find((item) => String(item.session_id) === sessionSelect.value)
  sessionData(session)
  const { signal } = beginRequest('session')
  runs = []
  runSelect.disabled = true
  options(runSelect, [], 'Cargando…')
  setMessage('selection-message', '')
  if (!session) return
  try {
    const data = await get(`/sessions/${session.session_id}/runs`, signal)
    if (signal.aborted) return
    runs = data
    if (!runs.length) {
      options(runSelect, [], 'Sin ejecuciones')
      setMessage('selection-message', 'Esta sesión todavía no tiene resultados de procesamiento.')
      return
    }
    options(runSelect, runs.map((run) => [run.run_id, `Ejecución ${run.run_id} · ${runStates[run.status] ?? run.status}`]))
    runSelect.disabled = false
    await loadRun()
  } catch (error) {
    if (!signal.aborted) {
      options(runSelect, [], 'Sin datos')
      setMessage('selection-message', error.message, true)
    }
  }
}

function renderFrame(row) {
  const tr = node('tr')
  const time = node('td', timeText(row), 'time')
  time.append(node('small', timeOrigin(row)))
  const outcome = node('td')
  outcome.append(node('span', agreementNames[row.agreement], `pill ${row.agreement}`))
  const action = node('td')
  const button = node('button', 'Ver detalle', 'button secondary detail-button')
  button.type = 'button'
  button.setAttribute('aria-label', `Ver detalle del fotograma ${row.sequence}`)
  button.addEventListener('click', () => openDetail(row.frame_id))
  action.append(button)
  tr.append(node('td', number.format(row.sequence), 'numeric'), time,
    ...Object.keys(toolNames).map((key) => {
      const tool = row.tools[key]
      return node('td', tool.emotion ?? outcomeStates[tool.status], tool.emotion ? null : 'muted')
    }), outcome, action)
  return tr
}

async function loadFrames(targetPage) {
  if (!runSelect.value || report.hidden) return
  const { signal } = beginRequest('page')
  const params = new URLSearchParams({ mode: input.mode.value, page: targetPage, page_size: input['page-size'].value })
  for (const key of ['agreement', 'pyfeat', 'emotiefflib', 'status', 'sequence']) {
    if (input[key].value && input[key].checkValidity()) params.set(key, input[key].value)
  }
  byId('mode-description').hidden = input.mode.value !== 'homologated'
  byId('frames').replaceChildren()
  byId('found').textContent = ''
  byId('previous').disabled = byId('next').disabled = true
  setMessage('frames-message', 'Cargando fotogramas…')
  try {
    const data = await get(`/runs/${runSelect.value}/frames?${params}`, signal)
    if (signal.aborted) return
    page = data.page
    pages = Math.max(1, Math.ceil(data.total / data.page_size))
    byId('frames').replaceChildren(...data.frames.map(renderFrame))
    byId('found').textContent = `${number.format(data.total)} ${data.total === 1 ? 'registro encontrado' : 'registros encontrados'}` +
      (data.total ? ` · Página ${page} de ${pages}` : '')
    byId('previous').disabled = page === 1
    byId('next').disabled = page >= pages
    setMessage('frames-message', data.total ? '' : 'No hay fotogramas que coincidan con los filtros.')
  } catch (error) {
    if (!signal.aborted) setMessage('frames-message', error.message, true)
  }
}

function scoreText(score) {
  return score == null ? absent : String(score)
}

function toolCard(key, tool) {
  const card = node('section', undefined, 'tool-detail')
  const items = node('dl', undefined, 'detail-data')
  items.append(info('Emoción original', tool.emotion), info('Puntuación de la emoción', scoreText(tool.selected_score)),
    info('Tipo de puntuación', tool.score_type), info('Rostros', tool.face_count),
    info('Estado', outcomeStates[tool.status]), info('Inferencia', valueText(tool.inference_ms, ' ms')),
    info('Versión', tool.library_version), info('Modelo', tool.model),
    info('Identidad de entrada', tool.identity_confirmed ? 'Confirmada' : 'Sin confirmación registrada'))
  card.append(node('h3', toolNames[key]), items)
  const scores = Object.entries(tool.scores ?? {})
  if (scores.length) {
    const table = node('table')
    table.append(node('caption', `Puntuaciones originales · ${tool.score_type}`))
    const body = node('tbody')
    for (const [label, value] of scores) {
      const row = node('tr')
      const th = node('th', label)
      th.scope = 'row'
      row.append(th, node('td', scoreText(value), 'numeric'))
      body.append(row)
    }
    table.append(body)
    card.append(table)
  } else card.append(node('p', 'Sin vector de puntuaciones registrado.', 'help'))
  if (tool.regions?.length) {
    card.append(node('p', 'Coordenadas en píxeles (x, y, ancho, alto)', 'help'))
    const regions = node('ul')
    for (const region of tool.regions) {
      const box = region.box?.map((coordinate) => valueText(coordinate)).join(', ') ?? absent
      const crop = region.crop?.map((coordinate) => valueText(coordinate)).join(', ') ?? absent
      regions.append(node('li', `Rostro (${box}) · recorte (${crop})`))
    }
    card.append(regions)
  } else card.append(node('p', 'Sin coordenadas faciales registradas.', 'help'))
  return card
}

async function openDetail(frameId) {
  const { signal } = beginRequest('detail')
  const content = byId('detail-content')
  byId('detail-title').textContent = 'Detalle del fotograma'
  content.replaceChildren(node('p', 'Cargando los detalles guardados…', 'empty'))
  dialog.showModal()
  try {
    const frame = await get(`/runs/${runSelect.value}/frames/${frameId}?mode=${input.mode.value}`, signal)
    if (signal.aborted) return
    byId('detail-title').textContent = `Fotograma ${frame.sequence}`
    const metadata = node('dl', undefined, 'detail-data')
    metadata.append(info('UUID', frame.frame_id), info('Fecha de captura', dateTime.format(new Date(frame.captured_at))),
      info('Tiempo relativo', `${timeText(frame)} · ${timeOrigin(frame)}`),
      info('Dimensiones', `${frame.width} × ${frame.height}`), info('Integridad de la entrada', integrityStates[frame.integrity]))
    const cards = node('div', undefined, 'tool-details')
    cards.append(...Object.keys(toolNames).map((key) => toolCard(key, frame.tools[key])))
    content.replaceChildren(metadata, cards)
  } catch (error) {
    if (!signal.aborted) content.replaceChildren(node('p', error.message, 'message error'))
  }
}

sessionSelect.addEventListener('change', loadSession)
runSelect.addEventListener('change', loadRun)
byId('filters').addEventListener('submit', (event) => { event.preventDefault(); void loadFrames(1) })
for (const key of filterIds.filter((id) => id !== 'sequence')) input[key].addEventListener('change', () => loadFrames(1))
input.sequence.addEventListener('input', () => { if (!input.sequence.value) void loadFrames(1) })
byId('previous').addEventListener('click', () => loadFrames(page - 1))
byId('next').addEventListener('click', () => loadFrames(page + 1))
byId('close-detail').addEventListener('click', () => dialog.close())
dialog.addEventListener('close', () => {
  requests.detail?.abort()
  byId('detail-content').replaceChildren()
})

try {
  sessions = await get('/sessions')
  options(sessionSelect, sessions.map((session) => [session.session_id, `Sesión ${session.session_id} · ${sourceNames[session.source] ?? session.source} · ${session.stored} PNG`]),
    sessions.length ? undefined : 'Sin sesiones')
  sessionSelect.disabled = !sessions.length
  if (sessions.length) {
    sessionSelect.value = String((sessions.find((session) => session.run_count) ?? sessions[0]).session_id)
    await loadSession()
  } else setMessage('selection-message', 'Todavía no hay sesiones de captura disponibles.')
} catch (error) {
  options(sessionSelect, [], 'Sin datos')
  setMessage('selection-message', error.message, true)
}
