import { useCallback, useEffect, useState } from 'react'
import type { ClientConnectionRpc } from '@deepseek-ai/dsh-client-connection/client'
import type { PandaAIDataStatus } from '@panda-ai/dsh-data'

const PANDAAI_DATA_CHANNEL = '/pandaai-data'

export function DataViewSettings({ rpc }: { rpc: ClientConnectionRpc }) {
  const [status, setStatus] = useState<PandaAIDataStatus>({ state: 'disconnected', toolCount: 0, tools: [] })
  const [message, setMessage] = useState('')
  const call = useCallback(async (endpoint: string) => {
    const result = await rpc.call(PANDAAI_DATA_CHANNEL, endpoint, {})
    if (!result.ok) throw new Error(result.error.message)
    setStatus(result.value as PandaAIDataStatus)
  }, [rpc])
  useEffect(() => { void call('status').catch(error => { setMessage(error instanceof Error ? error.message : String(error)) }) }, [call])
  return <section className="pandaai-data-settings">
    <h2>PandaAI Data View</h2><p>金融数据表格、来源标识与导出能力</p>
    <div className="pandaai-data-status"><strong>{status.state === 'ready' ? 'PandaData 已就绪' : status.state === 'connecting' ? '正在连接' : status.state === 'error' ? '连接异常' : '尚未连接'}</strong><span>{status.toolCount} 个数据工具</span></div>
    {status.lastError !== undefined && <p className="pandaai-data-error">{status.lastError}</p>}{message !== '' && <p>{message}</p>}
    <button type="button" onClick={() => { setMessage(''); void call('reconnect').catch(error => { setMessage(error instanceof Error ? error.message : String(error)) }) }}>重新连接</button>
    {status.tools.length > 0 && <ul>{status.tools.map(tool => <li key={tool}>{tool}</li>)}</ul>}
  </section>
}
