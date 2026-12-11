import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'

const root = resolve(import.meta.dirname, '..')
const virtualStore = join(root, 'node_modules/.pnpm')
if (!existsSync(virtualStore)) throw new Error('node_modules/.pnpm is missing; run pnpm install first')

const packages = new Map()
function addManifest(path) {
  if (!existsSync(path)) return
  const manifest = JSON.parse(readFileSync(path, 'utf8'))
  if (typeof manifest.name !== 'string' || typeof manifest.version !== 'string') return
  packages.set(`${manifest.name}@${manifest.version}`, {
    name: manifest.name,
    version: manifest.version,
    license: typeof manifest.license === 'string' ? manifest.license : 'UNKNOWN',
    ...(typeof manifest.homepage === 'string' ? { homepage: manifest.homepage } : {}),
    ...(typeof manifest.repository === 'string'
      ? { repository: manifest.repository }
      : typeof manifest.repository?.url === 'string' ? { repository: manifest.repository.url } : {}),
  })
}

for (const storeEntry of readdirSync(virtualStore, { withFileTypes: true })) {
  if (!storeEntry.isDirectory() || storeEntry.name === 'node_modules') continue
  const modules = join(virtualStore, storeEntry.name, 'node_modules')
  if (!existsSync(modules)) continue
  for (const entry of readdirSync(modules, { withFileTypes: true })) {
    if (!entry.isDirectory()) continue
    if (entry.name.startsWith('@')) {
      const scope = join(modules, entry.name)
      for (const child of readdirSync(scope, { withFileTypes: true })) {
        if (child.isDirectory()) addManifest(join(scope, child.name, 'package.json'))
      }
    } else {
      addManifest(join(modules, entry.name, 'package.json'))
    }
  }
}

const inventory = [...packages.values()].sort((a, b) => `${a.name}@${a.version}`.localeCompare(`${b.name}@${b.version}`))
const timestamp = new Date(Number(process.env.SOURCE_DATE_EPOCH ?? Date.now()) * (process.env.SOURCE_DATE_EPOCH === undefined ? 1 : 1_000)).toISOString()
const licenses = {
  generatedAt: timestamp,
  scope: 'installed dependency inventory (production, peer, optional, and development packages)',
  packageCount: inventory.length,
  packages: inventory,
}
const sbom = {
  bomFormat: 'CycloneDX', specVersion: '1.5', version: 1,
  metadata: { timestamp, component: { type: 'application', name: 'PandaAI for DeepSeek Harness', version: '0.1.0' } },
  components: inventory.map(item => ({
    type: 'library', name: item.name, version: item.version,
    licenses: [{ license: { name: item.license } }],
    purl: `pkg:npm/${item.name.startsWith('@') ? item.name.replace('/', '%2F') : item.name}@${item.version}`,
  })),
}
writeFileSync(join(root, 'docs/dependency-licenses.json'), `${JSON.stringify(licenses, null, 2)}\n`)
writeFileSync(join(root, 'docs/sbom.cdx.json'), `${JSON.stringify(sbom, null, 2)}\n`)
process.stdout.write(`Wrote dependency license report and ${inventory.length}-component CycloneDX SBOM.\n`)
