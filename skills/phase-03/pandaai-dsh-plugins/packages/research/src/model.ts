import type { ResearchDataset } from './types.js'

export interface DatasetViewOptions {
  filter?: string
  sortColumn?: string
  direction?: 'ascending' | 'descending'
}

function comparable(value: unknown): string | number {
  if (typeof value === 'number') return value
  if (typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value))) return Number(value)
  return typeof value === 'object' ? JSON.stringify(value) : String(value ?? '')
}

/** Apply local research filtering and stable sorting without mutating source facts. */
export function datasetView(dataset: ResearchDataset, options: DatasetViewOptions): Array<Record<string, unknown>> {
  const query = options.filter?.trim().toLocaleLowerCase('zh-CN') ?? ''
  const filtered = query === '' ? dataset.rows : dataset.rows.filter(row =>
    dataset.columns.some(column => String(row[column] ?? '').toLocaleLowerCase('zh-CN').includes(query)))
  if (options.sortColumn === undefined) return [...filtered]
  const column = options.sortColumn
  const direction = options.direction === 'descending' ? -1 : 1
  return filtered.map((row, index) => ({ row, index })).sort((left, right) => {
    const a = comparable(left.row[column])
    const b = comparable(right.row[column])
    const compared = typeof a === 'number' && typeof b === 'number'
      ? a - b
      : String(a).localeCompare(String(b), 'zh-CN', { numeric: true })
    return (compared === 0 ? left.index - right.index : compared) * direction
  }).map(item => item.row)
}

export interface ChartPoint {
  x: string | number
  y: number
  open?: number
  high?: number
  low?: number
  close?: number
}

/** Extract finite chart values; malformed or sparse rows are safely skipped. */
export function chartPoints(dataset: ResearchDataset, xColumn: string, yColumn: string): ChartPoint[] {
  const candlestick = ['open', 'high', 'low', 'close'].every(column => dataset.columns.includes(column))
  const result: ChartPoint[] = []
  for (const [index, row] of dataset.rows.entries()) {
    const y = Number(row[yColumn])
    if (!Number.isFinite(y)) continue
    const rawX = row[xColumn]
    const point: ChartPoint = { x: typeof rawX === 'number' || typeof rawX === 'string' ? rawX : index, y }
    if (candlestick) {
      const open = Number(row.open), high = Number(row.high), low = Number(row.low), close = Number(row.close)
      if ([open, high, low, close].every(Number.isFinite)) Object.assign(point, { open, high, low, close })
    }
    result.push(point)
  }
  return result
}

/** Normalize finite y values into an SVG viewport while preserving source order. */
export function normalizedChartPoints(points: readonly ChartPoint[], width = 600, height = 180, padding = 12): Array<ChartPoint & { sx: number; sy: number }> {
  if (points.length === 0) return []
  const lows = points.map(point => point.low ?? point.y)
  const highs = points.map(point => point.high ?? point.y)
  const min = Math.min(...lows), max = Math.max(...highs), span = max - min || 1
  return points.map((point, index) => ({
    ...point,
    sx: padding + (index / Math.max(1, points.length - 1)) * (width - padding * 2),
    sy: height - padding - ((point.y - min) / span) * (height - padding * 2),
  }))
}
