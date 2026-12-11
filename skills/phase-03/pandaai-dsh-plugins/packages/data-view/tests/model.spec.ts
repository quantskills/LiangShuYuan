import { describe, expect, it } from 'vitest'
import type { ToolCallBlock } from '@deepseek-ai/dsh-client-runtime/client'
import { formatCell, modelFromBlock, rowsToCsv, sortRows } from '../src/client/data-model.js'

describe('PandaAI Data View model', () => {
  it('prefers bounded structured presentation metadata', () => {
    const block = {
      kind: 'tool-result', callId: 'c1', seq: 1, time: 1, callTime: 1,
      call: { name: 'mcp__pandadata__call_pandadata', argsRaw: '{"symbol":"000001.SZ"}' },
      content: [{ type: 'text', text: 'fallback' }], isError: false, callView: null, resultView: null, subCalls: [],
      meta: { kind: 'pandaai-data', preview: { data: [{ date: '20250102', close: 10.5 }, { date: '20250103', close: 10.8 }] }, provenance: { provider: 'PandaData', method: 'get_stock_daily', retrievedAt: '2025-01-03T00:00:00.000Z' } },
    } as unknown as ToolCallBlock
    const model = modelFromBlock(block)
    expect(model.args).toEqual({ symbol: '000001.SZ' })
    expect(model.columns).toEqual(['date', 'close'])
    expect(model.rows).toHaveLength(2)
    expect(model.rowCount).toBe(2)
    expect(model.truncated).toBe(false)
    expect(model.provenance?.method).toBe('get_stock_daily')
  })

  it('parses JSON text fallback and escapes CSV cells', () => {
    const block = {
      kind: 'tool-result', callId: 'c2', seq: 2, time: 2, callTime: 1,
      call: null, content: [{ type: 'text', text: '[{"name":"A, Inc.","note":"a\\nb"}]\n\n[PandaData · x · now]' }],
      isError: false, callView: null, resultView: null, subCalls: [],
    } as unknown as ToolCallBlock
    const model = modelFromBlock(block)
    expect(model.rows).toEqual([{ name: 'A, Inc.', note: 'a\nb' }])
    expect(rowsToCsv(model.rows, model.columns)).toContain('"A, Inc."')
    expect(rowsToCsv(model.rows, model.columns)).toContain('"a\nb"')
  })

  it('neutralizes spreadsheet formulas in headers and row cells', () => {
    const output = rowsToCsv([{ note: '=HYPERLINK("bad")', command: '@cmd' }], ['=column', 'note', 'command'])
    expect(output).toContain("'=column")
    expect(output).toContain("'=HYPERLINK")
    expect(output).toContain("'@cmd")
  })

  it('classifies failures and empty results without throwing away raw diagnostics', () => {
    const denied = {
      kind: 'tool-result', callId: 'c3', seq: 3, time: 3, callTime: 1,
      call: null, content: [{ type: 'text', text: 'permission denied for current 套餐' }],
      isError: true, callView: null, resultView: null, subCalls: [],
    } as unknown as ToolCallBlock
    expect(modelFromBlock(denied)).toMatchObject({ error: true, errorKind: 'permission', rowCount: 0 })

    const empty = { ...denied, callId: 'c4', isError: false, content: [{ type: 'text', text: '[]' }] } as unknown as ToolCallBlock
    expect(modelFromBlock(empty)).toMatchObject({ error: false, errorKind: 'empty', rows: [] })
  })

  it('sorts stably and formats financial dates, numbers, and missing values', () => {
    const rows = [{ code: '000002', close: 9.2 }, { code: '000001', close: 10.1 }, { code: '000003', close: 9.2 }]
    expect(sortRows(rows, 'close', 'ascending').map(row => row.code)).toEqual(['000002', '000003', '000001'])
    expect(sortRows(rows, 'code', 'descending')[0]?.code).toBe('000003')
    expect(formatCell('trade_date', '20250102')).toBe('2025-01-02')
    expect(formatCell('symbol', '000001.SZ')).toBe('000001.SZ')
    expect(formatCell('close', 12345.6789)).toBe('12,345.6789')
    expect(formatCell('close', null)).toBe('—')
  })
})
