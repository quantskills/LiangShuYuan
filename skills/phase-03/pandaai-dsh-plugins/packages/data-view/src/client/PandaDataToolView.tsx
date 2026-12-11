import { useMemo, useState } from 'react'
import type { ClientConnectionRpc } from '@deepseek-ai/dsh-client-connection/client'
import type { ToolCallViewProps } from '@deepseek-ai/dsh-client-ui-tool/client'
import { formatCell, modelFromBlock, rowsToCsv, sortRows, type SortDirection } from './data-model'
import logoUrl from './assets/pandaai-logo.svg?data-url'

const TITLES: Record<string, string> = {
  mcp__pandadata__auth_status: 'PandaData 认证状态',
  mcp__pandadata__sdk_status: 'PandaData SDK 状态',
  mcp__pandadata__list_methods: 'PandaData 方法目录',
  mcp__pandadata__search_methods: '搜索金融数据方法',
  mcp__pandadata__get_method_doc: '读取数据方法文档',
  mcp__pandadata__call_pandadata: '调用 PandaData',
}

export function download(name: string, type: string, text: string): void {
  if (typeof URL.createObjectURL !== 'function') throw new Error('当前浏览器不支持文件下载。')
  const blob = new Blob([text], { type })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = name
  anchor.rel = 'noopener'
  anchor.style.display = 'none'
  document.body.append(anchor)
  try {
    anchor.click()
  } finally {
    anchor.remove()
    // Keep the object URL alive long enough for Chromium/WebKit to start the download.
    window.setTimeout(() => { URL.revokeObjectURL(url) }, 1_000)
  }
}

export async function copyText(text: string): Promise<void> {
  try {
    if (navigator.clipboard !== undefined) {
      await navigator.clipboard.writeText(text)
      return
    }
  } catch {}

  const textarea = document.createElement('textarea')
  textarea.value = text
  textarea.setAttribute('readonly', '')
  textarea.style.position = 'fixed'
  textarea.style.opacity = '0'
  document.body.append(textarea)
  try {
    textarea.focus()
    textarea.select()
    if (typeof document.execCommand !== 'function' || !document.execCommand('copy')) {
      throw new Error('当前浏览器不允许访问剪贴板。')
    }
  } finally {
    textarea.remove()
  }
}

const ERRORS = {
  auth: 'PandaData 登录已失效，请前往 PandaAI Connect 重新授权。',
  permission: '当前 PandaData 套餐可能没有此数据权限。请检查套餐或改用其他方法。',
  parameters: '请求参数不符合方法要求。请先读取方法文档，并检查日期与证券代码格式。',
  network: 'PandaData 服务暂时不可用。请稍后重试，或在 PandaAI Data View 中重新连接。',
  empty: '查询成功，但 PandaData 没有返回匹配数据。可检查证券代码和日期范围。',
  unknown: 'PandaData 调用未完成。请展开原始结果查看服务端信息。',
}

interface NotebookSummary { id: string; title: string }

async function researchCall<T>(rpc: ClientConnectionRpc, endpoint: string, payload: unknown = {}): Promise<T> {
  const result = await rpc.call('/pandaai-research', endpoint, payload)
  if (!result.ok) throw new Error(result.error.message)
  return result.value as T
}

