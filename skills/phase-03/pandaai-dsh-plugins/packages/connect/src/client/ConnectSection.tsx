import { useCallback, useEffect, useState } from 'react'
import type { ClientConnectionRpc } from '@deepseek-ai/dsh-client-connection/client'
import type { PandaAIConnectStatus } from '../types.js'
import { PANDAAI_CONNECT_CHANNEL } from '../constants.js'
import logoUrl from './assets/pandaai-logo.svg?data-url'

interface Props { rpc: ClientConnectionRpc }

type ViewState = PandaAIConnectStatus & { loading: boolean; message: string | undefined; authorizationUrl: string | undefined }

function displayError(error: unknown): string {
  const raw = error instanceof Error ? error.message : String(error)
  if (/failed to fetch|networkerror|load failed/iu.test(raw)) {
    return '无法连接 PandaData 服务，请检查本机网络后重试。'
  }
  return raw
}

function authorizationUrl(raw: string): string {
  const url = new URL(raw)
  const loopback = url.hostname === 'localhost' || url.hostname === '127.0.0.1' || url.hostname === '::1' || url.hostname === '[::1]'
  if (url.protocol !== 'https:' && !(url.protocol === 'http:' && loopback)) throw new Error('PandaData 授权地址不是安全的 HTTPS 地址。')
  return url.toString()
}

async function call<T>(rpc: ClientConnectionRpc, endpoint: string): Promise<T> {
  const result = await rpc.call(PANDAAI_CONNECT_CHANNEL, endpoint, {})
  if (!result.ok) throw new Error(result.error.message)
  return result.value as T
}

export function ConnectSection({ rpc }: Props) {
  const [state, setState] = useState<ViewState>({
    loading: true, state: 'disconnected', connected: false, inFlight: false, writable: false, serverUrl: '', message: undefined, authorizationUrl: undefined,
  })
  const refresh = useCallback(async () => {
    try {
      const status = await call<PandaAIConnectStatus>(rpc, 'status')
      setState(current => ({ ...status, loading: false, message: undefined, authorizationUrl: status.inFlight && current.inFlight ? current.authorizationUrl : undefined }))
    } catch (error) {
      setState(current => ({ ...current, loading: false, message: displayError(error) }))
    }
  }, [rpc])
  useEffect(() => { void refresh() }, [refresh])

  const begin = async (): Promise<void> => {
    setState(current => ({ ...current, loading: true, message: undefined }))
    try {
      const result = await call<{ status: 'connected' | 'waiting'; authorizationUrl?: string }>(rpc, 'begin')
      const safeUrl = result.authorizationUrl === undefined ? undefined : authorizationUrl(result.authorizationUrl)
      if (safeUrl !== undefined) window.open(safeUrl, '_blank', 'noopener,noreferrer')
      setState(current => ({ ...current, loading: false, state: result.status === 'waiting' ? 'authorizing' : 'connected', inFlight: result.status === 'waiting', authorizationUrl: safeUrl, message: result.status === 'waiting' ? '请在新页面完成 PandaData 授权，然后刷新状态。' : '连接成功。' }))
    } catch (error) {
      setState(current => ({ ...current, loading: false, message: displayError(error) }))
    }
  }
  const disconnect = async (): Promise<void> => {
    setState(current => ({ ...current, loading: true, message: undefined }))
    try { await call(rpc, 'disconnect'); await refresh() } catch (error) {
      setState(current => ({ ...current, loading: false, message: displayError(error) }))
    }
  }
  const cancelAuthorization = async (): Promise<void> => {
    setState(current => ({ ...current, loading: true, message: '正在取消授权…' }))
    try { await call(rpc, 'cancel'); await refresh() } catch (error) {
      setState(current => ({ ...current, loading: false, message: displayError(error) }))
    }
  }

  return <section className="pandaai-connect-page">
    <header><span className="pandaai-connect-badge"><img src={logoUrl} alt="" /></span><div><h2>PandaAI Connect</h2><p>安全连接 PandaData 金融数据服务</p></div></header>
    <div className="pandaai-connect-card">
      <div><strong>{state.state === 'connected' ? '已连接' : state.state === 'expiring' ? '授权即将过期' : state.state === 'authorizing' ? '等待授权' : state.state === 'reauthorize' ? '需要重新授权' : state.state === 'unavailable' ? '凭据存储不可用' : '未连接'}</strong><small>{state.serverUrl || 'PandaData MCP'}{state.expiresAt === undefined ? '' : ` · 到期 ${new Date(state.expiresAt).toLocaleString()}`}</small></div>
      <span className={state.connected ? 'is-connected' : 'is-offline'}>{state.connected ? 'Connected' : state.inFlight ? 'Authorizing' : 'Offline'}</span>
    </div>
    <p className="pandaai-connect-note">OAuth 令牌仅保存在 DeepSeek Harness 的本地凭据存储中，不会发送到浏览器插件。</p>
    {state.lastError !== undefined && <p className="pandaai-connect-error">{state.lastError}</p>}
    {state.message !== undefined && <p className="pandaai-connect-message" role="status">{state.message}</p>}
    {state.authorizationUrl !== undefined && <p className="pandaai-connect-auth-link"><a href={state.authorizationUrl} target="_blank" rel="noreferrer">如果授权页面没有自动打开，点击这里继续</a></p>}
    <div className="pandaai-connect-actions">
      <button type="button" disabled={state.loading || !state.writable} onClick={() => { void (state.inFlight ? cancelAuthorization() : state.connected ? disconnect() : begin()) }}>{state.loading ? '处理中…' : state.inFlight ? '取消授权' : state.connected ? '断开连接' : '连接 PandaData'}</button>
      <button type="button" disabled={state.loading} onClick={() => { void refresh() }}>刷新状态</button>
    </div>
  </section>
}
