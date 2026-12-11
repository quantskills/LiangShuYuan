import { createHash } from 'node:crypto'
import { readFile, readdir, writeFile, rename } from 'node:fs/promises'
import { dirname, join, resolve } from 'node:path'

export const name = 'kelly-research-entry'
export const inject = ['quantSkillsSessions', 'subprocess']

const sha256 = bytes => createHash('sha256').update(bytes).digest('hex')
const timestamp = () => new Date().toISOString()

async function fileRecord(path) {
  const bytes = await readFile(path)
  return { path, bytes: bytes.length, sha256: sha256(bytes) }
}

async function checked(record) {
  const actual = await fileRecord(record.path)
  if (actual.sha256 !== record.sha256 || actual.bytes !== record.bytes) {
    throw new Error(`Input changed after preparation: ${record.path}`)
  }
}

async function runStep(ctx, request, script, args, logs) {
  const argv = [request.python, join(request.skill_root, 'scripts', script),
    '--root', request.skill_root, '--config', request.config, ...args]
  const capture = { maxBytes: 4 * 1024 * 1024 }
  const process = ctx.subprocess.spawn({
    argv, cwd: request.directory, graceMs: 1500, signal: AbortSignal.timeout(300_000),
    stdio: { stdin: 'ignore', stdout: capture, stderr: capture },
    env: { PYTHONUTF8: '1' },
  })
  const outcome = await process.done
  for (const name of ['stdout', 'stderr']) {
    const stream = process.collected[name].readFrom(0)
    if (stream.lossy) throw new Error(`${script} ${name} exceeded the log limit`)
    const path = join(request.directory, `${script}.${name}.log`)
    await writeFile(path, stream.text, { flag: 'wx', mode: 0o600 })
    logs.push(await fileRecord(path))
  }
  return { ...outcome, argv }
}

async function execute(ctx, requestPath) {
  const raw = await readFile(requestPath)
  const request = JSON.parse(raw)
  const root = dirname(requestPath)
  if (request.schema !== 1 || root !== request.directory ||
      request.config !== join(root, 'research-config.yaml') ||
      !['diagnostic', 'strict'].includes(request.mode)) throw new Error('Invalid research request')

  const receipt = {
    entry: 'QuantStudio/DSH profile overlay', started_at_utc: timestamp(),
    request_sha256: sha256(raw), overlay: await fileRecord(join(root, 'overlay.yaml')),
    session: null, status: 'failed', mode: request.mode, data_gate: null, host_pid: process.pid,
    audit_exit: null, engine_exit: null, commands: [], logs: [], artifacts: [],
  }
  await writeFile(join(root, 'started'), receipt.started_at_utc + '\n', { flag: 'wx', mode: 0o600 })

  try {
    const inputs = [...request.inputs, ...request.code, ...(request.scope ? [request.scope] : [])]
    for (const input of inputs) await checked(input)
    if (request.mode === 'diagnostic' && !request.scope) throw new Error('Missing diagnostic scope')
    receipt.session = await ctx.quantSkillsSessions.plainSessionCreate({
      sessionId: request.session_id, purpose: 'ordinary', cwd: root,
    })
    const audit = await runStep(ctx, request, 'audit_data.py', [], receipt.logs)
    receipt.commands.push(audit.argv)
    receipt.audit_exit = audit.exitCode
    receipt.data_gate = ({ 0: 'PASS', 1: 'PARTIAL', 2: 'FAIL', 3: 'ERROR' })[audit.exitCode] ?? 'ERROR'
    if (audit.exitCode === 0 || (audit.exitCode === 1 && request.mode === 'diagnostic')) {
      const engine = await runStep(ctx, request, 'run.py', ['--freeze-baseline'], receipt.logs)
      receipt.commands.push(engine.argv)
      receipt.engine_exit = engine.exitCode
      const directory = join(root, 'research')
      const entries = await readdir(directory, { withFileTypes: true })
      for (const entry of entries.filter(entry => entry.isFile()).sort((a, b) => a.name.localeCompare(b.name))) {
        receipt.artifacts.push(await fileRecord(join(directory, entry.name)))
      }
      if (engine.exitCode === 0) {
        const outputs = ['research/io_index.json', 'research/metrics.csv', 'research/conclusion.md']
        receipt.platform_outputs = await ctx.quantSkillsSessions.resultPrepare({
          sessionId: receipt.session.sessionId, paths: outputs,
        })
        receipt.status = request.mode === 'diagnostic' ? 'diagnostic_completed' : 'research_completed'
      }
    } else {
      receipt.status = 'audit_rejected'
    }
    for (const input of inputs) await checked(input)
  } catch (error) {
    receipt.status = 'failed'
    receipt.error = error instanceof Error ? error.message : String(error)
  }
  receipt.ended_at_utc = timestamp()
  const temp = join(root, '.platform-receipt.tmp')
  await writeFile(temp, JSON.stringify(receipt, null, 2) + '\n', { flag: 'wx', mode: 0o600 })
  await rename(temp, join(root, 'platform-receipt.json'))
  console.log(`[Kelly] ${request.session_id} ${receipt.status} gate=${receipt.data_gate}`)
}

export function apply(ctx, config) {
  void execute(ctx, resolve(config.request)).catch(error => {
    console.error(`[Kelly] QuantStudio research overlay: ${error.message}`)
  })
}
