import { afterEach, describe, expect, it, vi } from 'vitest'
import { Context } from '@deepseek-ai/cordis'
import type { CredentialKey } from '@deepseek-ai/dsh-credentials'
import type { ToolDefinition } from '@deepseek-ai/dsh-tools'
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js'
import { Server } from '@modelcontextprotocol/sdk/server/index.js'
import { CallToolRequestSchema, ListToolsRequestSchema } from '@modelcontextprotocol/sdk/types.js'
import { PandaAIDataService } from '../src/index.js'

const openServers: Server[] = []

afterEach(async () => {
  await Promise.all(openServers.splice(0).map(server => server.close().catch(() => {})))
})

interface MockOptions {
  duplicate?: boolean
  delayed?: boolean
  nestedCall?: boolean
  transientSearch?: boolean
  transientSearchResult?: boolean
  contentOnly?: boolean
  unknownShape?: boolean
}

async function harness(options: MockOptions = {}) {
  const ctx = new Context()
  const definitions = new Map<string, ToolDefinition>()
  const credentials = {
    describeRecord: async (_key: CredentialKey) => ({ configured: true, kind: 'grant' as const, writable: true }),
  }
  const tools = {
    register(definition: ToolDefinition) {
      definitions.set(definition.name, definition)
      return () => { if (definitions.get(definition.name) === definition) definitions.delete(definition.name) }
    },
  }
  ctx.provide('credentials', credentials as never)
  ctx.provide('tools', tools as never)

  const [clientTransport, serverTransport] = InMemoryTransport.createLinkedPair()
  const server = new Server({ name: 'mock-pandadata', version: '1.0.0' }, { capabilities: { tools: { listChanged: true } } })
  openServers.push(server)
  let generation = 1
  let searchFailures = 0
  const calls: Array<{ name: string; arguments: unknown }> = []
  const first = ['auth_status', 'sdk_status', 'list_methods']
  const second = options.duplicate
    ? ['auth_status', 'search_methods', 'get_method_doc', 'call_pandadata']
    : ['search_methods', 'get_method_doc', 'call_pandadata']
  server.setRequestHandler(ListToolsRequestSchema, request => {
    const names = request.params?.cursor === 'second' ? second : first
    return {
      tools: names.map(name => ({
        name: generation === 1 ? name : `${name}_v2`,
        description: `${name} mock`,
        inputSchema: name === 'call_pandadata'
          ? options.nestedCall
            ? { type: 'object', properties: { method: { type: 'string' }, parameters: { type: 'object', additionalProperties: true } }, required: ['method', 'parameters'], additionalProperties: false }
            : { type: 'object', properties: { method: { type: 'string' } }, required: ['method'], additionalProperties: false }
          : { type: 'object', additionalProperties: true },
      })),
      ...(request.params?.cursor === 'second' ? {} : { nextCursor: 'second' }),
    }
  })
  server.setRequestHandler(CallToolRequestSchema, async (request, extra) => {
    calls.push({ name: request.params.name, arguments: request.params.arguments })
    if (options.transientSearch && request.params.name === 'search_methods' && searchFailures === 0) {
      searchFailures += 1
      throw new Error('fetch failed')
    }
    if (options.transientSearchResult && request.params.name === 'search_methods' && searchFailures === 0) {
      searchFailures += 1
      return { isError: true, content: [{ type: 'text', text: 'fetch failed' }] }
    }
    if (options.delayed) {
      await new Promise<void>((resolve, reject) => {
        const timer = setTimeout(resolve, 10_000)
        extra.signal.addEventListener('abort', () => { clearTimeout(timer); reject(new Error('mock cancelled')) }, { once: true })
      })
    }
    if (request.params.name === 'auth_status') {
      return { isError: true, content: [{ type: 'text', text: 'permission denied for mock plan access_token=access-secret Bearer eyJabcdefghijklmnop' }] }
    }
    if (options.unknownShape) {
      return { content: [{ type: 'text', text: 'ok' }], structuredContent: { document: 'x'.repeat(400_000), metadata: { source: 'mock' } } }
    }
    const rows = Array.from({ length: 205 }, (_, index) => ({ date: `202501${String(index + 1).padStart(2, '0')}`, close: index + 10 }))
    return options.contentOnly
      ? { content: [{ type: 'text', text: JSON.stringify(rows) }] }
      : {
          content: [{ type: 'text', text: JSON.stringify(rows) }],
          structuredContent: { data: rows },
        }
  })
  await server.connect(serverTransport)
  const service = new PandaAIDataService(ctx, () => clientTransport)
  return {
    ctx,
    definitions,
    server,
    service,
    calls,
    advanceSchema: async () => { generation += 1; await server.sendToolListChanged() },
  }
}

