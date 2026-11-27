import { useCallback, useEffect, useState } from 'react'
import { api } from '../../lib/api'
import { Button } from '../ui/Button'
import { DashCard, SimpleTable } from './Common'

type Gauge = { total_mb: number | null; used_mb: number | null; available_mb?: number | null; percent: number | null }
type Disk = { mount: string; total_gb: number; used_gb: number; free_gb: number; percent: number }
type Snapshot = {
  taken_at: string
  host: {
    name: string
    os: string
    cpu_count: number
    cpu_percent: number | null
    load_average: number[] | null
    memory: Gauge
    swap: Gauge
    disks: Disk[]
    uptime_seconds: number | null
  }
  process: { pid: number; rss_mb: number | null; cpu_percent: number | null; threads: number; uptime_seconds: number; python: string }
  database: { ok: boolean; ping_ms: number | null; engine: string; pool_size: number | null; checked_out: number | null; overflow: number | null }
  website: {
    uptime_seconds: number
    requests: number
    errors: number
    in_flight: number
    last_minute: number
    latency_ms: { avg: number | null; p95: number | null; max: number | null }
    by_status: Record<string, number>
    slowest: { method: string; path: string; status: number; ms: number }[]
  }
}

const tone = (percent: number | null) => (percent == null ? '' : percent >= 90 ? 'hot' : percent >= 70 ? 'warn' : '')

function sizeMb(value: number | null) {
  if (value == null) return '—'
  if (value >= 1024) return `${(value / 1024).toFixed(1)} GB`
  return `${Math.round(value)} MB`
}

function age(seconds: number | null) {
  if (seconds == null) return '—'
  const whole = Math.max(0, Math.floor(seconds))
  const days = Math.floor(whole / 86400)
  const hours = Math.floor((whole % 86400) / 3600)
  const minutes = Math.floor((whole % 3600) / 60)
  if (days) return `${days}d ${hours}h`
  if (hours) return `${hours}h ${minutes}m`
  return `${minutes}m ${whole % 60}s`
}

function ms(value: number | null) {
  return value == null ? '—' : `${value.toLocaleString('en-US')} ms`
}

function Meter({ percent }: { percent: number | null }) {
  const width = percent == null ? 0 : Math.max(0, Math.min(100, percent))
  return (
    <div className={`meter ${tone(percent)}`} role="img" aria-label={percent == null ? 'No reading' : `${percent}%`}>
      <span style={{ width: `${width}%` }} />
    </div>
  )
}

function Stat({ label, value, detail, percent }: { label: string; value: string; detail: string; percent: number | null }) {
  return (
    <section className="card">
      <header className="card-head"><div className="card-title"><span>{label}</span></div></header>
      <div className="card-body">
        <div className={`perf-stat ${tone(percent)}`}>{value}</div>
        <p className="perf-detail">{detail}</p>
        <Meter percent={percent} />
      </div>
    </section>
  )
}

