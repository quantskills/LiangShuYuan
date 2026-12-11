/** PandaAI Suite: an opt-in gate for the five PandaAI feature plugins. */
import type { Context } from '@deepseek-ai/cordis'
import type {} from '@deepseek-ai/cordis-plugin-loader'
import type {} from '@deepseek-ai/dsh-client-connection'
import { PANDAAI_SUITE_CHANNEL } from './constants'

export const name = 'pandaai-suite'
export const inject = ['connection', 'loader']

export { PANDAAI_SUITE_CHANNEL }

/** The five user-facing feature entries, in dependency order. */
export const PANDAAI_SUITE_FEATURE_IDS = Object.freeze([
  '@panda-ai/dsh-connect', '@panda-ai/dsh-data', '@panda-ai/dsh-data-view',
  '@panda-ai/dsh-experience', '@panda-ai/dsh-research',
])

/** Loader rows gated by the Suite; authorization is an internal dependency. */
export const PANDAAI_SUITE_ENTRY_IDS = Object.freeze([
  'pandaai-authorization', 'pandaai-connect', 'pandaai-data', 'pandaai-data-view',
  'pandaai-experience', 'pandaai-research',
])

export interface PandaAISuiteStatus {
  active: boolean
  features: readonly string[]
}

function entriesFor(ctx: Context) {
  const byId = new Map([...ctx.loader.entries()].map(entry => [entry.options.id, entry]))
  return PANDAAI_SUITE_ENTRY_IDS.map(id => {
    const entry = byId.get(id)
    if (entry === undefined) throw new Error(`PandaAI Suite entry is missing: ${id}`)
    return entry
  })
}

function statusOf(ctx: Context): PandaAISuiteStatus {
  const entries = entriesFor(ctx)
  return {
    active: entries.every(entry => !entry.disabled),
    features: [...PANDAAI_SUITE_FEATURE_IDS],
  }
}

async function enableAll(ctx: Context): Promise<void> {
  const enabled = [] as ReturnType<typeof entriesFor>
  try {
    for (const entry of entriesFor(ctx)) {
      if (entry.disabled) {
        await ctx.loader.update(entry.id, { disabled: false })
        enabled.push(entry)
      }
    }
  } catch (error) {
    const rollbackErrors: unknown[] = []
    for (const entry of [...enabled].reverse()) {
      try {
        await ctx.loader.update(entry.id, { disabled: true })
      } catch (rollbackError) {
        rollbackErrors.push(rollbackError)
      }
    }
    if (rollbackErrors.length > 0) {
      throw new AggregateError([error, ...rollbackErrors], 'PandaAI Suite activation rollback failed')
    }
    throw error
  }
}

async function disableAll(ctx: Context): Promise<void> {
  const disabled = [] as ReturnType<typeof entriesFor>
  try {
    for (const entry of [...entriesFor(ctx)].reverse()) {
      if (!entry.disabled) {
        await ctx.loader.update(entry.id, { disabled: true })
        disabled.push(entry)
      }
    }
  } catch (error) {
    const rollbackErrors: unknown[] = []
    for (const entry of disabled) {
      try {
        await ctx.loader.update(entry.id, { disabled: false })
      } catch (rollbackError) {
        rollbackErrors.push(rollbackError)
      }
    }
    if (rollbackErrors.length > 0) {
      throw new AggregateError([error, ...rollbackErrors], 'PandaAI Suite deactivation rollback failed')
    }
    throw error
  }
}

/** Keep activation and deactivation single-flight when two browser tabs click at once. */
export function apply(ctx: Context): void {
  let transition: Promise<void> | undefined
  const runTransition = (operation: () => Promise<void>): Promise<void> => {
    if (transition !== undefined) return transition
    transition = operation().finally(() => { transition = undefined })
    return transition
  }
  const dispose = ctx.connection.rpc.handle(PANDAAI_SUITE_CHANNEL, async endpoint => {
    try {
      if (endpoint === 'status') return { ok: true, value: statusOf(ctx) }
      if (endpoint === 'activate') {
        await runTransition(() => enableAll(ctx))
        return { ok: true, value: statusOf(ctx) }
      }
      if (endpoint === 'deactivate') {
        await runTransition(() => disableAll(ctx))
        return { ok: true, value: statusOf(ctx) }
      }
      return {
        ok: false,
        error: {
          code: 'bad-request',
          message: `unknown PandaAI Suite endpoint: ${endpoint}`,
          details: { issues: [] },
        },
      }
    } catch (error) {
      return {
        ok: false,
        error: {
          code: 'internal',
          message: error instanceof Error ? error.message.slice(0, 240) : String(error).slice(0, 240),
          details: {},
        },
      }
    }
  }, { authority: 'loopback' })
  ctx.effect(() => dispose, 'pandaai-suite: activation RPC')
}
