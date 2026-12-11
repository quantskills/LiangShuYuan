import { describe, expect, it } from 'vitest'
import { chartPoints, datasetView, normalizedChartPoints } from '../src/model.js'
import type { ResearchDataset } from '../src/types.js'

const dataset: ResearchDataset = {
  id: 'd1', name: 'daily', kind: 'source', columns: ['date', 'open', 'high', 'low', 'close', 'name'],
  rows: [
    { date: '20250102', open: 10, high: 12, low: 9, close: 11, name: '甲' },
    { date: '20250103', open: 11, high: 13, low: 10, close: 12, name: '乙' },
    { date: '20250104', open: 12, high: 12.5, low: 8, close: 9, name: '甲' },
    { date: 'bad', close: 'missing', name: '坏行' },
  ],
  provenance: { provider: 'PandaData', retrievedAt: '2025-01-04T00:00:00Z' }, createdAt: '2025-01-04',
}

describe('PandaAI Research view model', () => {
  it('filters and stably sorts without mutating the source dataset', () => {
    const result = datasetView(dataset, { filter: '甲', sortColumn: 'close', direction: 'descending' })
    expect(result.map(row => row.date)).toEqual(['20250102', '20250104'])
    expect(dataset.rows[0]?.date).toBe('20250102')
  })

  it('skips malformed chart values and extracts OHLC data', () => {
    const points = chartPoints(dataset, 'date', 'close')
    expect(points).toHaveLength(3)
    expect(points[0]).toMatchObject({ x: '20250102', y: 11, open: 10, high: 12, low: 9, close: 11 })
    const normalized = normalizedChartPoints(points)
    expect(normalized.every(point => Number.isFinite(point.sx) && Number.isFinite(point.sy))).toBe(true)
    expect(normalized[0]?.sx).toBe(12)
    expect(normalized.at(-1)?.sx).toBe(588)
  })

  it('handles empty and constant series', () => {
    expect(normalizedChartPoints([])).toEqual([])
    const flat = normalizedChartPoints([{ x: 1, y: 5 }, { x: 2, y: 5 }])
    expect(flat).toHaveLength(2)
    expect(flat.every(point => Number.isFinite(point.sy))).toBe(true)
  })
})
