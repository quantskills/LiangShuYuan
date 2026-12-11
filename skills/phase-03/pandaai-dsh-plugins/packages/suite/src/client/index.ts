/** Sidebar gate for the PandaAI Suite's opt-in browser layer. */
import { createElement, useEffect, useState } from 'react'
import type { ClientContext } from '@deepseek-ai/dsh-client-runtime/client'
import type { ConnectionHandle } from '@deepseek-ai/dsh-client-connection/client'
import type {} from '@deepseek-ai/dsh-client-ui-sidebar/client'
import type {} from '@deepseek-ai/dsh-client-ui-theme/client'
import { apply as applyConnect } from '@panda-ai/dsh-connect/client-source'
import { apply as applyDataView } from '@panda-ai/dsh-data-view/client-source'
import { apply as applyExperience } from '@panda-ai/dsh-experience/client-source'
import { apply as applyResearch } from '@panda-ai/dsh-research/client-source'
import { PANDAAI_SUITE_CHANNEL } from '../constants'
import styles from './styles.css?inline'

export const inject = ['slots', 'theme', 'connection']

type EntryState = 'idle' | 'activating' | 'active' | 'deactivating' | 'activate-error' | 'deactivate-error'

const FEATURE_CLIENT_PLUGIN = {
  name: 'pandaai-suite-features',
  inject: ['slots', 'theme', 'connection'],
  apply(ctx: ClientContext): void {
    applyConnect(ctx)
    applyDataView(ctx)
    applyExperience(ctx)
    applyResearch(ctx)
  },
}

function isActive(value: unknown): boolean {
  return typeof value === 'object' && value !== null
    && (value as { active?: unknown }).active === true
}

/** Register the one additive sidebar entry and the gated feature fiber. */
export function apply(ctx: ClientContext): void {
  const { rpc } = ctx.get('connection') as unknown as ConnectionHandle
  let featureFiber: ReturnType<ClientContext['plugin']> | undefined
  let featureTask: Promise<void> | undefined

  const mountFeatures = async (): Promise<void> => {
    if (featureFiber !== undefined) {
      const fiber = featureFiber
      try {
        await fiber.await()
        return
      } catch (error) {
        // A failed Fiber cannot be awaited successfully on retry. Remove the
        // stale handle so the next click creates a fresh feature Fiber.
        if (featureFiber === fiber) featureFiber = undefined
        try {
          await fiber.dispose()
        } catch {
          // Preserve the original mount error as the actionable failure.
        }
        throw error
      }
    }
    if (featureTask !== undefined) return featureTask
    featureTask = (async () => {
      const fiber = ctx.plugin(FEATURE_CLIENT_PLUGIN)
      featureFiber = fiber
      try {
        await fiber.await()
      } catch (error) {
        if (featureFiber === fiber) featureFiber = undefined
        try {
          await fiber.dispose()
        } catch {
          // Preserve the original mount error as the actionable failure.
        }
        throw error
      }
    })().finally(() => { featureTask = undefined })
    return featureTask
  }

  const unmountFeatures = async (): Promise<void> => {
    let taskError: unknown
    if (featureTask !== undefined) {
      try {
        await featureTask
      } catch (error) {
        taskError = error
      }
    }
    const fiber = featureFiber
    featureFiber = undefined
    if (fiber !== undefined) await fiber.dispose()
    if (taskError !== undefined) throw taskError
  }

  const activateFromHost = async (): Promise<void> => {
    const result = await rpc.call(PANDAAI_SUITE_CHANNEL, 'activate', {})
    if (!result.ok) throw new Error(result.error.message)
    await mountFeatures()
  }

  const deactivateFromHost = async (): Promise<void> => {
    // Remove the browser-side occupants first. If Host refuses the transition,
    // restore them so a transient RPC failure does not leave a half-on state.
    await unmountFeatures()
    const result = await rpc.call(PANDAAI_SUITE_CHANNEL, 'deactivate', {})
    if (!result.ok) {
      await mountFeatures()
      throw new Error(result.error.message)
    }
  }

  ctx.effect(() => {
    const tag = document.createElement('style')
    tag.dataset.pandaaiPlugin = '@panda-ai/dsh-suite'
    tag.textContent = styles
    document.head.append(tag)
    return () => { tag.remove() }
  }, 'pandaai-suite: styles')

  const Entry = ({ wide }: { wide: boolean }) => {
    const [state, setState] = useState<EntryState>('idle')

    useEffect(() => {
      let disposed = false
      void rpc.call(PANDAAI_SUITE_CHANNEL, 'status', {}).then(result => {
        if (disposed || !result.ok || !isActive(result.value)) return
        return mountFeatures().then(() => {
          if (!disposed) setState('active')
        })
      }).catch(() => {
        // Status is advisory. The entry remains usable and the click path
        // reports the actionable transition error.
      })
      return () => { disposed = true }
    }, [])

    const activating = state === 'activating'
    const deactivating = state === 'deactivating'
    const active = state === 'active' || state === 'deactivate-error'
    const busy = activating || deactivating
    const compactLabel = active ? '×' : '✦'
    const label = active
      ? state === 'deactivate-error' ? '重试关闭 PandaAI' : '关闭 PandaAI'
      : activating ? '正在启用…'
        : deactivating ? '正在关闭…'
          : state === 'activate-error' ? '重试启用 PandaAI' : '启用 PandaAI'
    return createElement('button', {
      type: 'button',
      className: `pandaai-suite-entry${wide ? '' : ' pandaai-suite-entry-collapsed'}`,
      'aria-label': label,
      'aria-busy': busy,
      title: wide ? undefined : label,
      disabled: busy,
      onClick: () => {
        if (active) {
          setState('deactivating')
          void deactivateFromHost().then(() => { setState('idle') }).catch(() => { setState('deactivate-error') })
        } else {
          setState('activating')
          void activateFromHost().then(() => { setState('active') }).catch(() => { setState('activate-error') })
        }
      },
    },
    createElement('span', { className: 'pandaai-suite-entry-mark', 'aria-hidden': 'true' }, compactLabel),
    wide ? createElement('span', { className: 'pandaai-suite-entry-label' }, label) : null)
  }

  ctx.effect(() => ctx.slots.register({
    name: 'sidebar.footer.action',
    id: 'pandaai-suite',
    order: 0,
  }, props => createElement(Entry, { wide: props.wide })), 'pandaai-suite: sidebar entry')
}
