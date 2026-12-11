import { existsSync, readFileSync, readdirSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { join, relative, resolve } from 'node:path'

const root = resolve(import.meta.dirname, '..')
const packageDirs = ['connect', 'data', 'data-view', 'experience', 'research', 'suite']
const sourceExtensions = new Set(['.ts', '.tsx', '.js', '.mjs', '.json', '.md', '.yml', '.yaml', '.css'])
const errors = []

function fail(message) { errors.push(message) }
function extension(path) { const index = path.lastIndexOf('.'); return index < 0 ? '' : path.slice(index) }

function walk(directory) {
  const files = []
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    if (['.git', '.venv', 'node_modules', 'lib', 'dist', 'coverage'].includes(entry.name)) continue
    const path = join(directory, entry.name)
    if (entry.isDirectory()) files.push(...walk(path))
    else files.push(path)
  }
  return files
}

for (const file of walk(root)) {
  if (!sourceExtensions.has(extension(file))) continue
  const text = readFileSync(file, 'utf8')
  const label = relative(root, file)
  if (!text.endsWith('\n')) fail(`${label}: missing final newline`)
  const trailing = text.split('\n').find(line => /[\t ]+$/u.test(line) && !(extension(file) === '.md' && line.endsWith('  ') && !line.endsWith('   ')))
  if (trailing !== undefined) fail(`${label}: trailing whitespace`)
  if (text.includes('\r\n')) fail(`${label}: CRLF is not allowed`)
}

if (!process.argv.includes('--format-only')) {
  for (const directory of packageDirs) {
    const path = join(root, 'packages', directory, 'package.json')
    const manifest = JSON.parse(readFileSync(path, 'utf8'))
    if (manifest.version !== '0.1.0') fail(`${directory}: version must be 0.1.0`)
    if (!String(manifest.displayName ?? '').startsWith('PandaAI ')) fail(`${directory}: displayName must start with PandaAI`)
    if (manifest.engines?.node !== '^22.19.0 || >=24.0.0') fail(`${directory}: Node engine drift`)
    for (const [name, range] of Object.entries(manifest.dependencies ?? {})) {
      if (name.startsWith('@panda-ai/') && range !== 'workspace:0.1.0') fail(`${directory}: ${name} must use workspace:0.1.0`)
    }
    for (const [name, range] of Object.entries(manifest.peerDependencies ?? {})) {
      if (name.startsWith('@deepseek-ai/dsh-') && range !== '0.1.1-rc.2') fail(`${directory}: ${name} must pin DSH 0.1.1-rc.2`)
    }
  }
  const suite = readFileSync(join(root, 'packages/suite/cordis.patch.yml'), 'utf8')
  const plugins = [...suite.matchAll(/name: '(@panda-ai\/[^']+)'/gu)].map(match => match[1])
  const expected = ['@panda-ai/dsh-suite', '@panda-ai/dsh-connect', '@panda-ai/dsh-data', '@panda-ai/dsh-data-view', '@panda-ai/dsh-experience', '@panda-ai/dsh-research']
  if (JSON.stringify(plugins) !== JSON.stringify(expected)) fail('suite: plugin order or membership drift')

  const credential = join(root, 'local/pandadata-credentials.local.json')
  if (existsSync(credential)) {
    try { execFileSync('git', ['check-ignore', '-q', credential], { cwd: root }) }
    catch { fail('local/pandadata-credentials.local.json must be ignored by git') }
  }
  for (const required of ['README.md', 'README.zh.md', 'SECURITY.md', 'CHANGELOG.md', 'docs/install.zh.md', 'docs/architecture.zh.md', 'docs/compatibility/0.1.0.md', 'docs/acceptance-0.1.0-rc.md']) {
    if (!existsSync(join(root, required))) fail(`missing required release document: ${required}`)
  }
}

if (errors.length > 0) {
  process.stderr.write(`${errors.map(error => `- ${error}`).join('\n')}\n`)
  process.exitCode = 1
} else {
  process.stdout.write(`PandaAI source checks passed (${packageDirs.length} packages).\n`)
}