export function SystemDashboard() {
  const [data, setData] = useState<Snapshot | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  const load = useCallback(() => {
    api<Snapshot>('/dashboard/system')
      .then((next) => { setData(next); setError('') })
      .catch((failure) => setError(failure instanceof Error ? failure.message : 'Could not load.'))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    load()
    const timer = window.setInterval(() => { if (document.visibilityState === 'visible') load() }, 5000)
    return () => window.clearInterval(timer)
  }, [load])

  if (!data && loading) return <div className="dash"><p className="empty">Loading system performance…</p></div>
  if (!data) return <div className="dash"><p className="empty">{error || 'Could not load system performance.'}</p></div>

  const { host, process, database, website } = data
  const memory = host.memory
  const cpuText = host.cpu_percent == null ? '—' : `${host.cpu_percent}%`
  return (
    <div className="dash">
      <div className="perf-bar">
        <p>
          This computer and this website, refreshed every 5 seconds. Readings are not saved.
          {host.cpu_percent == null ? ' CPU percent appears after psutil is installed; memory and disks are shown either way.' : ''}
          {' '}Last reading {data.taken_at.replace('T', ' ')}.
          {error ? ` ${error}` : ''}
        </p>
        <Button variant="ghost" onClick={load}>Refresh</Button>
      </div>
      <div className="perf-grid">
        <Stat label="CPU" value={cpuText} detail={`${host.cpu_count} cores${host.load_average ? ` · load ${host.load_average.join(' ')}` : ''}`} percent={host.cpu_percent} />
        <Stat label="Memory" value={memory.percent == null ? '—' : `${memory.percent}%`} detail={`${sizeMb(memory.used_mb)} used of ${sizeMb(memory.total_mb)} · ${sizeMb(memory.available_mb ?? null)} free`} percent={memory.percent} />
        <Stat label="Swap" value={host.swap.percent == null ? '—' : `${host.swap.percent}%`} detail={`${sizeMb(host.swap.used_mb)} used of ${sizeMb(host.swap.total_mb)}`} percent={host.swap.percent} />
        <Stat label="This website" value={process.rss_mb == null ? '—' : sizeMb(process.rss_mb)} detail={`Process memory · CPU ${process.cpu_percent == null ? '—' : `${process.cpu_percent}%`} · ${process.threads} threads`} percent={null} />
      </div>
      <div className="split2">
        <DashCard title="Disks">
          {host.disks.length ? host.disks.map((disk) => (
            <div className="perf-disk" key={disk.mount}>
              <div><b>{disk.mount}</b><span>{disk.used_gb} GB used · {disk.free_gb} GB free of {disk.total_gb} GB</span></div>
              <Meter percent={disk.percent} />
            </div>
          )) : <p className="empty">No disks could be read.</p>}
        </DashCard>
        <DashCard title="Website speed">
          <ul className="kv perf-kv">
            <li>Calls since the server started <b>{website.requests.toLocaleString('en-US')}</b></li>
            <li>Calls in the last minute <b>{website.last_minute.toLocaleString('en-US')}</b></li>
            <li>Being answered now <b>{website.in_flight.toLocaleString('en-US')}</b></li>
            <li>Server errors (5xx) <b>{website.errors.toLocaleString('en-US')}</b></li>
            <li>Typical time <b>{ms(website.latency_ms.avg)}</b></li>
            <li>Slow calls (95%) <b>{ms(website.latency_ms.p95)}</b></li>
            <li>Slowest recent call <b>{ms(website.latency_ms.max)}</b></li>
            <li>Answers <b>2xx {website.by_status['2xx'] ?? 0} · 4xx {website.by_status['4xx'] ?? 0} · 5xx {website.by_status['5xx'] ?? 0}</b></li>
          </ul>
        </DashCard>
      </div>
      <div className="split2">
        <DashCard title="This computer">
          <ul className="kv perf-kv">
            <li>Name <b>{host.name || '—'}</b></li>
            <li>System <b>{host.os}</b></li>
            <li>Turned on for <b>{age(host.uptime_seconds)}</b></li>
            <li>Python <b>{process.python}</b></li>
            <li>Process <b>{process.pid}</b></li>
            <li>Website running for <b>{age(process.uptime_seconds)}</b></li>
          </ul>
        </DashCard>
        <DashCard title="Database">
          <ul className="kv perf-kv">
            <li>Connection <b className={database.ok ? 'ok' : 'bad'}>{database.ok ? 'Responding' : 'Not responding'}</b></li>
            <li>Round trip <b>{database.ping_ms == null ? '—' : `${database.ping_ms} ms`}</b></li>
            <li>Engine <b>{database.engine}</b></li>
            <li>Pool size <b>{database.pool_size ?? '—'}</b></li>
            <li>Connections in use <b>{database.checked_out ?? '—'}</b></li>
            <li>Extra connections <b>{database.overflow ?? '—'}</b></li>
          </ul>
        </DashCard>
      </div>
      <DashCard title="Slowest recent calls" wide>
        <SimpleTable
          columns={['Call', 'Status', 'Time']}
          rows={website.slowest.map((row) => [`${row.method} ${row.path}`, row.status, ms(row.ms)])}
          empty="No other calls yet. Counts start when the server starts and clear when it restarts."
        />
      </DashCard>
    </div>
  )
}
