// @vitest-environment jsdom

import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { apply } from '../src/client/index'

afterEach(() => { cleanup(); vi.restoreAllMocks() })

function harness(options: { firstMountFails?: boolean } = {}) {
  let entry: (props: { wide: boolean }) => ReactNode
  let active = false
  let mountAttempts = 0
  const dispose = vi.fn(async () => {})
  const plugin = vi.fn(() => {
    mountAttempts += 1
    return {
      await: vi.fn(async () => {
        if (options.firstMountFails === true && mountAttempts === 1) throw new Error('feature mount failed')
      }),
      dispose,
    }
  })
  const rpc = {
    call: vi.fn(async (_channel: string, endpoint: string) => {
      if (endpoint === 'status') return { ok: true, value: { active } }
      if (endpoint === 'activate') {
        active = true
        return { ok: true, value: { active } }
      }
      if (endpoint === 'deactivate') {
        active = false
        return { ok: true, value: { active } }
      }
      throw new Error(`unexpected endpoint: ${endpoint}`)
    }),
  }
  const ctx = {
    get: () => ({ rpc }),
    effect: (effect: () => unknown) => effect(),
    plugin,
    slots: {
      register: vi.fn((options: { name: string }, render: (props: { wide: boolean }) => ReactNode) => {
        if (options.name === 'sidebar.footer.action') entry = render
        return () => {}
      }),
    },
  }
  apply(ctx as never)
  return { entry: (props: { wide: boolean }) => entry(props), rpc, plugin, dispose }
}

describe('PandaAI Suite sidebar gate', () => {
  it('cleans a failed client Fiber so retry creates a fresh one', async () => {
    const b = harness({ firstMountFails: true })
    render(b.entry({ wide: true }) as never)

    fireEvent.click(screen.getByRole('button', { name: '启用 PandaAI' }))
    await screen.findByRole('button', { name: '重试启用 PandaAI' })
    fireEvent.click(screen.getByRole('button', { name: '重试启用 PandaAI' }))

    await screen.findByRole('button', { name: '关闭 PandaAI' })
    expect(b.plugin).toHaveBeenCalledTimes(2)
    expect(b.dispose).toHaveBeenCalledTimes(1)
  })

  it('disposes the client Fiber and disables Host features when closed', async () => {
    const b = harness()
    render(b.entry({ wide: true }) as never)

    fireEvent.click(screen.getByRole('button', { name: '启用 PandaAI' }))
    await screen.findByRole('button', { name: '关闭 PandaAI' })
    fireEvent.click(screen.getByRole('button', { name: '关闭 PandaAI' }))

    await waitFor(() => { expect(screen.getByRole('button', { name: '启用 PandaAI' })).toBeTruthy() })
    expect(b.dispose).toHaveBeenCalledTimes(1)
    expect(b.rpc.call).toHaveBeenCalledWith('/pandaai-suite', 'deactivate', {})
  })
})
