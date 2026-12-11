import { Buffer } from 'node:buffer'
import { describe, expect, it } from 'vitest'
import { Context } from '@deepseek-ai/cordis'
import type { ResearchNotebook } from '../src/types.js'
import { PandaAIResearchService } from '../src/index.js'

function harness() {
  const records = new Map<string, ResearchNotebook>()
  const table = {
    entries: () => records.entries(),
    get: (id: string) => records.get(id),
    put: async (id: string, value: ResearchNotebook) => { records.set(id, value) },
    delete: async (id: string) => records.delete(id),
    update: async (id: string, mutate: (current: ResearchNotebook) => ResearchNotebook) => {
      const current = records.get(id)
      if (current === undefined) throw new Error(`record ${id} was not found`)
      const next = mutate(current)
      records.set(id, next)
      return next
    },
  }
  const ctx = new Context()
  ctx.provide('storageDomain', {
    open: async () => ({ table: () => table, close: async () => {} }),
  } as never)
  const service = new PandaAIResearchService(ctx)
  return { service, records }
}

describe('PandaAI Research service', () => {
  it('persists traceable datasets and stable chart configurations', async () => {
    const { service } = harness()
    await service.initialize()
    const notebook = await service.create('银行复盘')
    const withData = await service.addDataset(notebook.id, '日线', [
      { date: '20250102', open: 10, high: 11, low: 9, close: 10.5 },
      { date: '20250103', open: 10.5, high: 12, low: 10, close: 11.8, extra: 'schema changed' },
    ], { provider: 'PandaData', method: 'get_stock_daily', retrievedAt: '2025-01-03T08:00:00+08:00', asOf: '20250103', parameters: { symbol: '000001.SZ', access_token: 'do-not-store' }, resultRef: 'sha256:test' })
    expect(withData.datasets[0]).toMatchObject({ kind: 'source', columns: ['date', 'open', 'high', 'low', 'close', 'extra'] })
    expect(withData.datasets[0]?.provenance.retrievedAt).toBe('2025-01-03T00:00:00.000Z')
    expect(withData.datasets[0]?.provenance.parameters).toMatchObject({ symbol: '000001.SZ', access_token: '[redacted]' })
    const withChart = await service.addChart(notebook.id, { title: '收盘价', type: 'line', datasetId: withData.datasets[0]!.id, xColumn: 'date', yColumns: ['close'] })
    expect(withChart.charts).toHaveLength(1)
    expect(service.list()[0]).toMatchObject({ datasetCount: 1, chartCount: 1, rowCount: 2 })

    const md = await service.export(notebook.id, 'markdown')
    expect(Buffer.from(md.base64, 'base64').toString('utf8')).toContain('PandaData 原始事实')
    const xlsx = await service.export(notebook.id, 'xlsx')
    expect(Buffer.from(xlsx.base64, 'base64').subarray(0, 2).toString()).toBe('PK')
    await service.dispose()
  })

  it('handles empty data and rejects oversized, invalid, or stale references', async () => {
    const { service } = harness()
    await service.initialize()
    const notebook = await service.create('边界')
    const empty = await service.addDataset(notebook.id, '空数据', [], { provider: 'PandaData', retrievedAt: new Date(0).toISOString(), warnings: ['no rows'] })
    expect(empty.datasets[0]?.columns).toEqual([])
    await expect(service.addDataset(notebook.id, '太大', Array.from({ length: 10_001 }, () => ({ value: 1 })), { provider: 'PandaData', retrievedAt: new Date().toISOString() })).rejects.toThrow(/10,000/u)
    await expect(service.addDataset(notebook.id, '超大字段', [{ value: 'x'.repeat(512 * 1024) }], { provider: 'PandaData', retrievedAt: new Date().toISOString() })).rejects.toThrow(/bytes/u)
    await expect(service.addChart(notebook.id, { title: 'bad', type: 'line', datasetId: 'missing', xColumn: 'x', yColumns: ['y'] })).rejects.toThrow(/not found/u)
    await expect(service.removeDataset(notebook.id, 'missing')).rejects.toThrow(/not found/u)
    await expect(service.notes(notebook.id, 'x'.repeat(100_001))).rejects.toThrow(/100,000/u)
  })
})
