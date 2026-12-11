/** PandaAI Data: authenticated PandaData MCP tools with stable DSH identities. */

import { createHash } from 'node:crypto'
import { Context, Service } from '@deepseek-ai/cordis'
import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { ToolListChangedNotificationSchema } from '@modelcontextprotocol/sdk/types.js'
import type { Transport } from '@modelcontextprotocol/sdk/shared/transport.js'
import type { ContentBlock } from '@deepseek-ai/dsh-llm'
import {
  assertObjectJsonSchema,
  type ObjectJsonSchema,
  type JsonValue,
  type ToolDefinition,
} from '@deepseek-ai/dsh-tools'
import { PANDADATA_CREDENTIAL_KEY, PANDADATA_MCP_URL, type PandaAIConnectService } from '@panda-ai/dsh-connect'
import type {} from '@deepseek-ai/dsh-client-connection'
import type {} from '@deepseek-ai/dsh-credentials'
import type {} from '@panda-ai/dsh-connect'

export const name = 'pandaai-data'
export const inject = ['connection', 'credentials', 'pandaaiConnect', 'tools']
export const PANDAAI_DATA_CHANNEL = '/pandaai-data'

export interface PandaAIDataStatus {
  state: 'disconnected' | 'connecting' | 'ready' | 'error'
  toolCount: number
  tools: string[]
  lastError?: string
}

declare module '@deepseek-ai/cordis' {
  interface Context { pandaaiData: PandaAIDataService }
}

const MAX_NAME = 64
const INVALID_NAME = /[^A-Za-z0-9_-]/gu
const MAX_MCP_TOOLS = 64
const MAX_MCP_TOOL_PAGES = 16
const MAX_MCP_SCHEMA_CHARS = 64 * 1024
const MAX_PREVIEW_CHARS = 256 * 1024
const MAX_PREVIEW_DEPTH = 6
const MAX_PREVIEW_KEYS = 64
const MAX_PREVIEW_TEXT = 8 * 1024
const MAX_PREVIEW_KEY = 256
const MAX_RENDER_CHARS = 1_000_000
const ROW_CONTAINER_KEYS = ['data', 'rows', 'items', 'result', 'records']

/** Deterministic DSH name for one PandaData MCP tool. */
export function publicToolName(rawName: string): string {
  const joined = `mcp__pandadata__${rawName}`
  const normalized = joined.replace(INVALID_NAME, '_')
  if (normalized === joined && joined.length <= MAX_NAME) return joined
  const hash = createHash('sha256').update(`pandadata\0${rawName}`).digest('hex').slice(0, 12)
  return `${normalized.slice(0, MAX_NAME - 13)}_${hash}`
}

