// @vitest-environment jsdom

import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ResearchNotebook } from '../src/types.js'
import { download, ResearchPage } from '../src/client/ResearchPage.js'

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers() })

const notebook: ResearchNotebook = {
  id: 'n1', title: '银行研究', notes: '', notesKind: 'inference', createdAt: '2025-01-01T00:00:00Z', updatedAt: '2025-01-02T00:00:00Z', charts: [],
  datasets: [{
    id: 'd1', name: '日线', kind: 'source', columns: ['date', 'open', 'high', 'low', 'close', 'name'],
    rows: [
      { date: '20250102', open: 10, high: 11, low: 9, close: 10.5, name: '甲公司' },
      { date: '20250103', open: 11, high: 12, low: 10, close: 11.5, name: '乙公司' },
    ],
    provenance: { provider: 'PandaData', method: 'get_stock_daily', retrievedAt: '2025-01-03T00:00:00Z', resultRef: 'sha256:abc' }, createdAt: '2025-01-03T00:00:00Z',
  }],
}

describe('PandaAI Research client', () => {
  it('keeps browser exports attached long enough to start downloading', () => {
    vi.useFakeTimers()
    const createObjectURL = vi.fn(() => 'blob:research')
    const revokeObjectURL = vi.fn()
    vi.stubGlobal('URL', { createObjectURL, revokeObjectURL })
    let attachedDuringClick = false
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      attachedDuringClick = document.body.contains(this)
    })

    download({ filename: 'research.csv', mimeType: 'text/csv', base64: btoa('hello') })

    expect(attachedDuringClick).toBe(true)
    expect(createObjectURL).toHaveBeenCalled()
    expect(revokeObjectURL).not.toHaveBeenCalled()
    vi.runAllTimers()
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:research')
  })

  it('opens a notebook, filters source rows, saves a chart, and labels inference', async () => {
    let current = structuredClone(notebook)
    const rpc = {
      call: vi.fn(async (_channel: string, endpoint: string, payload: any) => {
        if (endpoint === 'list') return { ok: true, value: [{ id: 'n1', title: '银行研究', datasetCount: 1, chartCount: current.charts.length, rowCount: 2, createdAt: current.createdAt, updatedAt: current.updatedAt }] }
        if (endpoint === 'get') return { ok: true, value: current }
        if (endpoint === 'add-chart') {
          current = { ...current, charts: [...current.charts, { id: 'c1', title: payload.title, type: payload.type, datasetId: payload.datasetId, xColumn: payload.xColumn, yColumns: payload.yColumns, createdAt: '2025-01-03T00:00:00Z' }] }
          return { ok: true, value: current }
        }
        if (endpoint === 'notes') { current = { ...current, notes: payload.notes }; return { ok: true, value: current } }
        throw new Error(`unexpected ${endpoint}`)
      }),
    }
    render(<ResearchPage rpc={rpc as never} />)
    fireEvent.click(await screen.findByRole('button', { name: /银行研究/u }))
    await screen.findByText('原始事实')
    expect(screen.getByText(/模型推断\/人工判断/u)).toBeTruthy()
    const filter = screen.getByPlaceholderText('搜索任意字段')
    fireEvent.change(filter, { target: { value: '乙公司' } })
    expect(screen.queryByText('甲公司')).toBeNull()
    expect(screen.getByText('乙公司')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: '保存图表' }))
    await waitFor(() => { expect(screen.getByRole('heading', { name: '已保存图表' })).toBeTruthy() })
    expect(rpc.call).toHaveBeenCalledWith('/pandaai-research', 'add-chart', expect.objectContaining({ datasetId: 'd1', type: 'line', xColumn: 'date', yColumns: ['close'] }))
  })
})
