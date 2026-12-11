/** PandaAI Research: durable notebooks, model tools, and browser RPC. */

import { randomUUID } from 'node:crypto'
import { Buffer } from 'node:buffer'
import { Context, Service } from '@deepseek-ai/cordis'
import { strToU8, zipSync } from 'fflate'
import { z } from 'zod'
import { defineDomain, domainTable, type Domain, type KvTable } from '@deepseek-ai/dsh-storage-domain'
import type { JsonValue, ToolDefinition } from '@deepseek-ai/dsh-tools'
import type {} from '@deepseek-ai/dsh-client-connection'
import type {} from '@deepseek-ai/dsh-storage-domain'
import type {} from '@deepseek-ai/dsh-tools'
import type {
  ResearchChart, ResearchChartType, ResearchDataset, ResearchExport, ResearchNotebook,
  ResearchNotebookSummary, ResearchProvenance, ResearchValueKind,
} from './types.js'

export type * from './types.js'
export const name = 'pandaai-research'
export const inject = ['connection', 'storageDomain', 'tools']
export const PANDAAI_RESEARCH_CHANNEL = '/pandaai-research'

const MAX_NOTEBOOKS = 500
const MAX_DATASET_ROWS = 10_000
const MAX_DATASET_COLUMNS = 100
const MAX_ROW_BYTES = 512 * 1024
const MAX_DATASET_BYTES = 16 * 1024 * 1024
const MAX_NOTEBOOK_BYTES = 64 * 1024 * 1024
const MAX_PARAMETER_BYTES = 512 * 1024
const MAX_EXPORT_BYTES = 32 * 1024 * 1024
const SENSITIVE_KEY = /token|password|secret|cookie|authorization|api[_-]?key/iu

const jsonRecord = z.record(z.string(), z.unknown())
const provenanceSchema = z.object({
  provider: z.string(), method: z.string().optional(), retrievedAt: z.string(), asOf: z.string().optional(),
  parameters: z.unknown().optional(), resultRef: z.string().optional(), warnings: z.array(z.string()).optional(),
})
const datasetSchema = z.object({
  id: z.string(), name: z.string(), columns: z.array(z.string()), rows: z.array(jsonRecord),
  kind: z.enum(['source', 'calculation', 'inference']).default('source'),
  provenance: provenanceSchema, createdAt: z.string(),
})
const chartSchema = z.object({
  id: z.string(), title: z.string(), type: z.enum(['line', 'bar', 'area', 'scatter', 'candlestick']),
  datasetId: z.string(), xColumn: z.string(), yColumns: z.array(z.string()), createdAt: z.string(),
})
const notebookSchema = z.object({
  id: z.string(), title: z.string(), notes: z.string(), datasets: z.array(datasetSchema),
  notesKind: z.literal('inference').default('inference'), charts: z.array(chartSchema).default([]),
  createdAt: z.string(), updatedAt: z.string(),
})
const researchDomainSpec = defineDomain({
  name: 'pandaai_research', version: 1,
  tables: { notebooks: domainTable<string, ResearchNotebook>(notebookSchema) },
})