export function PandaDataToolView({ toolName, block, inspect, rpc }: ToolCallViewProps & { rpc?: ClientConnectionRpc }) {
  const model = modelFromBlock(block)
  const [sort, setSort] = useState<{ column: string; direction: SortDirection }>()
  const [hidden, setHidden] = useState<Set<string>>(() => new Set())
  const [page, setPage] = useState(0)
  const [notebooks, setNotebooks] = useState<NotebookSummary[]>()
  const [notebookId, setNotebookId] = useState('')
  const [researchMessage, setResearchMessage] = useState('')
  const [actionMessage, setActionMessage] = useState('')
  const pageSize = 50
  const visibleColumns = model.columns.filter(column => !hidden.has(column))
  const sortedRows = useMemo(
    () => sort === undefined ? model.rows : sortRows(model.rows, sort.column, sort.direction),
    [model.rows, sort],
  )
  const pageCount = Math.max(1, Math.ceil(sortedRows.length / pageSize))
  const safePage = Math.min(page, pageCount - 1)
  const visibleRows = sortedRows.slice(safePage * pageSize, (safePage + 1) * pageSize)
  const summary = Object.values(model.args).find(value => typeof value === 'string')
  const exportCsv = (): void => {
    try {
      download(`pandadata-${new Date().toISOString().slice(0, 10)}.csv`, 'text/csv;charset=utf-8', `\uFEFF${rowsToCsv(sortedRows, visibleColumns)}`)
      setActionMessage('CSV 已开始下载。')
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : String(error))
    }
  }
  const exportJson = (): void => {
    try {
      download(`pandadata-${new Date().toISOString().slice(0, 10)}.json`, 'application/json;charset=utf-8', JSON.stringify(model.rows, null, 2))
      setActionMessage('JSON 已开始下载。')
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : String(error))
    }
  }
  const copy = (): void => {
    void copyText(rowsToCsv(sortedRows, visibleColumns))
      .then(() => { setActionMessage('已复制到剪贴板。') })
      .catch(error => { setActionMessage(error instanceof Error ? error.message : String(error)) })
  }
  const changeSort = (column: string): void => {
    setPage(0)
    setSort(current => current?.column === column
      ? { column, direction: current.direction === 'ascending' ? 'descending' : 'ascending' }
      : { column, direction: 'ascending' })
  }
  const toggleColumn = (column: string): void => {
    setHidden(current => {
      const next = new Set(current)
      if (next.has(column)) next.delete(column)
      else if (next.size < model.columns.length - 1) next.add(column)
      return next
    })
  }
  const saveToResearch = async (id: string): Promise<void> => {
    if (rpc === undefined) return
    const provenance = model.provenance ?? {}
    const warnings = [...(provenance.warnings ?? []), ...(model.truncated ? [`仅保存当前卡片可见的前 ${model.rows.length} 行；完整结果请从来源引用恢复。`] : [])]
    await researchCall(rpc, 'save-dataset', {
      id,
      name: provenance.method ?? TITLES[toolName] ?? 'PandaData 查询结果',
      rows: model.rows,
      kind: 'source',
      provider: provenance.provider ?? 'PandaData',
      ...(provenance.method === undefined ? {} : { method: provenance.method }),
      parameters: provenance.parameters ?? model.args,
      ...(provenance.retrievedAt === undefined ? {} : { retrievedAt: provenance.retrievedAt }),
      ...(provenance.asOf === undefined ? {} : { asOf: provenance.asOf }),
      ...(provenance.resultRef === undefined ? {} : { resultRef: provenance.resultRef }),
      warnings,
    })
    setResearchMessage('已保存到 PandaAI Research。')
  }
  const prepareResearch = async (): Promise<void> => {
    if (rpc === undefined) return
    setResearchMessage('正在读取研究工作区…')
    const list = await researchCall<NotebookSummary[]>(rpc, 'list')
    if (list.length === 0) {
      const created = await researchCall<NotebookSummary>(rpc, 'create', { title: `PandaData 研究 ${new Date().toISOString().slice(0, 10)}` })
      await saveToResearch(created.id)
      return
    }
    setNotebooks(list)
    setNotebookId(list[0]?.id ?? '')
    setResearchMessage('请选择研究工作区。')
  }
  return <details className="pandaai-data-tool" open={model.done && model.rows.length > 0}>
    <summary><span className={model.error ? 'is-error' : model.done ? 'is-ok' : 'is-running'}><img src={logoUrl} alt="" /></span><strong>{TITLES[toolName] ?? 'PandaAI Data'}</strong><small>{typeof summary === 'string' ? summary : model.done ? `${model.rowCount} rows` : '运行中…'}</small></summary>
    <div className="pandaai-data-body">
      {model.rows.length > 0 ? <>
        <div className="pandaai-data-toolbar"><span>{model.rowCount} 行 · {model.columns.length} 列{model.truncated ? ` · 当前展示前 ${model.rows.length} 行` : ''}</span><button type="button" onClick={copy}>复制</button><button type="button" onClick={exportJson}>JSON</button><button type="button" onClick={exportCsv}>CSV</button>{rpc !== undefined && <button type="button" onClick={() => { void prepareResearch().catch(error => { setResearchMessage(error instanceof Error ? error.message : String(error)) }) }}>保存到 Research</button>}{inspect !== undefined && <button type="button" onClick={inspect}>查看轨迹</button>}</div>
        {actionMessage !== '' && <p className="pandaai-data-action-message" role="status">{actionMessage}</p>}
        {notebooks !== undefined && <div className="pandaai-data-research"><select aria-label="PandaAI Research 工作区" value={notebookId} onChange={event => { setNotebookId(event.target.value) }}>{notebooks.map(notebook => <option value={notebook.id} key={notebook.id}>{notebook.title}</option>)}</select><button type="button" disabled={notebookId === ''} onClick={() => { void saveToResearch(notebookId).catch(error => { setResearchMessage(error instanceof Error ? error.message : String(error)) }) }}>确认保存</button></div>}
        {researchMessage !== '' && <p className="pandaai-data-research-message" role="status">{researchMessage}</p>}
        <details className="pandaai-data-columns"><summary>列显示</summary>{model.columns.map(column => <label key={column}><input type="checkbox" checked={!hidden.has(column)} onChange={() => { toggleColumn(column) }}/>{column}</label>)}</details>
        <div className="pandaai-data-table-wrap"><table><caption>PandaData 金融数据结果</caption><thead><tr>{visibleColumns.map(column => <th key={column} aria-sort={sort?.column === column ? sort.direction : 'none'}><button type="button" onClick={() => { changeSort(column) }}>{column}{sort?.column === column ? sort.direction === 'ascending' ? ' ↑' : ' ↓' : ''}</button></th>)}</tr></thead><tbody>{visibleRows.map((row, index) => <tr key={safePage * pageSize + index}>{visibleColumns.map(column => <td key={column}>{formatCell(column, row[column])}</td>)}</tr>)}</tbody></table></div>
        {pageCount > 1 && <div className="pandaai-data-pagination"><button type="button" disabled={safePage === 0} onClick={() => { setPage(value => Math.max(0, value - 1)) }}>上一页</button><span>{safePage + 1} / {pageCount}</span><button type="button" disabled={safePage >= pageCount - 1} onClick={() => { setPage(value => Math.min(pageCount - 1, value + 1)) }}>下一页</button></div>}
      </> : model.done ? <div className={`pandaai-data-empty ${model.error ? 'is-error' : ''}`} role={model.error ? 'alert' : 'status'}><strong>{ERRORS[model.errorKind ?? 'unknown']}</strong><pre>{model.text || '(no output)'}</pre></div> : <p aria-live="polite">正在向 PandaData 请求金融数据…</p>}
      {model.provenance !== undefined && <footer><span>来源：{model.provenance.provider ?? 'PandaData'}</span><span>方法：{model.provenance.method ?? 'unknown'}</span>{model.provenance.asOf !== undefined && <span>数据截止：{model.provenance.asOf}</span>}<span>查询时间：{model.provenance.retrievedAt ?? ''}</span>{model.provenance.resultRef !== undefined && <code>{model.provenance.resultRef.slice(0, 24)}…</code>}</footer>}
    </div>
  </details>
}
