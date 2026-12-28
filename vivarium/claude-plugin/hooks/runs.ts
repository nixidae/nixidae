import type { BuildCounts, PhaseRow, Run, RunStatus } from '../types'

/** One line of `vivarium monitor --json`. */
export type Item = {
  event?: string
  run?: string
  text?: string
  phase?: string
  state?: string
  reason?: string
  passed?: string
  stopped?: string
  timed_out?: string
  built?: string
  builds?: string
  running?: string
  downloaded?: string
  downloads?: string
}

/** The counts a `building` or `builds` item carries, if it carries them. */
export const counts = (item: Item): BuildCounts | undefined => {
  if (item.builds === undefined) return undefined
  const n = (value: string | undefined): number => Number.parseInt(value ?? '0', 10) || 0
  return {
    built: n(item.built),
    builds: n(item.builds),
    running: n(item.running),
    downloaded: n(item.downloaded),
    downloads: n(item.downloads),
  }
}

/** `builds 3/10, 1 running · downloads 12/40`: only the kinds with work. */
export const progress = (c: BuildCounts): string =>
  [
    c.builds > 0 ? `builds ${c.built}/${c.builds}${c.running > 0 ? `, ${c.running} running` : ''}` : '',
    c.downloads > 0 ? `downloads ${c.downloaded}/${c.downloads}` : '',
  ]
    .filter(Boolean)
    .join(' · ')

const FINAL: ReadonlySet<RunStatus> = new Set(['passed', 'failed', 'stopped', 'timed out', 'gone'])

export const isFinal = (run: Run): boolean => FINAL.has(run.status)

export const basename = (path: string): string => path.replace(/\/+$/, '').split('/').pop() ?? path

export const absolute = (path: string, cwd: string): string =>
  path.startsWith('/') ? path : `${cwd.replace(/\/+$/, '')}/${path.replace(/^\.\//, '')}`

export const fresh = (out: string, cli: string[], phases: string[] = []): Run => ({
  out,
  id: basename(out),
  cli,
  status: 'waiting',
  phases: phases.map(name => ({ name, state: 'pending' })),
})

export const monitorArgv = (run: Run): string[] => [...run.cli, 'monitor', run.out, '--json', '--through-pauses']

export const ctlArgv = (run: Run, op: string): string[] => [...run.cli, 'ctl', '--out', run.out, op]

const withPhase = (phases: PhaseRow[], name: string, state: string): PhaseRow[] =>
  phases.some(p => p.name === name)
    ? phases.map(p => (p.name === name ? { ...p, state } : p))
    : [...phases, { name, state }]

/** The phases `run.json` names, in its order, with the states seen so far;
 * a phase seen and not named (a reload removed it) stays, last. */
export const merged = (named: string[], seen: PhaseRow[]): PhaseRow[] => [
  ...named.map(name => seen.find(p => p.name === name) ?? { name, state: 'pending' }),
  ...seen.filter(p => !named.includes(p.name)),
]

/** `run passed: boot passed, incr failed` to each phase's state. */
export const verdictPhases = (text: string): PhaseRow[] => {
  const at = text.indexOf(': ')
  if (at < 0) return []
  return text
    .slice(at + 2)
    .split(', ')
    .map(part => part.trim().split(' '))
    .filter(words => words.length === 2)
    .map(([name, state]) => ({ name: name as string, state: state as string }))
}

