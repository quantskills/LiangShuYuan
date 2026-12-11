import { useCallback, useEffect, useMemo, useState } from 'react'
import type { ClientConnectionRpc } from '@deepseek-ai/dsh-client-connection/client'
import { chartPoints, datasetView, normalizedChartPoints } from '../model.js'
import type {
  ResearchChart, ResearchChartType, ResearchDataset, ResearchExport, ResearchNotebook, ResearchNotebookSummary,
} from '../types.js'

const CHANNEL = '/pandaai-research'

async function call<T>(rpc: ClientConnectionRpc, endpoint: string, payload: unknown = {}): Promise<T> {
  const result = await rpc.call(CHANNEL, endpoint, payload)
  if (!result.ok) throw new Error(result.error.message)
  return result.value as T
}

export function download(file: ResearchExport): void {
  if (typeof URL.createObjectURL !== 'function') throw new Error('当前浏览器不支持文件下载。')
  const bytes = Uint8Array.from(atob(file.base64), char => char.charCodeAt(0))
  const url = URL.createObjectURL(new Blob([bytes], { type: file.mimeType }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = file.filename
  anchor.rel = 'noopener'
  anchor.style.display = 'none'
  document.body.append(anchor)
  try {
    anchor.click()
  } finally {
    anchor.remove()
    window.setTimeout(() => { URL.revokeObjectURL(url) }, 1_000)
  }
}

function ChartPreview({ dataset, type, xColumn, yColumn, title }: {
  dataset: ResearchDataset
  type: ResearchChartType
  xColumn: string
  yColumn: string
  title: string
}) {
  const raw = chartPoints(dataset, xColumn, yColumn).slice(-240)
  const points = normalizedChartPoints(raw)
  if (points.length < 1) return <p className="pandaai-research-no-chart">所选字段没有可绘制的数值。</p>
  const polyline = points.map(point => `${point.sx},${point.sy}`).join(' ')
  const area = `12,168 ${polyline} ${points.at(-1)?.sx ?? 588},168`
  const allValues = raw.flatMap(point => [point.low ?? point.y, point.high ?? point.y])
  const min = Math.min(...allValues), max = Math.max(...allValues), span = max - min || 1
  const sy = (value: number): number => 168 - ((value - min) / span) * 156
  return <svg className="pandaai-research-chart" viewBox="0 0 600 180" role="img" aria-label={`${title} ${type} chart`}>
    <title>{title}</title>
    <line className="grid" x1="12" y1="168" x2="588" y2="168" />
    {type === 'area' && <polygon className="area" points={area} />}
    {(type === 'line' || type === 'area') && <polyline className="line" points={polyline} />}
    {type === 'scatter' && points.map((point, index) => <circle key={index} cx={point.sx} cy={point.sy} r="2.5" />)}
    {type === 'bar' && points.map((point, index) => <rect key={index} x={point.sx - Math.max(1, 220 / points.length)} y={point.sy} width={Math.max(2, 440 / points.length)} height={168 - point.sy} />)}
    {type === 'candlestick' && points.map((point, index) => point.open === undefined || point.high === undefined || point.low === undefined || point.close === undefined
      ? <circle key={index} cx={point.sx} cy={point.sy} r="2" />
      : <g key={index} className={point.close >= point.open ? 'up' : 'down'}><line x1={point.sx} y1={sy(point.high)} x2={point.sx} y2={sy(point.low)} /><rect x={point.sx - 2.5} y={Math.min(sy(point.open), sy(point.close))} width="5" height={Math.max(1, Math.abs(sy(point.open) - sy(point.close)))} /></g>)}
  </svg>
}

function kindLabel(kind: ResearchDataset['kind']): string {
  return kind === 'source' ? '原始事实' : kind === 'calculation' ? '程序计算' : '模型推断'
}

function DatasetCard({ rpc, notebookId, dataset, onChange }: {
  rpc: ClientConnectionRpc
  notebookId: string
  dataset: ResearchDataset
  onChange(notebook: ResearchNotebook): Promise<void>
}) {
  const numeric = dataset.columns.filter(column => dataset.rows.some(row => Number.isFinite(Number(row[column]))))
  const [filter, setFilter] = useState('')
  const [sortColumn, setSortColumn] = useState('')
  const [direction, setDirection] = useState<'ascending' | 'descending'>('ascending')
  const [type, setType] = useState<ResearchChartType>('line')
  const [xColumn, setXColumn] = useState(dataset.columns.find(column => /date|time/iu.test(column)) ?? dataset.columns[0] ?? '')
  const [yColumn, setYColumn] = useState(dataset.columns.includes('close') ? 'close' : numeric[0] ?? '')
  const shown = useMemo(() => datasetView(dataset, { filter, ...(sortColumn === '' ? {} : { sortColumn, direction }) }), [dataset, direction, filter, sortColumn])
  const projected = useMemo(() => ({ ...dataset, rows: shown }), [dataset, shown])
  const remove = async (): Promise<void> => { await onChange(await call(rpc, 'remove-dataset', { id: notebookId, datasetId: dataset.id })) }
  const saveChart = async (): Promise<void> => {
    if (xColumn === '' || yColumn === '') return
    await onChange(await call(rpc, 'add-chart', { id: notebookId, title: `${dataset.name} · ${yColumn}`, type, datasetId: dataset.id, xColumn, yColumns: [yColumn] }))
  }
  return <article className="pandaai-research-dataset">
    <header><div><h4>{dataset.name}</h4><small><b>{kindLabel(dataset.kind)}</b> · {dataset.rows.length} 行 · {dataset.columns.length} 列 · {dataset.provenance.provider}{dataset.provenance.method === undefined ? '' : ` / ${dataset.provenance.method}`}</small></div><button type="button" className="danger" onClick={() => { void remove() }}>移除数据集</button></header>
    <details className="pandaai-research-provenance"><summary>来源与口径</summary><dl><dt>查询时间（UTC）</dt><dd>{dataset.provenance.retrievedAt}</dd>{dataset.provenance.asOf !== undefined && <><dt>数据截止</dt><dd>{dataset.provenance.asOf}</dd></>}{dataset.provenance.resultRef !== undefined && <><dt>结果引用</dt><dd><code>{dataset.provenance.resultRef}</code></dd></>}{dataset.provenance.parameters !== undefined && <><dt>参数</dt><dd><code>{JSON.stringify(dataset.provenance.parameters)}</code></dd></>}</dl>{(dataset.provenance.warnings ?? []).map(warning => <p className="warning" key={warning}>{warning}</p>)}</details>
    <div className="pandaai-research-controls"><label>筛选<input value={filter} onChange={event => { setFilter(event.target.value) }} placeholder="搜索任意字段" /></label><label>排序<select value={sortColumn} onChange={event => { setSortColumn(event.target.value) }}><option value="">原始顺序</option>{dataset.columns.map(column => <option key={column}>{column}</option>)}</select></label><button type="button" onClick={() => { setDirection(value => value === 'ascending' ? 'descending' : 'ascending') }}>{direction === 'ascending' ? '升序 ↑' : '降序 ↓'}</button></div>
    <div className="pandaai-research-chart-controls"><label>图表<select value={type} onChange={event => { setType(event.target.value as ResearchChartType) }}>{['line','bar','area','scatter','candlestick'].map(item => <option key={item}>{item}</option>)}</select></label><label>X<select value={xColumn} onChange={event => { setXColumn(event.target.value) }}>{dataset.columns.map(column => <option key={column}>{column}</option>)}</select></label><label>Y<select value={yColumn} onChange={event => { setYColumn(event.target.value) }}>{numeric.map(column => <option key={column}>{column}</option>)}</select></label><button type="button" disabled={yColumn === ''} onClick={() => { void saveChart() }}>保存图表</button></div>
    <ChartPreview dataset={projected} type={type} xColumn={xColumn} yColumn={yColumn} title={dataset.name} />
    <div className="pandaai-research-preview"><table><caption>{dataset.name} 数据预览</caption><thead><tr>{dataset.columns.slice(0, 12).map(column => <th key={column}>{column}</th>)}</tr></thead><tbody>{shown.slice(0, 50).map((row,index) => <tr key={index}>{dataset.columns.slice(0, 12).map(column => <td key={column}>{typeof row[column] === 'object' ? JSON.stringify(row[column]) : String(row[column] ?? '—')}</td>)}</tr>)}</tbody></table></div>
    {shown.length > 50 && <small>表格显示前 50 行；导出文件保留完整数据。</small>}
  </article>
}

function SavedChart({ chart, datasets, remove }: { chart: ResearchChart; datasets: ResearchDataset[]; remove(): void }) {
  const dataset = datasets.find(item => item.id === chart.datasetId)
  if (dataset === undefined) return <article className="pandaai-research-saved-chart is-missing"><strong>{chart.title}</strong><p>引用的数据集已失效。</p><button type="button" onClick={remove}>移除失效图表</button></article>
  return <article className="pandaai-research-saved-chart"><header><div><strong>{chart.title}</strong><small>{chart.type} · {chart.xColumn} → {chart.yColumns.join(', ')}</small></div><button type="button" onClick={remove}>移除</button></header><ChartPreview dataset={dataset} type={chart.type} xColumn={chart.xColumn} yColumn={chart.yColumns[0] ?? ''} title={chart.title} /></article>
}

export function ResearchPage({ rpc }: { rpc: ClientConnectionRpc }) {
  const [list, setList] = useState<ResearchNotebookSummary[]>([])
  const [active, setActive] = useState<ResearchNotebook>()
  const [title, setTitle] = useState('')
  const [message, setMessage] = useState('')
  const refresh = useCallback(async () => { setList(await call(rpc, 'list')) }, [rpc])
  useEffect(() => { void refresh().catch(error => { setMessage(error instanceof Error ? error.message : String(error)) }) }, [refresh])
  const update = async (notebook: ResearchNotebook): Promise<void> => { setActive(notebook); await refresh(); setMessage('已保存。') }
  const open = async (id: string): Promise<void> => { setActive(await call(rpc, 'get', { id })) }
  const create = async (): Promise<void> => { if (title.trim() === '') return; const notebook = await call<ResearchNotebook>(rpc, 'create', { title }); setTitle(''); setActive(notebook); await refresh() }
  const removeNotebook = async (): Promise<void> => { if (active === undefined) return; await call(rpc, 'delete', { id: active.id }); setActive(undefined); await refresh() }
  const saveNotes = async (): Promise<void> => { if (active === undefined) return; await update(await call(rpc, 'notes', { id: active.id, notes: active.notes })) }
  const exportFile = async (format: string): Promise<void> => { if (active === undefined) return; download(await call(rpc, 'export', { id: active.id, format })); setMessage(`${format.toUpperCase()} 已开始下载。`) }
  const removeChart = async (chartId: string): Promise<void> => { if (active === undefined) return; await update(await call(rpc, 'remove-chart', { id: active.id, chartId })) }
  const guarded = (action: () => Promise<void>): void => { setMessage(''); void action().catch(error => { setMessage(error instanceof Error ? error.message : String(error)) }) }
  return <section className="pandaai-research-page">
    <header><div><h2>PandaAI Research</h2><p>把 PandaData 查询整理成可复用、可追溯的金融研究工作区</p></div><div className="pandaai-research-create"><input value={title} maxLength={120} onChange={event => { setTitle(event.target.value) }} placeholder="新研究主题" aria-label="新研究主题"/><button type="button" onClick={() => { guarded(create) }}>创建</button></div></header>
    {message !== '' && <p role="status" className="pandaai-research-message">{message}</p>}
    <div className="pandaai-research-layout"><nav aria-label="研究工作区">{list.length === 0 ? <p>还没有研究工作区。也可以让模型调用 <code>pandaai_research_create</code>。</p> : list.map(item => <button type="button" key={item.id} data-active={active?.id === item.id} onClick={() => { guarded(() => open(item.id)) }}><strong>{item.title}</strong><small>{item.datasetCount} 个数据集 · {item.chartCount} 个图表 · {item.rowCount} 行</small></button>)}</nav>
      <main>{active === undefined ? <div className="pandaai-research-empty">选择一个研究工作区，或新建一个主题。PandaAI Data View 的结果卡片可直接保存到这里。</div> : <>
        <div className="pandaai-research-heading"><div><h3>{active.title}</h3><small>更新于 {new Date(active.updatedAt).toLocaleString()}</small></div><div>{['markdown','html','csv','xlsx'].map(format => <button key={format} type="button" onClick={() => { guarded(() => exportFile(format)) }}>{format.toUpperCase()}</button>)}<button className="danger" type="button" onClick={() => { guarded(removeNotebook) }}>删除</button></div></div>
        <label className="pandaai-research-notes"><span>研究备注（模型推断/人工判断，不作为 PandaData 原始事实）</span><textarea value={active.notes} maxLength={100000} onChange={event => { setActive({ ...active, notes: event.target.value }) }} placeholder="研究假设、结论和风险提示"/></label><button className="pandaai-research-save" type="button" onClick={() => { guarded(saveNotes) }}>保存备注</button>
        <div className="pandaai-research-datasets">{active.datasets.length === 0 ? <p className="pandaai-research-empty">暂无数据集。可在 PandaAI Data 查询卡片中选择“保存到 Research”。</p> : active.datasets.map(dataset => <DatasetCard key={dataset.id} rpc={rpc} notebookId={active.id} dataset={dataset} onChange={update}/>)}</div>
        {active.charts.length > 0 && <section className="pandaai-research-saved"><h3>已保存图表</h3>{active.charts.map(chart => <SavedChart key={chart.id} chart={chart} datasets={active.datasets} remove={() => { guarded(() => removeChart(chart.id)) }}/>)}</section>}
      </>}</main></div>
  </section>
}