function object(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function string(value: unknown, label: string, optional = false): string {
  if (optional && value === undefined) return ''
  if (typeof value !== 'string' || value.trim() === '') throw new Error(`${label} must be a non-empty string`)
  return value.trim()
}

function stringArray(value: unknown, label: string): string[] {
  if (!Array.isArray(value) || value.length > 200 || value.some(item => typeof item !== 'string' || item.trim() === '')) throw new Error(`${label} must be an array of non-empty strings`)
  return value.map(item => (item as string).trim())
}

function valueKind(value: unknown): ResearchValueKind {
  if (value === undefined || value === 'source') return 'source'
  if (value === 'calculation' || value === 'inference') return value
  throw new Error('kind must be source, calculation, or inference')
}

function chartType(value: unknown): ResearchChartType {
  if (value === 'line' || value === 'bar' || value === 'area' || value === 'scatter' || value === 'candlestick') return value
  throw new Error('chart type must be line, bar, area, scatter, or candlestick')
}

function rows(value: unknown): Array<Record<string, unknown>> {
  if (!Array.isArray(value)) throw new Error('rows must be an array')
  if (value.length > MAX_DATASET_ROWS) throw new Error('a research dataset is limited to 10,000 rows')
  const result = value.map((row, index) => {
    if (!object(row)) throw new Error(`row ${index + 1} must be an object`)
    const cloned = JSON.parse(JSON.stringify(row)) as Record<string, unknown>
    if (Buffer.byteLength(JSON.stringify(cloned), 'utf8') > MAX_ROW_BYTES) throw new Error(`row ${index + 1} is limited to ${MAX_ROW_BYTES} bytes`)
    return cloned
  })
  const columns = new Set(result.flatMap(row => Object.keys(row)))
  if (columns.size > MAX_DATASET_COLUMNS) throw new Error('a research dataset is limited to 100 columns')
  if (Buffer.byteLength(JSON.stringify(result), 'utf8') > MAX_DATASET_BYTES) throw new Error(`a research dataset is limited to ${MAX_DATASET_BYTES} bytes`)
  return result
}

function jsonClone(value: unknown, maxBytes = MAX_PARAMETER_BYTES): unknown {
  if (value === undefined) return undefined
  const serialized = JSON.stringify(value)
  if (serialized === undefined) throw new Error('JSON value must be serializable')
  if (Buffer.byteLength(serialized, 'utf8') > maxBytes) throw new Error(`JSON value is limited to ${maxBytes} bytes`)
  return JSON.parse(serialized)
}

function safeParameters(value: unknown): unknown {
  const cloned = jsonClone(value)
  const visit = (input: unknown, key = ''): unknown => {
    if (SENSITIVE_KEY.test(key)) return '[redacted]'
    if (Array.isArray(input)) return input.map(item => visit(item))
    if (object(input)) return Object.fromEntries(Object.entries(input).map(([name, item]) => [name, visit(item, name)]))
    return input
  }
  return visit(cloned)
}

function assertNotebookSize(notebook: ResearchNotebook): void {
  if (Buffer.byteLength(JSON.stringify(notebook), 'utf8') > MAX_NOTEBOOK_BYTES) throw new Error(`a research notebook is limited to ${MAX_NOTEBOOK_BYTES} bytes`)
}

function provenance(value: ResearchProvenance): ResearchProvenance {
  if (value.provider.trim() === '') throw new Error('provenance provider must be a non-empty string')
  if (Number.isNaN(Date.parse(value.retrievedAt))) throw new Error('provenance retrievedAt must be an ISO date-time')
  return {
    provider: value.provider.trim().slice(0, 120),
    ...(value.method === undefined ? {} : { method: value.method.trim().slice(0, 160) }),
    retrievedAt: new Date(value.retrievedAt).toISOString(),
    ...(value.asOf === undefined ? {} : { asOf: value.asOf.slice(0, 80) }),
    ...(value.parameters === undefined ? {} : { parameters: safeParameters(value.parameters) }),
    ...(value.resultRef === undefined ? {} : { resultRef: value.resultRef.slice(0, 200) }),
    ...(value.warnings === undefined ? {} : { warnings: value.warnings.slice(0, 20).map(warning => warning.slice(0, 500)) }),
  }
}

function safeMessage(error: unknown): string {
  return (error instanceof Error ? error.message : String(error))
    .replace(/([?&](?:code|token|state|refresh_token|access_token|client_secret|api[_-]?key)=)[^&\s]+/giu, '$1[redacted]')
    .replace(/(["']?(?:access_token|refresh_token|client_secret|api[_-]?key|password|secret|cookie|authorization)["']?\s*[:=]\s*["']?)[^"',\s}&]+/giu, '$1[redacted]')
    .replace(/\bBearer\s+[A-Za-z0-9._~+/-]{8,}={0,2}\b/giu, 'Bearer [redacted]')
    .slice(0, 240)
}

function escapeHtml(value: unknown): string {
  return String(value ?? '').replace(/[&<>"']/gu, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char] ?? char))
}

function markdownText(value: unknown): string {
  return String(value ?? '')
    .replaceAll('\\', '\\\\')
    .replace(/[\r\n]+/gu, ' ')
    .replace(/([`*_{}\[\]()#+.!<>|])/gu, '\\$1')
}

export function csv(dataset: ResearchDataset): string {
  const quote = (value: unknown): string => {
    let text = value === null || value === undefined ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value)
    if (/^[=+\-@]/u.test(text)) text = `'${text}`
    return /[",\r\n]/u.test(text) ? `"${text.replaceAll('"', '""')}"` : text
  }
  return [dataset.columns.map(quote).join(','), ...dataset.rows.map(row => dataset.columns.map(column => quote(row[column])).join(','))].join('\r\n')
}

export function markdown(notebook: ResearchNotebook): string {
  const sections = notebook.datasets.map(dataset => {
    const label = dataset.kind === 'source' ? 'PandaData 原始事实' : dataset.kind === 'calculation' ? '程序计算值' : '模型推断'
    const provenanceLines = [
      `类型：${label}`,
      `来源：${markdownText(dataset.provenance.provider)}${dataset.provenance.method === undefined ? '' : ` / ${markdownText(dataset.provenance.method)}`}`,
      `查询时间（UTC）：${markdownText(dataset.provenance.retrievedAt)}`,
      ...(dataset.provenance.asOf === undefined ? [] : [`数据截止：${markdownText(dataset.provenance.asOf)}`]),
      ...(dataset.provenance.resultRef === undefined ? [] : [`结果引用：${markdownText(dataset.provenance.resultRef)}`]),
      ...(dataset.provenance.parameters === undefined ? [] : [`参数：\`${markdownText(JSON.stringify(dataset.provenance.parameters))}\``]),
      ...((dataset.provenance.warnings ?? []).map(warning => `警告：${markdownText(warning)}`)),
    ]
    const head = `## ${markdownText(dataset.name)}\n\n${provenanceLines.join('  \n')}\n`
    if (dataset.rows.length === 0) return `${head}\n（无数据）`
    const header = `| ${dataset.columns.map(markdownText).join(' | ')} |\n| ${dataset.columns.map(() => '---').join(' | ')} |`
    const body = dataset.rows.slice(0, 500).map(row => `| ${dataset.columns.map(column => markdownText(row[column])).join(' | ')} |`).join('\n')
    return `${head}\n${header}\n${body}${dataset.rows.length > 500 ? '\n\n> 表格仅展示前 500 行；完整数据请使用 CSV 或 XLSX。' : ''}`
  })
  const charts = notebook.charts.map(chart => `- ${markdownText(chart.title)}（${markdownText(chart.type)}）：${markdownText(chart.datasetId)} / ${markdownText(chart.xColumn)} → ${chart.yColumns.map(markdownText).join(', ')}`).join('\n')
  return `# ${markdownText(notebook.title)}\n\n> PandaAI Research 报告。原始事实、程序计算和模型推断在下文分别标记；内容不构成投资建议。\n\n## 研究备注（模型推断/人工判断，非 PandaData 原始事实）\n\n${markdownText(notebook.notes || '（无）')}\n\n${sections.join('\n\n')}${charts === '' ? '' : `\n\n## 图表配置\n\n${charts}`}`
}

export function html(notebook: ResearchNotebook): string {
  const tables = notebook.datasets.map(dataset => {
    const label = dataset.kind === 'source' ? 'PandaData 原始事实' : dataset.kind === 'calculation' ? '程序计算值' : '模型推断'
    const warnings = (dataset.provenance.warnings ?? []).map(warning => `<li>${escapeHtml(warning)}</li>`).join('')
    return `<section><h2>${escapeHtml(dataset.name)}</h2><p><b>${label}</b> · 来源：${escapeHtml(dataset.provenance.provider)}${dataset.provenance.method === undefined ? '' : ` / ${escapeHtml(dataset.provenance.method)}`} · 查询时间（UTC）：${escapeHtml(dataset.provenance.retrievedAt)}${dataset.provenance.asOf === undefined ? '' : ` · 数据截止：${escapeHtml(dataset.provenance.asOf)}`}</p>${warnings === '' ? '' : `<ul class="warnings">${warnings}</ul>`}<div><table><thead><tr>${dataset.columns.map(column => `<th>${escapeHtml(column)}</th>`).join('')}</tr></thead><tbody>${dataset.rows.map(row => `<tr>${dataset.columns.map(column => `<td>${escapeHtml(typeof row[column] === 'object' ? JSON.stringify(row[column]) : row[column])}</td>`).join('')}</tr>`).join('')}</tbody></table></div></section>`
  }).join('')
  return `<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>${escapeHtml(notebook.title)}</title><style>body{font:14px/1.6 system-ui;max-width:1200px;margin:40px auto;padding:0 20px;color:#173d34}h1{color:#087f5b}.notice{border-left:4px solid #087f5b;padding:10px 14px;background:#edf8f4}.inference{border:1px solid #d8e9e4;border-radius:10px;padding:14px}section{margin:36px 0}section>div{overflow:auto}table{border-collapse:collapse;min-width:100%}th,td{border:1px solid #d8e9e4;padding:7px 9px;text-align:right;white-space:nowrap}th:first-child,td:first-child{text-align:left}th{background:#edf8f4}.warnings{color:#9c5c00}@media(max-width:640px){body{margin:20px auto;padding:0 12px}}</style><h1>${escapeHtml(notebook.title)}</h1><p class="notice">PandaAI Research 报告。事实、计算和推断分别标记；内容不构成投资建议。</p><section class="inference"><h2>研究备注（模型推断/人工判断）</h2><p>${escapeHtml(notebook.notes || '（无）')}</p></section>${tables}</html>`
}

function xml(value: unknown): string {
  return String(value ?? '').replace(/[&<>"']/gu, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;' }[char] ?? char))
}

function columnName(index: number): string {
  let value = index
  let name = ''
  while (value > 0) {
    value -= 1
    name = String.fromCharCode(65 + value % 26) + name
    value = Math.floor(value / 26)
  }
  return name
}

function xlsxCell(value: unknown, reference: string): string {
  if (typeof value === 'number' && Number.isFinite(value)) return `<c r="${reference}"><v>${value}</v></c>`
  if (typeof value === 'boolean') return `<c r="${reference}" t="b"><v>${value ? 1 : 0}</v></c>`
  const text = typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value ?? '')
  return `<c r="${reference}" t="inlineStr"><is><t xml:space="preserve">${xml(text)}</t></is></c>`
}

function xlsxSheet(rows: unknown[][], columnCount: number): string {
  const sheetRows = rows.map((row, rowIndex) => `<row r="${rowIndex + 1}">${row.map((value, columnIndex) => xlsxCell(value, `${columnName(columnIndex + 1)}${rowIndex + 1}`)).join('')}</row>`).join('')
  const lastColumn = columnName(Math.max(1, columnCount))
  const lastRow = Math.max(1, rows.length)
  const filter = columnCount === 0 ? '' : `<autoFilter ref="A1:${lastColumn}${lastRow}"/>`
  return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><dimension ref="A1:${lastColumn}${lastRow}"/><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><sheetFormatPr defaultRowHeight="15"/><sheetData>${sheetRows}</sheetData>${filter}</worksheet>`
}

/** Build a minimal standards-compliant OOXML workbook without executable formulas. */
export function xlsx(notebook: ResearchNotebook): Buffer {
  const sheetNames: string[] = ['PandaAI Sources']
  const sheets: string[] = []
  const sourceRows: unknown[][] = [[
    'dataset', 'kind', 'provider', 'method', 'retrieved_at_utc', 'as_of', 'result_ref', 'warnings',
  ], ...notebook.datasets.map(dataset => [
    dataset.name, dataset.kind, dataset.provenance.provider, dataset.provenance.method ?? '',
    dataset.provenance.retrievedAt, dataset.provenance.asOf ?? '', dataset.provenance.resultRef ?? '',
    (dataset.provenance.warnings ?? []).join('; '),
  ])]
  sheets.push(xlsxSheet(sourceRows, 8))

  const usedNames = new Set(sheetNames.map(name => name.toLocaleLowerCase('en-US')))
  for (const [index, dataset] of notebook.datasets.entries()) {
    const baseName = dataset.name.replace(/[\\/*?:\[\]]/gu, '-').slice(0, 27) || `Dataset ${index + 1}`
    let sheetName = baseName
    let suffix = 1
    while (usedNames.has(sheetName.toLocaleLowerCase('en-US'))) {
      suffix += 1
      sheetName = `${baseName.slice(0, Math.max(1, 31 - String(suffix).length - 1))}-${suffix}`
    }
    usedNames.add(sheetName.toLocaleLowerCase('en-US'))
    sheetNames.push(sheetName)
    sheets.push(xlsxSheet([
      dataset.columns,
      ...dataset.rows.map(row => dataset.columns.map(column => row[column])),
    ], dataset.columns.length))
  }
  if (notebook.datasets.length === 0) {
    sheetNames.push('Notes')
    sheets.push(xlsxSheet([['notes'], [notebook.notes]], 1))
  }

  const sheetOverrides = sheets.map((_, index) => `<Override PartName="/xl/worksheets/sheet${index + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`).join('')
  const contentTypes = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/><Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/><Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>${sheetOverrides}</Types>`
  const rootRels = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/><Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/></Relationships>`
  const workbookSheets = sheetNames.map((name, index) => `<sheet name="${xml(name)}" sheetId="${index + 1}" r:id="rId${index + 1}"/>`).join('')
  const workbook = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>${workbookSheets}</sheets></workbook>`
  const workbookRels = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">${sheets.map((_, index) => `<Relationship Id="rId${index + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet${index + 1}.xml"/>`).join('')}<Relationship Id="rId${sheets.length + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>`
  const styles = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs></styleSheet>`
  const createdAt = Number.isNaN(Date.parse(notebook.createdAt)) ? new Date(0).toISOString() : new Date(notebook.createdAt).toISOString()
  const core = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:creator>PandaAI Research</dc:creator><dc:title>${xml(notebook.title)}</dc:title><dcterms:created xsi:type="dcterms:W3CDTF">${createdAt}</dcterms:created></cp:coreProperties>`
  const app = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"><Application>PandaAI Research</Application></Properties>`
  const files: Record<string, Uint8Array> = {
    '[Content_Types].xml': strToU8(contentTypes), '_rels/.rels': strToU8(rootRels),
    'docProps/core.xml': strToU8(core), 'docProps/app.xml': strToU8(app),
    'xl/workbook.xml': strToU8(workbook), 'xl/_rels/workbook.xml.rels': strToU8(workbookRels),
    'xl/styles.xml': strToU8(styles),
  }
  for (const [index, sheet] of sheets.entries()) files[`xl/worksheets/sheet${index + 1}.xml`] = strToU8(sheet)
  return Buffer.from(zipSync(files, { level: 6 }))
}

declare module '@deepseek-ai/cordis' { interface Context { pandaaiResearch: PandaAIResearchService } }

export class PandaAIResearchService extends Service {
  private domain: Domain<typeof researchDomainSpec> | undefined
  private table: KvTable<string, ResearchNotebook> | undefined
  constructor(ctx: Context) { super(ctx, 'pandaaiResearch') }

  async initialize(): Promise<void> {
    this.domain = await this.ctx.storageDomain.open(researchDomainSpec)
    this.table = this.domain.table('notebooks')
  }
  async dispose(): Promise<void> { await this.domain?.close() }

  list(): ResearchNotebookSummary[] {
    return [...this.requireTable().entries()].map(([, notebook]) => ({
      id: notebook.id, title: notebook.title, datasetCount: notebook.datasets.length,
      chartCount: notebook.charts.length,
      rowCount: notebook.datasets.reduce((sum, dataset) => sum + dataset.rows.length, 0),
      createdAt: notebook.createdAt, updatedAt: notebook.updatedAt,
    })).sort((a, b) => b.updatedAt.localeCompare(a.updatedAt))
  }
  get(id: string): ResearchNotebook {
    const notebook = this.requireTable().get(id)
    if (notebook === undefined) throw new Error(`research notebook ${id} was not found`)
    assertNotebookSize(notebook)
    return notebook
  }
  async create(title: string): Promise<ResearchNotebook> {
    let notebookCount = 0
    for (const _ of this.requireTable().entries()) notebookCount += 1
    if (notebookCount >= MAX_NOTEBOOKS) throw new Error(`PandaAI Research is limited to ${MAX_NOTEBOOKS} notebooks`)
    const now = new Date().toISOString()
    const cleanTitle = string(title, 'title').slice(0, 120)
    const notebook: ResearchNotebook = { id: randomUUID(), title: cleanTitle, notes: '', notesKind: 'inference', datasets: [], charts: [], createdAt: now, updatedAt: now }
    await this.requireTable().put(notebook.id, notebook)
    return notebook
  }
  async delete(id: string): Promise<boolean> { return await this.requireTable().delete(id) }
  async notes(id: string, notes: string): Promise<ResearchNotebook> {
    if (notes.length > 100_000) throw new Error('notes are limited to 100,000 characters')
    return await this.requireTable().update(id, notebook => {
      const next = { ...notebook, notes, updatedAt: new Date().toISOString() }
      assertNotebookSize(next)
      return next
    })
  }
  async addDataset(id: string, name: string, inputRows: unknown, source: ResearchProvenance, kind: ResearchValueKind = 'source'): Promise<ResearchNotebook> {
    const safeRows = rows(inputRows)
    const columns = [...new Set(safeRows.flatMap(row => Object.keys(row)))]
    const dataset: ResearchDataset = { id: randomUUID(), name: string(name, 'name').slice(0, 120), columns, rows: safeRows, kind, provenance: provenance(source), createdAt: new Date().toISOString() }
    return await this.requireTable().update(id, notebook => {
      if (notebook.datasets.length >= 50) throw new Error('a research notebook is limited to 50 datasets')
      const next = { ...notebook, datasets: [...notebook.datasets, dataset], updatedAt: new Date().toISOString() }
      assertNotebookSize(next)
      return next
    })
  }
  async removeDataset(id: string, datasetId: string): Promise<ResearchNotebook> {
    return await this.requireTable().update(id, notebook => {
      if (!notebook.datasets.some(dataset => dataset.id === datasetId)) throw new Error(`research dataset ${datasetId} was not found`)
      return { ...notebook, datasets: notebook.datasets.filter(dataset => dataset.id !== datasetId), charts: notebook.charts.filter(chart => chart.datasetId !== datasetId), updatedAt: new Date().toISOString() }
    })
  }
  async addChart(id: string, input: { title: string; type: ResearchChartType; datasetId: string; xColumn: string; yColumns: string[] }): Promise<ResearchNotebook> {
    return await this.requireTable().update(id, notebook => {
      const dataset = notebook.datasets.find(item => item.id === input.datasetId)
      if (dataset === undefined) throw new Error(`research dataset ${input.datasetId} was not found`)
      if (!dataset.columns.includes(input.xColumn)) throw new Error(`chart x column ${input.xColumn} was not found`)
      if (input.yColumns.length === 0 || input.yColumns.some(column => !dataset.columns.includes(column))) throw new Error('chart y columns must exist in the dataset')
      if (notebook.charts.length >= 100) throw new Error('a research notebook is limited to 100 charts')
      const chart: ResearchChart = { id: randomUUID(), title: string(input.title, 'title').slice(0, 120), type: input.type, datasetId: input.datasetId, xColumn: input.xColumn, yColumns: [...new Set(input.yColumns)].slice(0, 8), createdAt: new Date().toISOString() }
      const next = { ...notebook, charts: [...notebook.charts, chart], updatedAt: new Date().toISOString() }
      assertNotebookSize(next)
      return next
    })
  }
  async removeChart(id: string, chartId: string): Promise<ResearchNotebook> {
    return await this.requireTable().update(id, notebook => {
      if (!notebook.charts.some(chart => chart.id === chartId)) throw new Error(`research chart ${chartId} was not found`)
      return { ...notebook, charts: notebook.charts.filter(chart => chart.id !== chartId), updatedAt: new Date().toISOString() }
    })
  }
  async export(id: string, format: 'csv' | 'markdown' | 'html' | 'xlsx'): Promise<ResearchExport> {
    const notebook = this.get(id)
    const slug = notebook.title.replace(/[^\p{L}\p{N}._-]+/gu, '-').replace(/^-|-$/gu, '').slice(0, 80) || 'pandaai-research'
    if (format === 'xlsx') {
      const binary = xlsx(notebook)
      if (binary.byteLength > MAX_EXPORT_BYTES) throw new Error(`research export is limited to ${MAX_EXPORT_BYTES} bytes`)
      return { filename: `${slug}.xlsx`, mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', base64: binary.toString('base64') }
    }
    const text = format === 'csv' ? csv(notebook.datasets[0] ?? { id: '', name: '', columns: [], rows: [], kind: 'source', provenance: { provider: 'PandaData', retrievedAt: new Date(0).toISOString() }, createdAt: '' }) : format === 'markdown' ? markdown(notebook) : html(notebook)
    const extension = format === 'markdown' ? 'md' : format
    const mimeType = format === 'csv' ? 'text/csv;charset=utf-8' : format === 'markdown' ? 'text/markdown;charset=utf-8' : 'text/html;charset=utf-8'
    const binary = Buffer.from(`\uFEFF${text}`)
    if (binary.byteLength > MAX_EXPORT_BYTES) throw new Error(`research export is limited to ${MAX_EXPORT_BYTES} bytes`)
    return { filename: `${slug}.${extension}`, mimeType, base64: binary.toString('base64') }
  }
  private requireTable(): KvTable<string, ResearchNotebook> { if (this.table === undefined) throw new Error('PandaAI Research storage is not ready'); return this.table }
}

function outputSchema(): ToolDefinition['output'] {
  return { schema: {}, render: (_args, value) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] }
}

function researchTools(service: PandaAIResearchService): ToolDefinition[] {
  return [
    {
      name: 'pandaai_research_list', description: '列出 PandaAI Research 研究工作区及数据集数量。', parameters: { type: 'object', properties: {}, additionalProperties: false }, output: outputSchema(), isConcurrencySafe: () => true,
      execute: async () => service.list() as unknown as JsonValue,
    },
    {
      name: 'pandaai_research_create', description: '创建一个 PandaAI Research 金融研究工作区。', parameters: { type: 'object', properties: { title: { type: 'string' } }, required: ['title'], additionalProperties: false }, output: outputSchema(),
      execute: async args => service.create(string((args as Record<string, unknown>).title, 'title')),
    },
    {
      name: 'pandaai_research_save_dataset', description: '把查询得到的结构化金融数据保存到 PandaAI Research。rows 必须是对象数组，并填写来源方法、参数、截止日期和结果引用以保留可追溯性。', parameters: { type: 'object', properties: { notebook_id: { type: 'string' }, name: { type: 'string' }, rows: { type: 'array', items: { type: 'object', additionalProperties: true } }, kind: { type: 'string', enum: ['source', 'calculation', 'inference'] }, source_provider: { type: 'string' }, source_method: { type: 'string' }, source_parameters: {}, source_retrieved_at: { type: 'string' }, source_as_of: { type: 'string' }, source_result_ref: { type: 'string' }, warnings: { type: 'array', items: { type: 'string' } } }, required: ['notebook_id', 'name', 'rows'], additionalProperties: false }, output: outputSchema(),
      execute: async args => {
        const input = args as Record<string, unknown>
        return service.addDataset(string(input.notebook_id, 'notebook_id'), string(input.name, 'name'), input.rows, {
          provider: input.source_provider === undefined ? 'PandaData' : string(input.source_provider, 'source_provider'),
          ...(input.source_method === undefined ? {} : { method: string(input.source_method, 'source_method') }),
          ...(input.source_parameters === undefined ? {} : { parameters: input.source_parameters }),
          retrievedAt: input.source_retrieved_at === undefined ? new Date().toISOString() : string(input.source_retrieved_at, 'source_retrieved_at'),
          ...(input.source_as_of === undefined ? {} : { asOf: string(input.source_as_of, 'source_as_of') }),
          ...(input.source_result_ref === undefined ? {} : { resultRef: string(input.source_result_ref, 'source_result_ref') }),
          ...(input.warnings === undefined ? {} : { warnings: stringArray(input.warnings, 'warnings') }),
        }, valueKind(input.kind))
      },
    },
    {
      name: 'pandaai_research_add_notes', description: '更新 PandaAI Research 工作区的研究结论或备注。', parameters: { type: 'object', properties: { notebook_id: { type: 'string' }, notes: { type: 'string' } }, required: ['notebook_id', 'notes'], additionalProperties: false }, output: outputSchema(),
      execute: async args => { const input = args as Record<string, unknown>; return service.notes(string(input.notebook_id, 'notebook_id'), typeof input.notes === 'string' ? input.notes : '') },
    },
    {
      name: 'pandaai_research_add_chart', description: '为研究工作区保存一个可复现的图表配置。', parameters: { type: 'object', properties: { notebook_id: { type: 'string' }, title: { type: 'string' }, chart_type: { type: 'string', enum: ['line', 'bar', 'area', 'scatter', 'candlestick'] }, dataset_id: { type: 'string' }, x_column: { type: 'string' }, y_columns: { type: 'array', items: { type: 'string' } } }, required: ['notebook_id', 'title', 'chart_type', 'dataset_id', 'x_column', 'y_columns'], additionalProperties: false }, output: outputSchema(),
      execute: async args => { const input = args as Record<string, unknown>; return service.addChart(string(input.notebook_id, 'notebook_id'), { title: string(input.title, 'title'), type: chartType(input.chart_type), datasetId: string(input.dataset_id, 'dataset_id'), xColumn: string(input.x_column, 'x_column'), yColumns: stringArray(input.y_columns, 'y_columns') }) },
    },
  ]
}

export async function apply(ctx: Context): Promise<void> {
  const service = new PandaAIResearchService(ctx)
  await service.initialize()
  ctx.effect(() => async () => { await service.dispose() }, 'pandaai-research: domain')
  ctx.effect(() => { const disposers = researchTools(service).map(tool => ctx.tools.register(tool)); return () => { for (const dispose of disposers) dispose() } }, 'pandaai-research: tools')
  ctx.connection.rpc.handle(PANDAAI_RESEARCH_CHANNEL, async (endpoint, payload) => {
    try {
      const input = object(payload) ? payload : {}
      switch (endpoint) {
        case 'list': return { ok: true, value: service.list() }
        case 'get': return { ok: true, value: service.get(string(input.id, 'id')) }
        case 'create': return { ok: true, value: await service.create(string(input.title, 'title')) }
        case 'delete': return { ok: true, value: await service.delete(string(input.id, 'id')) }
        case 'notes': return { ok: true, value: await service.notes(string(input.id, 'id'), typeof input.notes === 'string' ? input.notes : '') }
        case 'save-dataset': return { ok: true, value: await service.addDataset(string(input.id, 'id'), string(input.name, 'name'), input.rows, {
          provider: input.provider === undefined ? 'PandaData' : string(input.provider, 'provider'),
          ...(input.method === undefined ? {} : { method: string(input.method, 'method') }),
          retrievedAt: input.retrievedAt === undefined ? new Date().toISOString() : string(input.retrievedAt, 'retrievedAt'),
          ...(input.asOf === undefined ? {} : { asOf: string(input.asOf, 'asOf') }),
          ...(input.parameters === undefined ? {} : { parameters: input.parameters }),
          ...(input.resultRef === undefined ? {} : { resultRef: string(input.resultRef, 'resultRef') }),
          ...(input.warnings === undefined ? {} : { warnings: stringArray(input.warnings, 'warnings') }),
        }, valueKind(input.kind)) }
        case 'remove-dataset': return { ok: true, value: await service.removeDataset(string(input.id, 'id'), string(input.datasetId, 'datasetId')) }
        case 'add-chart': return { ok: true, value: await service.addChart(string(input.id, 'id'), { title: string(input.title, 'title'), type: chartType(input.type), datasetId: string(input.datasetId, 'datasetId'), xColumn: string(input.xColumn, 'xColumn'), yColumns: stringArray(input.yColumns, 'yColumns') }) }
        case 'remove-chart': return { ok: true, value: await service.removeChart(string(input.id, 'id'), string(input.chartId, 'chartId')) }
        case 'export': return { ok: true, value: await service.export(string(input.id, 'id'), input.format === 'csv' || input.format === 'html' || input.format === 'xlsx' ? input.format : 'markdown') }
        default: return { ok: false, error: { code: 'bad-request', message: `unknown PandaAI Research endpoint: ${endpoint}`, details: { issues: [] } } }
      }
    } catch (error) { return { ok: false, error: { code: 'internal', message: safeMessage(error), details: {} } } }
  }, { authority: 'loopback' })
}
