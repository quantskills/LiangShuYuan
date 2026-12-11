// @vitest-environment jsdom

import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { ConnectSection } from '../src/client/ConnectSection.js'

afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('PandaAI Connect client', () => {
  it('renders safe status and opens the official authorization URL', async () => {
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    const rpc = {
      call: vi.fn(async (_channel: string, endpoint: string) => endpoint === 'status'
        ? { ok: true, value: { state: 'disconnected', connected: false, inFlight: false, writable: true, serverUrl: 'https://pandadatamcp.pandaaiquant.com/mcp' } }
        : { ok: true, value: { status: 'waiting', authorizationUrl: 'https://auth.panda.example/start' } }),
    }
    render(<ConnectSection rpc={rpc as never} />)
    await screen.findByText('未连接')
    expect(document.querySelector('.pandaai-connect-badge img')?.getAttribute('src')).toMatch(/^data:image\/svg\+xml(?:;base64,|,)/u)
    expect(screen.getByText(/令牌仅保存在/u)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '连接 PandaData' }))
    await screen.findByText(/新页面完成/u)
    expect(open).toHaveBeenCalledWith('https://auth.panda.example/start', '_blank', 'noopener,noreferrer')
    expect(document.body.textContent).not.toMatch(/access[_-]?token|refresh[_-]?token/iu)
  })

  it('disconnects a connected account and refreshes the status', async () => {
    let connected = true
    const rpc = {
      call: vi.fn(async (_channel: string, endpoint: string) => {
        if (endpoint === 'disconnect') connected = false
        return { ok: true, value: { state: connected ? 'connected' : 'disconnected', connected, inFlight: false, writable: true, serverUrl: 'PandaData' } }
      }),
    }
    render(<ConnectSection rpc={rpc as never} />)
    await screen.findByText('已连接')
    fireEvent.click(screen.getByRole('button', { name: '断开连接' }))
    await waitFor(() => { expect(screen.getByText('未连接')).toBeTruthy() })
    expect(rpc.call).toHaveBeenCalledWith('/pandaai-connect', 'disconnect', {})
  })

  it('rejects non-HTTPS authorization URLs before opening a browser window', async () => {
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    const rpc = {
      call: vi.fn(async (_channel: string, endpoint: string) => endpoint === 'status'
        ? { ok: true, value: { state: 'disconnected', connected: false, inFlight: false, writable: true, serverUrl: 'PandaData' } }
        : { ok: true, value: { status: 'waiting', authorizationUrl: 'javascript:alert(1)' } }),
    }
    render(<ConnectSection rpc={rpc as never} />)
    await screen.findByText('未连接')
    fireEvent.click(screen.getByRole('button', { name: '连接 PandaData' }))
    await screen.findByText(/安全的 HTTPS/u)
    expect(open).not.toHaveBeenCalled()
  })

  it('cancels an in-flight authorization so it can be retried', async () => {
    let inFlight = true
    const rpc = {
      call: vi.fn(async (_channel: string, endpoint: string) => {
        if (endpoint === 'cancel') inFlight = false
        return { ok: true, value: { state: inFlight ? 'authorizing' : 'disconnected', connected: false, inFlight, writable: true, serverUrl: 'PandaData' } }
      }),
    }
    render(<ConnectSection rpc={rpc as never} />)
    await screen.findByText('等待授权')
    fireEvent.click(screen.getByRole('button', { name: '取消授权' }))
    await waitFor(() => { expect(screen.getByText('未连接')).toBeTruthy() })
    expect(rpc.call).toHaveBeenCalledWith('/pandaai-connect', 'cancel', {})
    expect(screen.getByRole('button', { name: '连接 PandaData' })).toBeTruthy()
  })
})
