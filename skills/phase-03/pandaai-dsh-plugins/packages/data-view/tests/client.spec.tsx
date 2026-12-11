// @vitest-environment jsdom

import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { ToolCallBlock } from '@deepseek-ai/dsh-client-runtime/client'
import { DataViewSettings } from '../src/client/DataViewSettings.js'
import { PandaDataToolView } from '../src/client/PandaDataToolView.js'

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers() })

function block(): ToolCallBlock {
  const rows = Array.from({ length: 60 }, (_, index) => ({ date: `202501${String(index + 1).padStart(2, '0')}`, close: 60 - index, symbol: `000${index}.SZ` }))
  return {
    kind: 'tool-result', callId: 'c1', seq: 1, time: 1, callTime: 1,
    call: { name: 'mcp__pandadata__call_pandadata', argsRaw: '{"method":"get_stock_daily"}' },
    content: [{ type: 'text', text: JSON.stringify(rows) }], isError: false, callView: null, resultView: null, subCalls: [],
    meta: { kind: 'pandaai-data', preview: { data: rows }, rowCount: 205, truncated: true, provenance: { provider: 'PandaData', method: 'get_stock_daily', parameters: { symbol: '000001.SZ' }, retrievedAt: '2025-01-01T00:00:00Z', asOf: '20250160', resultRef: 'sha256:abc', warnings: [] } },
  } as unknown as ToolCallBlock
}

describe('PandaAI Data View client', () => {
  it('renders diagnostics and reconnects', async () => {
    const rpc = { call: vi.fn(async () => ({ ok: true, value: { state: 'disconnected', toolCount: 0, tools: [] } })) }
    render(<DataViewSettings rpc={rpc as never} />)
    await screen.findByText('尚未连接')
    fireEvent.click(screen.getByRole('button', { name: '重新连接' }))
    await waitFor(() => { expect(rpc.call).toHaveBeenCalledWith('/pandaai-data', 'reconnect', {}) })
  })

  it('paginates, sorts, hides columns, and saves a traceable preview to Research', async () => {
    const rpc = {
      call: vi.fn(async (_channel: string, endpoint: string) => {
        if (endpoint === 'list') return { ok: true, value: [{ id: 'n1', title: '银行研究' }] }
        if (endpoint === 'save-dataset') return { ok: true, value: { id: 'n1' } }
        throw new Error(`unexpected ${endpoint}`)
      }),
    }
    render(<PandaDataToolView toolName="mcp__pandadata__call_pandadata" block={block()} rpc={rpc as never} />)
    expect(document.querySelector('.pandaai-data-tool>summary>span img')?.getAttribute('src')).toMatch(/^data:image\/svg\+xml(?:;base64,|,)/u)
    expect(screen.getByText(/205 行/u)).toBeTruthy()
    expect(screen.getByText('2025-01-01')).toBeTruthy()
    expect(screen.queryByText('2025-01-60')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: '下一页' }))
    expect(screen.getByText('2025-01-60')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: /^close/u }))
    expect(screen.getByRole('columnheader', { name: /close/u }).getAttribute('aria-sort')).toBe('ascending')
    fireEvent.click(screen.getByText('列显示'))
    fireEvent.click(screen.getByRole('checkbox', { name: 'symbol' }))
    expect(screen.queryByRole('columnheader', { name: 'symbol' })).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: '保存到 Research' }))
    await screen.findByRole('combobox', { name: 'PandaAI Research 工作区' })
    expect(within(screen.getByRole('combobox')).getByText('银行研究')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '确认保存' }))
    await screen.findByText('已保存到 PandaAI Research。')
    const save = rpc.call.mock.calls.find(call => call[1] === 'save-dataset')
    expect(save?.[2]).toMatchObject({ id: 'n1', provider: 'PandaData', method: 'get_stock_daily', kind: 'source' })
    expect((save?.[2] as { warnings: string[] }).warnings[0]).toMatch(/前 60 行/u)
  })

  it('confirms browser copy/download actions and keeps downloads attached long enough to start', async () => {
    const writeText = vi.fn(async (_text: string) => {})
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const createObjectURL = vi.fn(() => 'blob:pandaai')
    const revokeObjectURL = vi.fn()
    vi.stubGlobal('URL', { createObjectURL, revokeObjectURL })
    let wasAttachedDuringClick = false
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      wasAttachedDuringClick = document.body.contains(this)
    })
    render(<PandaDataToolView toolName="mcp__pandadata__call_pandadata" block={block()} />)
    fireEvent.click(screen.getByRole('button', { name: '复制' }))
    await screen.findByText('已复制到剪贴板。')
    expect(writeText).toHaveBeenCalled()

    vi.useFakeTimers()
    fireEvent.click(screen.getByRole('button', { name: 'CSV' }))
    expect(screen.getByText('CSV 已开始下载。')).toBeTruthy()
    expect(createObjectURL).toHaveBeenCalled()
    expect(wasAttachedDuringClick).toBe(true)
    vi.runAllTimers()
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:pandaai')
    vi.useRealTimers()
  })
})