/** The run after one monitor item. */
export const apply = (run: Run, item: Item): Run => {
  const text = item.text ?? ''
  const next: Run = { ...run, last: text || run.last }
  const moving = isFinal(run) ? run.status : 'running'
  switch (item.event) {
    case 'building':
      return { ...next, status: isFinal(run) ? run.status : 'building', building: text, builds: counts(item) ?? run.builds }
    case 'builds':
      return {
        ...run,
        status: run.status === 'waiting' ? 'building' : run.status,
        builds: counts(item) ?? run.builds,
      }
    case 'live':
      return { ...run, status: run.status === 'waiting' || run.status === 'building' ? 'running' : run.status }
    case 'progress':
      if (!item.phase) return next
      return {
        ...next,
        status: run.status === 'paused' ? 'paused' : moving,
        phases: withPhase(run.phases, item.phase, item.state === 'started' ? 'running' : (item.state ?? 'running')),
      }
    case 'failed':
      return {
        ...next,
        status: run.status === 'paused' ? 'paused' : moving,
        phases: item.phase ? withPhase(run.phases, item.phase, 'failed') : run.phases,
        error: text,
      }
    case 'paused':
      return { ...next, status: 'paused', reason: item.reason ?? text }
    // An environment (`--hold`): every phase passed, the guests stay up until Stop.
    case 'ready':
      return { ...next, status: 'paused', reason: 'ready' }
    case 'resumed':
      return { ...next, status: moving, reason: undefined }
    case 'finished': {
      const status: RunStatus = item.timed_out === 'true' ? 'timed out' : item.stopped === 'true' ? 'stopped' : item.passed === 'true' ? 'passed' : 'failed'
      const given = verdictPhases(text)
      return { ...next, status, reason: undefined, phases: given.length > 0 ? given : run.phases }
    }
    case 'exited':
      return { ...next, status: isFinal(run) ? run.status : 'gone', error: isFinal(run) ? run.error : text }
    default:
      return next
  }
}

/** Whole lines from a stream of pieces: each call takes the pieces so far
 * and the buffer, and gives the lines and what is left. */
export const lines = (buffer: string, piece: string): { lines: string[]; rest: string } => {
  const all = (buffer + piece).split('\n')
  const rest = all.pop() ?? ''
  return { lines: all.filter(line => line.trim() !== ''), rest }
}

export const parseItem = (line: string): Item | undefined => parseObject(line) as Item | undefined

/** The `--out` of a `vivarium run ... --out O` command line, if it is one.
 * A shell variable in it is not followed: a hook cannot expand it. */
export const outOfCommand = (command: string): string | undefined => {
  if (!/\bvivarium\s+run\b/.test(command)) return undefined
  const found = /--out[= ](?:"([^"]+)"|'([^']+)'|(\S+))/.exec(command)
  const out = found ? (found[1] ?? found[2] ?? found[3]) : undefined
  return out === undefined || out.includes('$') ? undefined : out
}

/** The `out` and the CLI argv from the reply of the MCP server's `start`. */
export const startReply = (text: string): { out: string; cli: string[] } | undefined => {
  const reply = parseObject(text)
  if (!reply || typeof reply.out !== 'string' || typeof reply.monitor_all !== 'string') return undefined
  const argv = reply.monitor_all.split(/\s+/).filter(Boolean)
  const at = argv.indexOf('monitor')
  return at > 0 ? { out: reply.out, cli: argv.slice(0, at) } : undefined
}

const parseObject = (text: string): Record<string, unknown> | undefined => {
  try {
    const value: unknown = JSON.parse(text)
    return typeof value === 'object' && value !== null ? (value as Record<string, unknown>) : undefined
  } catch {
    return undefined
  }
}

export const summary = (run: Run): string => {
  const running = run.phases.find(p => p.state === 'running')
  switch (run.status) {
    case 'waiting':
      return 'waiting for the run'
    case 'building':
      return run.builds && run.builds.builds + run.builds.downloads > 0 ? `building: ${progress(run.builds)}` : 'building'
    case 'running':
      return running ? `running ${running.name}` : 'running'
    case 'paused':
      return `paused ${run.reason ?? ''}`.trim()
    default:
      return run.status
  }
}

/** Where a run is, coarse: its state and a pause's reason, not its phase
 * or its counts, so a transcript gets a handful of lines per run. */
const stage = (run: Run): string => (run.status === 'paused' ? `paused ${run.reason ?? ''}`.trim() : run.status)

/** The transcript line for a run that moved from `before` to `after`, or
 * nothing when its stage is the same. The verdict line carries the
 * run's own words; a run that died, its error. */
export const transition = (before: Run | undefined, after: Run): string | undefined => {
  const now = stage(after)
  if (after.status === 'waiting' || (before !== undefined && stage(before) === now)) return undefined
  const words =
    after.status === 'passed' || after.status === 'failed' || after.status === 'stopped' || after.status === 'timed out'
      ? (after.last ?? now)
      : after.status === 'gone'
        ? `gone${after.error ? `: ${after.error.split('\n')[0]}` : ''}`
        : now
  return `vivarium ${after.id}: ${words}`
}
