/** Build helpers for independently published PandaAI DSH packages. */

import { readFile } from 'node:fs/promises'
import { Buffer } from 'node:buffer'
import { dirname, extname, resolve } from 'node:path'
import type { Plugin, UserConfig } from 'tsdown'

const INLINE_CSS_PREFIX = '\0pandaai-inline-style:'
const INLINE_CSS_QUERY = '?inline'
const INLINE_ASSET_QUERY = '?data-url'

const CLIENT_EXTERNALS = new Set([
  'react',
  'react/jsx-runtime',
  'react-dom',
  'react-dom/client',
  '@deepseek-ai/cordis',
  '@deepseek-ai/dsh-client-runtime/client',
  '@deepseek-ai/dsh-client-ui-primitives',
  '@deepseek-ai/dsh-client-ui-slots',
])

export interface DshClientPackageOptions {
  /** Package id used by the DSH browser module table. */
  id: string
  /** Additional exact module-table requests declared by dsh.client.external. */
  external?: readonly string[]
  /** Browser entry, relative to the package root. */
  clientEntry?: string
  /** Also emit an importable ESM browser entry for Suite composition. */
  sourceEntry?: string
}

function inlineCssPlugin(): Plugin {
  return {
    name: 'pandaai-inline-css',
    resolveId(source, importer) {
      if (!source.endsWith(INLINE_CSS_QUERY) || importer === undefined) return null
      const file = resolve(dirname(importer), source.slice(0, -INLINE_CSS_QUERY.length))
      return `${INLINE_CSS_PREFIX}${Buffer.from(file).toString('base64url')}`
    },
    async load(id) {
      if (!id.startsWith(INLINE_CSS_PREFIX)) return null
      const file = Buffer.from(id.slice(INLINE_CSS_PREFIX.length), 'base64url').toString('utf8')
      this.addWatchFile(file)
      return `export default ${JSON.stringify(await readFile(file, 'utf8'))};`
    },
  }
}

/** Inline small package-owned binary artwork into the browser bundle as a data URL. */
function inlineAssetPlugin(): Plugin {
  return {
    name: 'pandaai-inline-asset-data-url',
    resolveId(source, importer) {
      if (!source.endsWith(INLINE_ASSET_QUERY) || importer === undefined) return null
      const file = resolve(dirname(importer), source.slice(0, -INLINE_ASSET_QUERY.length))
      return `${INLINE_ASSET_QUERY}:${Buffer.from(file).toString('base64url')}`
    },
    async load(id) {
      if (!id.startsWith(`${INLINE_ASSET_QUERY}:`)) return null
      const file = Buffer.from(id.slice(`${INLINE_ASSET_QUERY}:`.length), 'base64url').toString('utf8')
      this.addWatchFile(file)
      const mime = extname(file).toLowerCase() === '.svg' ? 'image/svg+xml' : 'image/webp'
      const data = (await readFile(file)).toString('base64')
      return `export default ${JSON.stringify(`data:${mime};base64,${data}`)};`
    },
  }
}

function nodeConfig(): UserConfig {
  return {
    name: 'pandaai-host',
    entry: { index: 'src/index.ts' },
    outDir: 'lib',
    format: 'esm',
    platform: 'node',
    target: 'es2024',
    dts: false,
    sourcemap: true,
    clean: false,
    outputOptions: {
      entryFileNames: 'index.js',
    },
    deps: {
      neverBundle: source => source.startsWith('@deepseek-ai/')
        || source.startsWith('@modelcontextprotocol/')
        || source.startsWith('@panda-ai/'),
    },
  }
}

/** Build a Host entry plus a DSH lazy-CJS browser module. */
export function dshClientPackage(options: DshClientPackageOptions): UserConfig[] {
  const requested = new Set([...CLIENT_EXTERNALS, ...(options.external ?? [])])
  const configs: UserConfig[] = [
    nodeConfig(),
    {
      name: `${options.id}/client`,
      entry: { client: options.clientEntry ?? 'src/client/index.ts' },
      outDir: 'lib',
      format: 'cjs',
      platform: 'browser',
      target: 'es2024',
      dts: false,
      sourcemap: true,
      clean: false,
      deps: {
        neverBundle: source => requested.has(source),
        alwaysBundle: source => !requested.has(source),
      },
      define: {
        'process.env.NODE_ENV': JSON.stringify(process.env.NODE_ENV ?? 'production'),
        'process.env.DSH_CLIENT_BUILD_PROFILE': JSON.stringify(process.env.DSH_CLIENT_BUILD_PROFILE ?? 'official'),
      },
      plugins: [inlineCssPlugin(), inlineAssetPlugin()],
      outputOptions: {
        entryFileNames: 'client.js',
        banner: `window.__ModuleLoader__.load({ id: ${JSON.stringify(options.id)}, factory: (require) => {`,
        footer: 'return module.exports; } });',
        intro: 'var module = { exports: {} }; var exports = module.exports;',
      },
    },
  ]
  if (options.sourceEntry !== undefined) {
    configs.push({
      name: `${options.id}/client-source`,
      entry: { 'client-source': options.sourceEntry },
      outDir: 'lib',
      format: 'esm',
      platform: 'browser',
      target: 'es2024',
      dts: false,
      sourcemap: true,
      clean: false,
      deps: {
        neverBundle: source => requested.has(source),
        alwaysBundle: source => !requested.has(source),
      },
      define: {
        'process.env.NODE_ENV': JSON.stringify(process.env.NODE_ENV ?? 'production'),
        'process.env.DSH_CLIENT_BUILD_PROFILE': JSON.stringify(process.env.DSH_CLIENT_BUILD_PROFILE ?? 'official'),
      },
      plugins: [inlineCssPlugin(), inlineAssetPlugin()],
      outputOptions: {
        entryFileNames: 'client-source.js',
      },
    })
  }
  return configs
}

/** Build a plain ESM library package. */
export function nodeLibrary(): UserConfig {
  return {
    ...nodeConfig(),
    name: 'pandaai-library',
  }
}
