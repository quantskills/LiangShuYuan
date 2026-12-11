import { mkdirSync, rmSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { join, resolve } from 'node:path'

const root = resolve(import.meta.dirname, '..')
const destination = join(root, 'dist', 'packs')
const packages = ['connect', 'data', 'data-view', 'experience', 'research', 'suite']
const pnpm = process.env.PNPM_BIN || (process.platform === 'win32' ? 'pnpm.cmd' : 'pnpm')

rmSync(destination, { recursive: true, force: true })
mkdirSync(destination, { recursive: true })
for (const directory of packages) {
  execFileSync(pnpm, ['--dir', join(root, 'packages', directory), 'pack', '--pack-destination', destination], { stdio: 'inherit' })
}
process.stdout.write(`Packed ${packages.length} PandaAI packages into ${destination}\n`)