describe('PandaAI Data mock MCP integration', () => {
  it('discovers paginated tools, preserves schema, calls data, and bounds presentation metadata', async () => {
    const h = await harness()
    await h.service.refresh()
    expect(h.service.status()).toMatchObject({ state: 'ready', toolCount: 6 })
    expect([...h.definitions]).toHaveLength(6)
    const tool = h.definitions.get('mcp__pandadata__call_pandadata')!
    expect(tool.parameters).toMatchObject({ required: ['method'], additionalProperties: false })
    expect(tool.description).toContain('先用 search_methods')

    const value = await tool.execute(
      { method: 'get_stock_daily' },
      { signal: new AbortController().signal } as never,
    ) as Record<string, unknown>
    expect(value.provenance).toMatchObject({ provider: 'PandaData', method: 'get_stock_daily', tool: 'call_pandadata' })
    const meta = tool.output.presentationMeta?.({}, value as never) as Record<string, unknown>
    const preview = meta.preview as { data: unknown[] }
    expect(preview.data).toHaveLength(200)
    expect(JSON.stringify(value)).toContain('202501205')
    await h.service.dispose()
    expect(h.definitions.size).toBe(0)
  })

  it('retries transient search failures and adapts direct method arguments to the server contract', async () => {
    const retry = await harness({ transientSearch: true })
    await retry.service.refresh()
    const search = retry.definitions.get('mcp__pandadata__search_methods')!
    await search.execute({ query: '中文行情' }, { signal: new AbortController().signal } as never)
    expect(retry.calls.filter(call => call.name === 'search_methods')).toHaveLength(2)
    await retry.service.dispose()

    const resultRetry = await harness({ transientSearchResult: true })
    await resultRetry.service.refresh()
    await expect(resultRetry.definitions.get('mcp__pandadata__search_methods')!.execute(
      { query: '中文行情' }, { signal: new AbortController().signal } as never,
    )).resolves.toBeDefined()
    expect(resultRetry.calls.filter(call => call.name === 'search_methods')).toHaveLength(2)
    await resultRetry.service.dispose()

    const nested = await harness({ nestedCall: true })
    await nested.service.refresh()
    const call = nested.definitions.get('mcp__pandadata__call_pandadata')!
    expect(call.description).toContain('parameters 对象')
    await call.execute({ method: 'get_stock_daily', symbol: '600519.SH', start_date: '20260820' }, { signal: new AbortController().signal } as never)
    expect(nested.calls.at(-1)?.arguments).toEqual({
      method: 'get_stock_daily',
      parameters: { symbol: '600519.SH', start_date: '20260820' },
    })
    await nested.service.dispose()
  })

  it('projects JSON-only MCP text into a bounded Data View preview', async () => {
    const h = await harness({ contentOnly: true })
    await h.service.refresh()
    const call = h.definitions.get('mcp__pandadata__call_pandadata')!
    const value = await call.execute({ method: 'get_stock_daily' }, { signal: new AbortController().signal } as never) as Record<string, unknown>
    expect(value).toHaveProperty('structuredContent')
    const meta = call.output.presentationMeta?.({}, value as never) as { preview: unknown[]; rowCount: number }
    expect(meta.rowCount).toBe(205)
    expect(meta.preview).toHaveLength(200)
    await h.service.dispose()
  })

  it('bounds unknown structured MCP shapes before persisting presentation metadata', async () => {
    const h = await harness({ unknownShape: true })
    await h.service.refresh()
    const call = h.definitions.get('mcp__pandadata__call_pandadata')!
    const value = await call.execute({ method: 'get_method_doc' }, { signal: new AbortController().signal } as never) as Record<string, unknown>
    const meta = call.output.presentationMeta?.({}, value as never) as { preview: Record<string, unknown> }
    expect(JSON.stringify(meta.preview).length).toBeLessThan(100_000)
    expect(String(meta.preview.document)).toContain('[truncated]')
    await h.service.dispose()
  })

  it('maps server errors, refreshes a changed tool list, and reports disconnects', async () => {
    const h = await harness()
    await h.service.refresh()
    const auth = h.definitions.get('mcp__pandadata__auth_status')!
    await expect(auth.execute({}, { signal: new AbortController().signal } as never)).rejects.toThrow(/permission denied/u)
    await expect(auth.execute({}, { signal: new AbortController().signal } as never)).rejects.not.toThrow(/access-secret|eyJabcdefghijklmnop/u)

    await h.advanceSchema()
    await vi.waitFor(() => { expect(h.service.status().tools).toContain('mcp__pandadata__call_pandadata_v2') })
    await h.server.close()
    await vi.waitFor(() => { expect(h.service.status().state).toBe('error') })
    expect(h.service.status().lastError).toMatch(/closed/u)
  })

  it('fails closed on duplicate public tool names and forwards cancellation', async () => {
    const duplicate = await harness({ duplicate: true })
    await duplicate.service.refresh()
    expect(duplicate.service.status()).toMatchObject({ state: 'error', toolCount: 0 })
    expect(duplicate.service.status().lastError).toMatch(/duplicate/u)

    const delayed = await harness({ delayed: true })
    await delayed.service.refresh()
    const call = delayed.definitions.get('mcp__pandadata__call_pandadata')!
    const controller = new AbortController()
    const running = call.execute({ method: 'slow' }, { signal: controller.signal } as never)
    controller.abort()
    await expect(running).rejects.toThrow()
    await delayed.service.dispose()
  })
})