function safeMessage(error: unknown): string {
  const raw = error instanceof Error ? error.message : String(error)
  return raw
    .replace(/([?&](?:code|token|state|refresh_token|access_token|client_secret|api[_-]?key)=)[^&\s]+/giu, '$1[redacted]')
    .replace(/(["']?(?:access_token|refresh_token|client_secret|api[_-]?key|password|secret|cookie|authorization)["']?\s*[:=]\s*["']?)[^"',\s}&]+/giu, '$1[redacted]')
    .replace(/\bBearer\s+[A-Za-z0-9._~+/-]{8,}={0,2}\b/giu, 'Bearer [redacted]')
    .replace(/\b(?:sk|pk|eyJ)[A-Za-z0-9._~+/-]{12,}={0,2}\b/gu, '[redacted]')
    .slice(0, 240)
}

function jsonValue<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function textFromContent(content: JsonValue[]): string {
  const texts: string[] = []
  for (const block of content) {
    if (typeof block === 'object' && block !== null && !Array.isArray(block)
      && block.type === 'text' && typeof block.text === 'string') texts.push(block.text)
  }
  const text = texts.length > 0 ? texts.join('\n') : JSON.stringify(content)
  if (text.length <= MAX_RENDER_CHARS) return text
  const marker = '\n…[PandaData output truncated by host]…\n'
  const half = Math.floor((MAX_RENDER_CHARS - marker.length) / 2)
  return `${text.slice(0, half)}${marker}${text.slice(-half)}`
}

function supportedSchema(candidate: unknown): ObjectJsonSchema {
  try {
    assertObjectJsonSchema(candidate)
    return candidate as ObjectJsonSchema
  } catch {
    return { type: 'object', additionalProperties: true }
  }
}

interface DataValue {
  content: JsonValue[]
  structuredContent?: JsonValue
  provenance: {
    provider: 'PandaData'
    service: string
    tool: string
    method: string
    parameters: JsonValue
    retrievedAt: string
    resultRef: string
    asOf?: string
    warnings: string[]
  }
}

function structuredRows(value: JsonValue | undefined): JsonValue[] | undefined {
  if (Array.isArray(value)) return value
  if (typeof value !== 'object' || value === null) return undefined
  const record = value as Record<string, JsonValue>
  for (const key of ['data', 'rows', 'items', 'result', 'records']) {
    if (Array.isArray(record[key])) return record[key] as JsonValue[]
  }
  return undefined
}

function objectRecord(value: unknown): Record<string, unknown> | undefined {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown>
    : undefined
}

function parseJsonText(text: string): JsonValue | undefined {
  const stripped = text
    .replace(/^```(?:json)?\s*/iu, '')
    .replace(/\s*```$/u, '')
    .replace(/\n\n\[PandaData[^\]]*\]\s*$/u, '')
    .trim()
  const candidates = [stripped]
  const firstJson = stripped.search(/[\[{]/u)
  if (firstJson > 0) candidates.push(stripped.slice(firstJson))
  for (const candidate of candidates) {
    if (candidate === '') continue
    try { return JSON.parse(candidate) as JsonValue } catch {}
  }
  return undefined
}

function structuredContentFromContent(content: JsonValue[]): JsonValue | undefined {
  for (const block of content) {
    if (typeof block !== 'object' || block === null || Array.isArray(block)) continue
    if (block.type !== 'text' || typeof block.text !== 'string') continue
    const parsed = parseJsonText(block.text)
    if (typeof parsed === 'object' && parsed !== null) return parsed
  }
  return undefined
}

interface PreviewBudget { remaining: number }

function boundedKey(key: string, budget: PreviewBudget): string {
  budget.remaining -= Math.min(key.length, MAX_PREVIEW_KEY)
  return key.length > MAX_PREVIEW_KEY ? `${key.slice(0, MAX_PREVIEW_KEY)}…` : key
}

function boundedPreview(value: JsonValue, budget: PreviewBudget, depth = 0): JsonValue {
  if (budget.remaining <= 0 || depth >= MAX_PREVIEW_DEPTH) return '[truncated]'
  if (typeof value === 'string') {
    const text = value.length > MAX_PREVIEW_TEXT ? `${value.slice(0, MAX_PREVIEW_TEXT)}…[truncated]` : value
    budget.remaining -= Math.min(value.length, MAX_PREVIEW_TEXT)
    return text
  }
  if (value === null || typeof value === 'boolean' || typeof value === 'number') {
    budget.remaining -= 32
    return value
  }
  if (Array.isArray(value)) {
    const result: JsonValue[] = []
    for (const item of value.slice(0, 200)) {
      if (budget.remaining <= 0) break
      result.push(boundedPreview(item, budget, depth + 1))
    }
    if (value.length > 200 || result.length < value.length) result.push('[truncated]')
    return result
  }
  const result: Record<string, JsonValue> = {}
  const entries = Object.entries(value)
  for (const [key, item] of entries.slice(0, MAX_PREVIEW_KEYS)) {
    if (budget.remaining <= 0) break
    result[boundedKey(key, budget)] = boundedPreview(item, budget, depth + 1)
  }
  if (entries.length > MAX_PREVIEW_KEYS || Object.keys(result).length < entries.length) result.__truncated = true
  return result
}

interface CallPandadataContract {
  nestedParametersKey?: string
  outerKeys: Set<string>
}

function callPandadataContract(inputSchema: unknown): CallPandadataContract {
  const schema = objectRecord(inputSchema)
  const properties = objectRecord(schema?.properties) ?? {}
  const required = new Set(Array.isArray(schema?.required)
    ? schema.required.filter((value): value is string => typeof value === 'string')
    : [])
  const nestedParametersKey = ['parameters', 'params', 'kwargs', 'arguments'].find(key => {
    const property = objectRecord(properties[key])
    return property?.type === 'object' || objectRecord(property?.properties) !== undefined
  })
  const selected = nestedParametersKey === undefined || required.has(nestedParametersKey)
    ? nestedParametersKey
    : undefined
  return {
    ...(selected === undefined ? {} : { nestedParametersKey: selected }),
    outerKeys: new Set(Object.keys(properties)),
  }
}

function callPandadataContractHint(inputSchema: unknown): string {
  const contract = callPandadataContract(inputSchema)
  if (contract.nestedParametersKey === undefined) {
    return '方法名和方法参数必须严格按照服务端 schema 传递；不要猜测字段名。'
  }
  return `服务端要求将方法参数放在 ${contract.nestedParametersKey} 对象中；方法名保留在 schema 声明的外层字段，直接写在外层的未知方法参数会自动归入该对象。`
}

function adaptCallPandadataArguments(inputSchema: unknown, args: Record<string, unknown>): Record<string, unknown> {
  const contract = callPandadataContract(inputSchema)
  const nestedKey = contract.nestedParametersKey
  if (nestedKey === undefined || args[nestedKey] !== undefined) return args
  const nested = Object.fromEntries(Object.entries(args).filter(([key]) => !contract.outerKeys.has(key)))
  if (Object.keys(nested).length === 0) return args
  const outer = Object.fromEntries(Object.entries(args).filter(([key]) => contract.outerKeys.has(key)))
  return { ...outer, [nestedKey]: nested }
}

function methodFromCallParameters(parameters: Record<string, unknown>, fallback: string): string {
  const visit = (value: unknown): string | undefined => {
    const record = objectRecord(value)
    if (record === undefined) return undefined
    for (const key of ['method', 'api_name', 'method_name']) {
      if (typeof record[key] === 'string' && record[key] !== '') return record[key]
    }
    for (const key of ['parameters', 'params', 'kwargs', 'arguments']) {
      const nested = visit(record[key])
      if (nested !== undefined) return nested
    }
    return undefined
  }
  return visit(parameters) ?? fallback
}

function dataCutoff(rows: JsonValue[] | undefined): string | undefined {
  if (rows === undefined) return undefined
  const values: string[] = []
  for (const row of rows) {
    if (typeof row !== 'object' || row === null || Array.isArray(row)) continue
    const record = row as Record<string, JsonValue>
    for (const key of ['date', 'trade_date', 'datetime', 'time', 'end_date']) {
      const value = record[key]
      if (typeof value === 'string' && value.length > 0) values.push(value)
    }
  }
  return values.sort().at(-1)
}

function safeParameters(value: Record<string, unknown>): JsonValue {
  const visit = (input: unknown, key = ''): JsonValue => {
    if (/token|password|secret|cookie|authorization/iu.test(key)) return '[redacted]'
    if (input === null || typeof input === 'string' || typeof input === 'boolean') return input
    if (typeof input === 'number') return Number.isFinite(input) ? input : String(input)
    if (Array.isArray(input)) return input.map(item => visit(item))
    if (typeof input === 'object') {
      return Object.fromEntries(Object.entries(input as Record<string, unknown>).map(([name, item]) => [name, visit(item, name)]))
    }
    return String(input)
  }
  return visit(value)
}

function actionableError(message: string): Error {
  const safe = safeMessage(new Error(message))
  const normalized = safe.toLowerCase()
  const hint = /unauthor|login|token|认证|登录/u.test(normalized)
    ? ' 请在 PandaAI Connect 中重新授权。'
    : /permission|forbidden|权限|套餐/u.test(normalized)
      ? ' 当前 PandaData 套餐可能没有此方法权限，请检查账号套餐或改用其他方法。'
      : /date|日期|yyyymmdd/u.test(normalized)
        ? ' 请按方法文档检查日期，一般使用 YYYYMMDD。'
        : /symbol|code|证券代码|股票代码/u.test(normalized)
          ? ' 请按方法文档检查证券代码及市场后缀，例如 000001.SZ。'
          : /timeout|timed out|超时/u.test(normalized)
            ? ' PandaData 请求超时，可缩小日期范围后重试。'
            : ''
  return new Error(`${safe}${hint}`)
}

function retryableMcpError(error: unknown, signal: AbortSignal): boolean {
  if (signal.aborted) return false
  if (error instanceof Error && error.name === 'AbortError') return false
  const message = error instanceof Error ? error.message : String(error)
  return /fetch failed|network|timeout|timed out|econnreset|econnrefused|eai_again|bad gateway|service unavailable|gateway timeout|连接失败|网络|超时/iu.test(message)
}

async function waitForRetry(delayMs: number, signal: AbortSignal): Promise<void> {
  if (signal.aborted) throw new Error('PandaData MCP request cancelled')
  await new Promise<void>((resolve, reject) => {
    const cleanup = (): void => { signal.removeEventListener('abort', abort) }
    const timer = setTimeout(() => { cleanup(); resolve() }, delayMs)
    const abort = (): void => {
      clearTimeout(timer)
      cleanup()
      reject(new Error('PandaData MCP request cancelled'))
    }
    signal.addEventListener('abort', abort, { once: true })
  })
}

async function callToolWithRetry(
  client: Client,
  rawName: string,
  parameters: Record<string, unknown>,
  signal: AbortSignal,
) {
  let attempt = 0
  while (true) {
    try {
      const result = await client.callTool({ name: rawName, arguments: parameters }, undefined, {
        signal, timeout: 60_000,
      })
      if (result.isError === true && rawName === 'search_methods' && retryableMcpError(JSON.stringify(result), signal) && attempt < 2) {
        await waitForRetry(150 * 2 ** attempt, signal)
        attempt += 1
        continue
      }
      return result
    } catch (error) {
      if (attempt >= 2 || !retryableMcpError(error, signal)) throw error
      await waitForRetry(150 * 2 ** attempt, signal)
      attempt += 1
    }
  }
}

function presentationPreview(value: DataValue): JsonValue {
  const structured = value.structuredContent ?? structuredContentFromContent(value.content)
  const rows = structuredRows(structured)
  const budget: PreviewBudget = { remaining: MAX_PREVIEW_CHARS }
  let preview: JsonValue | undefined
  if (Array.isArray(structured)) preview = boundedPreview(structured.slice(0, 200), budget)
  else if (typeof structured === 'object' && structured !== null) {
    const record = structured as Record<string, JsonValue>
    if (rows === undefined) preview = boundedPreview(structured, budget)
    else {
      const bounded: Record<string, JsonValue> = { data: boundedPreview(rows.slice(0, 200), budget) }
      for (const [key, item] of Object.entries(record)) {
        if (ROW_CONTAINER_KEYS.includes(key) || Object.keys(bounded).length >= MAX_PREVIEW_KEYS) continue
        bounded[boundedKey(key, budget)] = boundedPreview(item, budget)
      }
      preview = bounded
    }
  }
  return {
    kind: 'pandaai-data',
    provenance: value.provenance,
    rowCount: rows?.length ?? 0,
    truncated: (rows?.length ?? 0) > 200,
    ...(preview === undefined ? {} : { preview }),
  }
}

/** Own one connected MCP generation and the DSH tool registrations backed by it. */
export class PandaAIDataService extends Service {
  private client: Client | undefined
  private disposers = new Map<string, () => void>()
  private state: PandaAIDataStatus['state'] = 'disconnected'
  private lastError: string | undefined
  private refreshChain: Promise<void> = Promise.resolve()
  private syncChain: Promise<void> = Promise.resolve()

  constructor(ctx: Context, private readonly transportFactory?: () => Transport) { super(ctx, 'pandaaiData') }

  status(): PandaAIDataStatus {
    return {
      state: this.state,
      toolCount: this.disposers.size,
      tools: [...this.disposers.keys()].sort(),
      ...(this.lastError === undefined ? {} : { lastError: this.lastError }),
    }
  }

  refresh(): Promise<void> {
    const next = this.refreshChain.then(() => this.replaceGeneration())
    this.refreshChain = next.catch(() => {})
    return next
  }

  async dispose(): Promise<void> {
    await this.refreshChain.catch(() => {})
    await this.clearGeneration()
  }

  private async replaceGeneration(): Promise<void> {
    await this.clearGeneration()
    const credential = await this.ctx.credentials.describeRecord(PANDADATA_CREDENTIAL_KEY)
    const connect = this.transportFactory === undefined
      ? this.ctx.get('pandaaiConnect') as PandaAIConnectService
      : undefined
    const connected = connect === undefined ? credential.configured : (await connect.status()).connected
    if (!connected) {
      this.state = 'disconnected'
      this.lastError = undefined
      return
    }
    this.state = 'connecting'
    this.lastError = undefined
    const client = new Client({ name: 'pandaai-data', version: '0.1.0' }, { capabilities: {} })
    this.client = client
    client.onclose = () => {
      if (this.client !== client) return
      this.state = 'error'
      this.lastError = 'PandaData MCP connection closed; reconnect from PandaAI Data View.'
    }
    client.onerror = error => {
      if (this.client !== client) return
      this.lastError = safeMessage(error)
    }
    client.setNotificationHandler(ToolListChangedNotificationSchema, async () => {
      if (this.client !== client) return
      await this.syncTools(client).catch(error => {
        if (this.client !== client) return
        this.state = 'error'
        this.lastError = safeMessage(error)
      })
    })
    try {
      const transport = this.transportFactory?.()
        ?? connect!.createTransport() as unknown as Transport
      await client.connect(transport)
      await this.syncTools(client)
      if (this.client === client) this.state = 'ready'
    } catch (error) {
      if (this.client === client) {
        this.client = undefined
        this.state = 'error'
        this.lastError = safeMessage(error)
      }
      await client.close().catch(() => {})
    }
  }

  private syncTools(client: Client): Promise<void> {
    const next = this.syncChain.then(() => this.syncToolsNow(client))
    this.syncChain = next.catch(() => {})
    return next
  }

  private async syncToolsNow(client: Client): Promise<void> {
    if (this.client !== client) return
    const definitions = new Map<string, ToolDefinition>()
    let cursor: string | undefined
    let pageCount = 0
    let toolCount = 0
    do {
      pageCount += 1
      if (pageCount > MAX_MCP_TOOL_PAGES) throw new Error(`PandaData tool discovery exceeded ${MAX_MCP_TOOL_PAGES} pages`)
      const page = await client.listTools(cursor === undefined ? undefined : { cursor })
      for (const tool of page.tools) {
        toolCount += 1
        if (toolCount > MAX_MCP_TOOLS) throw new Error(`PandaData exposed more than ${MAX_MCP_TOOLS} tools`)
        const schemaChars = JSON.stringify(tool.inputSchema ?? null).length
        if (schemaChars > MAX_MCP_SCHEMA_CHARS) throw new Error(`PandaData tool schema exceeded ${MAX_MCP_SCHEMA_CHARS} characters`)
        if ((tool.description?.length ?? 0) > MAX_MCP_SCHEMA_CHARS) throw new Error(`PandaData tool description exceeded ${MAX_MCP_SCHEMA_CHARS} characters`)
        const publicName = publicToolName(tool.name)
        if (definitions.has(publicName)) throw new Error(`PandaData listed duplicate tool ${tool.name}`)
        definitions.set(publicName, this.definition(client, publicName, tool.name, tool.description ?? '', tool.inputSchema))
      }
      cursor = page.nextCursor
    } while (cursor !== undefined)

    const next = new Map<string, () => void>()
    for (const dispose of this.disposers.values()) dispose()
    this.disposers.clear()
    try {
      for (const [publicName, definition] of definitions) next.set(publicName, this.ctx.tools.register(definition))
      this.disposers = next
    } catch (error) {
      for (const dispose of next.values()) dispose()
      throw error
    }
  }

  private definition(
    client: Client,
    publicName: string,
    rawName: string,
    description: string,
    inputSchema: unknown,
  ): ToolDefinition {
    const workflow = rawName === 'call_pandadata'
      ? '先用 search_methods 查找方法，再用 get_method_doc 确认参数，最后调用本工具。'
      : rawName === 'search_methods' ? '按业务语义搜索 PandaData 方法；下一步应读取方法文档。' : ''
    const contractHint = rawName === 'call_pandadata' ? ` ${callPandadataContractHint(inputSchema)}` : ''
    return {
      name: publicName,
      description: `[PandaAI Data / PandaData] ${description}${workflow === '' ? '' : ` ${workflow}`}${contractHint}`,
      parameters: supportedSchema(inputSchema) as unknown as Record<string, unknown>,
      timeoutMs: 60_000,
      isConcurrencySafe: () => true,
      output: {
        schema: {
          type: 'object',
          properties: {
            content: { type: 'array', items: {} },
            structuredContent: {},
            provenance: {
              type: 'object',
              properties: {
                provider: { type: 'string', const: 'PandaData' },
                service: { type: 'string' },
                tool: { type: 'string' },
                method: { type: 'string' },
                parameters: {},
                retrievedAt: { type: 'string' },
                resultRef: { type: 'string' },
                asOf: { type: 'string' },
                warnings: { type: 'array', items: { type: 'string' } },
              },
              required: ['provider', 'service', 'tool', 'method', 'parameters', 'retrievedAt', 'resultRef', 'warnings'],
              additionalProperties: false,
            },
          },
          required: ['content', 'provenance'],
          additionalProperties: false,
        },
        render(_args: unknown, value: JsonValue): ContentBlock[] {
          const result = value as unknown as DataValue
          return [{ type: 'text', text: `${textFromContent(result.content)}\n\n[PandaData · ${result.provenance.method} · ${result.provenance.retrievedAt}]` }]
        },
        presentationMeta(_args: unknown, value: JsonValue): JsonValue {
          return presentationPreview(value as unknown as DataValue)
        },
      },
      execute: async (args, exec) => {
        if (this.client !== client || this.state !== 'ready') throw new Error('PandaData MCP is not connected')
        const suppliedParameters = typeof args === 'object' && args !== null ? args as Record<string, unknown> : {}
        const parameters = rawName === 'call_pandadata'
          ? adaptCallPandadataArguments(inputSchema, suppliedParameters)
          : suppliedParameters
        const result = await callToolWithRetry(client, rawName, parameters, exec.signal)
        const safe = jsonValue(result)
        const content = Array.isArray(safe.content) ? safe.content as JsonValue[] : [{ type: 'text', text: '(no output)' }]
        if (safe.isError === true) throw actionableError(textFromContent(content))
        const structuredContent = safe.structuredContent as JsonValue | undefined
          ?? structuredContentFromContent(content)
        const rows = structuredRows(structuredContent)
        const retrievedAt = new Date().toISOString()
        const serialized = JSON.stringify(structuredContent ?? content)
        const asOf = dataCutoff(rows)
        const method = methodFromCallParameters(parameters, rawName)
        return {
          content,
          ...(structuredContent === undefined ? {} : { structuredContent }),
          provenance: {
            provider: 'PandaData',
            service: PANDADATA_MCP_URL,
            tool: rawName,
            method,
            parameters: safeParameters(parameters),
            retrievedAt,
            resultRef: `sha256:${createHash('sha256').update(serialized).digest('hex')}`,
            ...(asOf === undefined ? {} : { asOf }),
            warnings: [],
          },
        } satisfies DataValue
      },
    }
  }

  private async clearGeneration(): Promise<void> {
    await this.syncChain.catch(() => {})
    for (const dispose of this.disposers.values()) dispose()
    this.disposers.clear()
    const client = this.client
    this.client = undefined
    if (client !== undefined) await client.close().catch(() => {})
  }
}

export async function apply(ctx: Context): Promise<void> {
  const service = new PandaAIDataService(ctx)
  ctx.effect(() => {
    const off = ctx.on('credentials/record-updated', key => {
      if (key === PANDADATA_CREDENTIAL_KEY) void service.refresh()
    })
    return async () => { off(); await service.dispose() }
  }, 'pandaai-data: authenticated MCP generation')
  ctx.connection.rpc.handle(PANDAAI_DATA_CHANNEL, async endpoint => {
    try {
      if (endpoint === 'status') return { ok: true, value: service.status() }
      if (endpoint === 'reconnect') { await service.refresh(); return { ok: true, value: service.status() } }
      return { ok: false, error: { code: 'bad-request', message: `unknown PandaAI Data endpoint: ${endpoint}`, details: { issues: [] } } }
    } catch (error) {
      return { ok: false, error: { code: 'internal', message: safeMessage(error), details: {} } }
    }
  }, { authority: 'loopback' })
  await service.refresh()
}
