import { strFromU8, unzipSync } from 'fflate'
import { describe, expect, it } from 'vitest'
import { csv, html, markdown, xlsx } from '../src/index.js'
import type { ResearchNotebook } from '../src/types.js'

const notebook: ResearchNotebook = {
  id: 'n1', title: '银行 <研究>', notes: '估值与风险', notesKind: 'inference', charts: [], createdAt: '2025-01-01', updatedAt: '2025-01-02',
  datasets: [{
    id: 'd1', name: '日线', columns: ['date', 'close', 'note'],
    rows: [{ date: '20250102', close: 10.5, note: 'a,b' }],
    kind: 'source', provenance: { provider: 'PandaData', method: 'get_stock_daily', retrievedAt: '2025-01-02T00:00:00Z', asOf: '20250102', resultRef: 'sha256:abc', warnings: ['mock warning'] },
    createdAt: '2025-01-02',
  }],
}

describe('PandaAI Research exports', () => {
  it('renders traceable markdown and quoted CSV', () => {
    expect(markdown(notebook)).toContain('PandaData / get\\_stock\\_daily')
    expect(markdown(notebook)).toContain('| date | close | note |')
    expect(markdown(notebook)).toContain('PandaData 原始事实')
    expect(markdown(notebook)).toContain('模型推断/人工判断')
    expect(markdown(notebook)).toContain('sha256:abc')
    expect(csv(notebook.datasets[0]!)).toContain('"a,b"')
  })

  it('escapes Markdown control syntax in untrusted report fields', () => {
    const dangerous = {
      ...notebook,
      title: '# [fake report]',
      notes: '<img src=x onerror=alert(1)>',
      datasets: [{ ...notebook.datasets[0]!, name: '[source]', columns: ['column'], rows: [{ column: '[link](javascript:alert(1))' }] }],
    }
    const output = markdown(dangerous)
    expect(output).toContain('\\# \\[fake report\\]')
    expect(output).toContain('\\<img')
    expect(output).not.toContain('\n<img')
    expect(output).toContain('\\[link\\]\\(javascript:alert')
  })

  it('escapes untrusted HTML values', () => {
    const output = html(notebook)
    expect(output).toContain('银行 &lt;研究&gt;')
    expect(output).not.toContain('<title>银行 <研究></title>')
    expect(output).toContain('get_stock_daily')
    expect(output).toContain('原始事实')
  })

  it('neutralizes spreadsheet formulas in CSV exports', () => {
    const dangerous = { ...notebook.datasets[0]!, rows: [{ date: '20250102', close: 1, note: '=HYPERLINK("bad")' }] }
    expect(csv(dangerous)).toContain("'=HYPERLINK")
  })

  it('creates a traceable XLSX archive using inline strings, never formulas', () => {
    const dangerous = {
      ...notebook,
      datasets: [{ ...notebook.datasets[0]!, rows: [{ date: '20250102', close: 1, note: '=HYPERLINK("bad")' }] }],
    }
    const files = unzipSync(xlsx(dangerous))
    expect(Object.keys(files)).toContain('xl/worksheets/sheet1.xml')
    expect(strFromU8(files['xl/workbook.xml']!)).toContain('PandaAI Sources')
    const dataSheet = strFromU8(files['xl/worksheets/sheet2.xml']!)
    expect(dataSheet).toContain('=HYPERLINK(&quot;bad&quot;)')
    expect(dataSheet).not.toContain('<f>')
  })
})
