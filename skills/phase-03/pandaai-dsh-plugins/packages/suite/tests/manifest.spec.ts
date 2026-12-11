import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const root = resolve(import.meta.dirname, '../../..')
const packages = ['connect', 'data', 'data-view', 'experience', 'research'] as const

describe('PandaAI plugin manifests', () => {
  it('brands and versions every visible plugin consistently', () => {
    for (const directory of packages) {
      const manifest = JSON.parse(readFileSync(resolve(root, 'packages', directory, 'package.json'), 'utf8')) as { displayName?: string; version?: string; dsh?: unknown }
      expect(manifest.displayName).toMatch(/^PandaAI /u)
      expect(manifest.version).toBe('0.1.0')
      expect(manifest.dsh).toBeDefined()
    }
  })

  it('assembles all five plugins exactly once in dependency order', () => {
    const patch = readFileSync(resolve(root, 'packages/suite/cordis.patch.yml'), 'utf8')
    const names = [...patch.matchAll(/name: '(@panda-ai\/[^']+)'/gu)].map(match => match[1])
    expect(names).toEqual([
      '@panda-ai/dsh-suite',
      '@panda-ai/dsh-connect', '@panda-ai/dsh-data', '@panda-ai/dsh-data-view',
      '@panda-ai/dsh-experience', '@panda-ai/dsh-research',
    ])
    expect(patch.match(/disabled: true/gu)).toHaveLength(6)
    expect(patch).toContain("id: pandaai-suite-controller\n        name: '@panda-ai/dsh-suite'")
    expect(readFileSync(resolve(root, 'packages/suite/src/index.ts'), 'utf8')).toContain("endpoint === 'deactivate'")
  })

  it('makes Connect, Data, and Data View independently installable', () => {
    const namesFrom = (directory: string) => {
      const patch = readFileSync(resolve(root, 'packages', directory, 'cordis.patch.yml'), 'utf8')
      return [...patch.matchAll(/name: '([^']+)'/gu)].map(match => match[1])
    }
    expect(namesFrom('connect')).toEqual([
      '@deepseek-ai/dsh-authorization', '@panda-ai/dsh-connect',
    ])
    expect(namesFrom('data')).toEqual([
      '@deepseek-ai/dsh-authorization', '@panda-ai/dsh-connect', '@panda-ai/dsh-data',
    ])
    expect(namesFrom('data-view')).toEqual([
      '@deepseek-ai/dsh-authorization', '@panda-ai/dsh-connect', '@panda-ai/dsh-data', '@panda-ai/dsh-data-view',
    ])
  })

  it('keeps the plaintext local credential filename ignored', () => {
    const ignore = readFileSync(resolve(root, '.gitignore'), 'utf8')
    expect(ignore).toContain('local/*.local.json')
    expect(ignore).toContain('user.json')
  })

  it('publishes a browser entry without exposing the feature bundles as Suite rows', () => {
    const suite = JSON.parse(readFileSync(resolve(root, 'packages/suite/package.json'), 'utf8')) as {
      exports?: Record<string, unknown>
      dsh?: { client?: { platform?: string } }
    }
    expect(suite.exports?.['./client']).toBeDefined()
    expect(suite.dsh?.client?.platform).toBe('web')
    for (const directory of ['connect', 'data-view', 'experience', 'research']) {
      const manifest = JSON.parse(readFileSync(resolve(root, 'packages', directory, 'package.json'), 'utf8')) as { exports?: Record<string, unknown> }
      expect(manifest.exports?.['./client-source']).toBeDefined()
    }
  })

  it('uses the DSH label palette for Connect light-mode copy', () => {
    const styles = readFileSync(resolve(root, 'packages/connect/src/client/styles.css'), 'utf8')
    expect(styles).toContain('--dsw-alias-label-primary')
    expect(styles).toContain('--dsw-alias-label-secondary')
    expect(styles).not.toContain('--dsw-alias-content-primary')
    expect(styles).not.toContain('--dsw-alias-content-secondary')
  })
})
