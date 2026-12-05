import assert from 'node:assert/strict'
import { mkdir, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { dirname } from 'node:path'
import { parseArgs } from 'node:util'

const require = createRequire(new URL('../frontend/package.json', import.meta.url))
const { chromium } = require('playwright-core')
const { values } = parseArgs({ options: {
  url: { type: 'string', default: 'http://127.0.0.1:8030' },
  minutes: { type: 'string', default: '1,5,10' },
  output: { type: 'string', default: 'data/diagnostico-diferido.json' },
} })
const base = new URL(values.url)
const durations = values.minutes.split(',').map(Number)
assert.equal(base.hostname, '127.0.0.1')
assert.ok(durations.every((minutes) => [1, 5, 10].includes(minutes)))

function summary(samples, key) {
  const sorted = samples.map((sample) => sample[key]).filter(Number.isFinite).sort((a, b) => a - b)
  const n = sorted.length
  if (!n) return null
  const rounded = (value) => Number(value.toFixed(2))
  return { n, min: rounded(sorted[0]), mean: rounded(sorted.reduce((sum, value) => sum + value, 0) / n),
    median: rounded((sorted[Math.floor((n - 1) / 2)] + sorted[Math.floor(n / 2)]) / 2),
    p95: rounded(sorted[Math.ceil(n * .95) - 1]), max: rounded(sorted[n - 1]) }
}

async function audit() {
  const response = await fetch(new URL('/api/deferred/audit', base), { signal: AbortSignal.timeout(60_000) })
  assert.equal(response.status, 200)
  return response.json()
}

const browser = await chromium.launch({ channel: 'msedge', args: [
  '--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows',
] })
const startedAt = new Date().toISOString()
try {
  const initial = await audit()
  assert.equal(initial.records, 0, 'Usa un SQLite y un directorio de imágenes de prueba nuevos.')
  const runs = await Promise.all(durations.map(async (minutes) => {
    const page = await browser.newPage()
    try {
      await page.addInitScript(() => {
        navigator.mediaDevices.getUserMedia = () => { throw new Error('El ensayo solo admite video sintético.') }
      })
      await page.goto(base.href)
      await page.getByLabel('Fuente de captura').selectOption('synthetic')
      await page.getByLabel(/Confirmo el almacenamiento/).check()
      await page.getByLabel('Duración').selectOption(String(minutes))
      await page.getByRole('button', { name: 'Iniciar prueba' }).click()
      await page.waitForFunction(() => Boolean(window.deferredDiagnostic))
      const result = await page.evaluate(() => window.deferredDiagnostic)
      assert.equal(result.error, undefined)
      const { session, counts, samples, omissions } = result
      assert.equal(session.status, 'finished')
      assert.equal(session.source, 'synthetic')
      assert.equal(counts.opportunities, minutes * 60)
      assert.equal(counts.selected + counts.skipped, counts.opportunities)
      assert.equal(samples.length, counts.selected)
      assert.equal(omissions.length, counts.skipped)
      assert.ok(session.stored >= counts.confirmed && session.stored <= counts.sent)
      assert.equal(new Set(samples.map((item) => item.frame_id)).size, samples.length)
      assert.ok(samples.every((item, index) => index === 0 || item.sequence > samples[index - 1].sequence))
      const report = { minutes, elapsed_ms: Math.round(result.elapsed_ms), counts, stored: session.stored,
        last_sequence: session.last_sequence, bytes_total: session.bytes_total,
        observed_interval_ms: summary(samples, 'observed_interval_ms'), storage_ms: summary(samples, 'storage_ms'),
        roundtrip_ms: summary(samples, 'roundtrip_ms'), size_bytes: summary(samples, 'size_bytes'),
        recoveries: samples.filter((item) => item.recovered).length,
        omissions, errors: samples.filter((item) => item.error).map(({ sequence, error }) => ({ sequence, error })) }
      console.log(JSON.stringify(report))
      return report
    } finally {
      await page.close()
    }
  }))
  const integrity = await audit()
  assert.equal(integrity.records, runs.reduce((sum, run) => sum + run.stored, 0))
  assert.equal(integrity.valid, integrity.records)
  for (const issue of ['missing', 'corrupt', 'unreadable', 'unsafe', 'orphans', 'temporary']) {
    assert.deepEqual(integrity[issue], [])
  }
  await mkdir(dirname(values.output), { recursive: true })
  await writeFile(values.output, `${JSON.stringify({ started_at_utc: startedAt, browser: browser.version(),
    concurrent_runs: durations.length, source_fps: 30, sample_interval_ms: 1000, resolution: [640, 480],
    runs, integrity }, null, 2)}\n`)
} finally {
  await browser.close()
}
