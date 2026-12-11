import type { ToolCallBlock } from '@deepseek-ai/dsh-client-runtime/client'

export type DataRow = Record<string, unknown>

export interface DataViewModel {
  args: Record<string, unknown>
  done: boolean
  error: boolean
  text: string
  rows: DataRow[]
  columns: string[]
  rowCount: number
  truncated: boolean
  errorKind?: 'auth' | 'permission' | 'parameters' | 'network' | 'empty' | 'unknown'
  provenance?: {
    provider?: string
    service?: string
    tool?: string
    method?: string
    parameters?: unknown
    retrievedAt?: string
    asOf?: string
    resultRef?: string
    warnings?: string[]
  }
}

function object(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function rowsFrom(value: unknown): DataRow[] {
  if (Array.isArray(value)) return value.filter(object)
  if (!object(value)) return []
  for (const key of ['data', 'rows', 'items', 'result', 'records']) {
    const rows = rowsFrom(value[key])
    if (rows.length > 0) return rows
  }
  const scalar = Object.values(value).every(item => !object(item) && !Array.isArray(item))
  return scalar ? [value] : []
}

function errorKind(text: string, isError: boolean, rowCount: number): DataViewModel['errorKind'] {
  if (!isError && rowCount === 0) return 'empty'
  if (!isError) return undefined
  const normalized = text.toLowerCase()
  if (/unauthor|token|login|认证|登录/u.test(normalized)) return 'auth'
  if (/permission|forbidden|套餐|权限/u.test(normalized)) return 'permission'
  if (/argument|parameter|date|symbol|参数|日期|代码/u.test(normalized)) return 'parameters'
  if (/network|timeout|closed|disconnect|fetch|网络|超时|断开/u.test(normalized)) return 'network'
  return 'unknown'
}

function parseJsonText(text: string): unknown {
  const stripped = text.replace(/\n\n\[PandaData[^\]]*\]\s*$/u, '').trim()
  for (const candidate of [stripped, stripped.slice(stripped.search(/[\[{]/u))]) {
    if (candidate === '') continue
    try { return JSON.parse(candidate) } catch {}
  }
  return undefined
}

function parseArgs(raw: string): Record<string, unknown> {
  try { const value: unknown = JSON.parse(raw); return object(value) ? value : {} } catch { return {} }
}

export function modelFromBlock(block: ToolCallBlock): DataViewModel {
  const done = 'kind' in block
  const args = parseArgs((done ? block.call?.argsRaw : block.argsRaw) ?? '')
  const text = done ? block.content.map(item => item.type === 'text' ? item.text : JSON.stringify(item)).join('\n') : ''
  const meta = done && object(block.meta) && block.meta.kind === 'pandaai-data' ? block.meta : undefined
  const preview = meta?.preview ?? parseJsonText(text)
  const rows = rowsFrom(preview).slice(0, 200)
  const columns = [...new Set(rows.flatMap(row => Object.keys(row)))].slice(0, 50)
  const provenance = meta !== undefined && object(meta.provenance)
    ? meta.provenance as DataViewModel['provenance'] : undefined
  const rowCount = meta !== undefined && typeof meta.rowCount === 'number' ? meta.rowCount : rows.length
  const truncated = meta?.truncated === true || rowCount > rows.length
  const error = done && block.isError
  const kind = errorKind(text, error, rowCount)
  return {
    args, done, error, text, rows, columns, rowCount, truncated,
    ...(kind === undefined ? {} : { errorKind: kind }),
    ...(provenance === undefined ? {} : { provenance }),
  }
}

export function rowsToCsv(rows: DataRow[], columns: string[]): string {
  const quote = (value: unknown): string => {
    let text = value === null || value === undefined ? '' : object(value) || Array.isArray(value) ? JSON.stringify(value) : String(value)
    // Keep formula-looking values literal when a CSV is opened or pasted into
    // a spreadsheet. This applies to headers as well as row cells.
    if (/^[=+\-@]/u.test(text)) text = `'${text}`
    return /[",\r\n]/u.test(text) ? `"${text.replaceAll('"', '""')}"` : text
  }
  return [columns.map(quote).join(','), ...rows.map(row => columns.map(column => quote(row[column])).join(','))].join('\r\n')
}

export type SortDirection = 'ascending' | 'descending'

function comparable(value: unknown): string | number {
  if (typeof value === 'number') return value
  if (typeof value === 'string') {
    const numeric = Number(value)
    if (value.trim() !== '' && Number.isFinite(numeric)) return numeric
    return value
  }
  return JSON.stringify(value ?? '')
}

/** Stable table sort used by the browser view and unit tests. */
export function sortRows(rows: DataRow[], column: string, direction: SortDirection): DataRow[] {
  return rows.map((row, index) => ({ row, index })).sort((left, right) => {
    const a = comparable(left.row[column])
    const b = comparable(right.row[column])
    const compared = typeof a === 'number' && typeof b === 'number'
      ? a - b
      : String(a).localeCompare(String(b), 'zh-CN', { numeric: true })
    return (compared === 0 ? left.index - right.index : compared) * (direction === 'ascending' ? 1 : -1)
  }).map(item => item.row)
}

/** Financial-cell formatting that preserves security codes and exact source values. */
export function formatCell(column: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'string' && /(?:date|日期|time)$/iu.test(column) && /^\d{8}$/u.test(value)) {
    return `${value.slice(0, 4)}-${value.slice(4, 6)}-${value.slice(6, 8)}`
  }
  if (typeof value === 'number') {
    return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 10, useGrouping: true }).format(value)
  }
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}
