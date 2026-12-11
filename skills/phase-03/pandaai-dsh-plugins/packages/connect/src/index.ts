/** PandaAI Connect: OAuth/PKCE ownership and a safe Host-to-Client status seam. */

import { randomBytes } from 'node:crypto'
import type { IncomingMessage, ServerResponse } from 'node:http'
import { Context, Service } from '@deepseek-ai/cordis'
import {
  credentialKey,
  type CredentialKey,
  type CredentialRecord,
  type GrantRecord,
} from '@deepseek-ai/dsh-credentials'
import type { AuthorizationSession } from '@deepseek-ai/dsh-authorization'
import type { OAuthClientInformationMixed, OAuthClientMetadata, OAuthTokens } from '@modelcontextprotocol/sdk/shared/auth.js'
import {
  UnauthorizedError,
  type OAuthClientProvider,
  type OAuthDiscoveryState,
} from '@modelcontextprotocol/sdk/client/auth.js'
import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js'
import type {} from '@deepseek-ai/dsh-client-connection'
import type {} from '@deepseek-ai/dsh-host-webserver'
import {
  PANDAAI_CONNECT_CHANNEL,
  PANDAAI_OAUTH_CALLBACK_PATH,
  PANDADATA_MCP_URL,
} from './constants.js'
import type { PandaAIConnectStatus } from './types.js'

export * from './constants.js'
export type * from './types.js'

export const name = 'pandaai-connect'
export const inject = ['authorization', 'connection', 'credentials', 'webServer']
export const PANDADATA_CREDENTIAL_KEY: CredentialKey = credentialKey('pandaai-connect', 'pandadata')

interface PandaDataGrantPayload {
  version: 1
  serverUrl: string
  clientInformation?: OAuthClientInformationMixed
  tokens?: OAuthTokens
  discoveryState?: OAuthDiscoveryState
  validatedAt?: string
  expiresAt?: string
}

declare module '@deepseek-ai/cordis' {
  interface Context {
    pandaaiConnect: PandaAIConnectService
  }
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function readGrant(record: CredentialRecord | undefined): PandaDataGrantPayload {
  if (record?.kind !== 'grant' || !isObject(record.payload) || record.payload.version !== 1) {
    return { version: 1, serverUrl: PANDADATA_MCP_URL }
  }
  const payload = record.payload as unknown as PandaDataGrantPayload
  return {
    version: 1,
    serverUrl: typeof payload.serverUrl === 'string' ? payload.serverUrl : PANDADATA_MCP_URL,
    ...(payload.clientInformation === undefined ? {} : { clientInformation: payload.clientInformation }),
    ...(payload.tokens === undefined ? {} : { tokens: payload.tokens }),
    ...(payload.discoveryState === undefined ? {} : { discoveryState: payload.discoveryState }),
    ...(payload.validatedAt === undefined ? {} : { validatedAt: payload.validatedAt }),
    ...(payload.expiresAt === undefined ? {} : { expiresAt: payload.expiresAt }),
  }
}

export function safeMessage(error: unknown): string {
  const raw = error instanceof Error ? error.message : String(error)
  return raw
    .replace(/([?&](?:code|token|state|refresh_token|access_token|client_secret|api[_-]?key)=)[^&\s]+/giu, '$1[redacted]')
    .replace(/(["']?(?:access_token|refresh_token|client_secret|api[_-]?key|password|secret|cookie|authorization)["']?\s*[:=]\s*["']?)[^"',\s}&]+/giu, '$1[redacted]')
    .replace(/\bBearer\s+[A-Za-z0-9._~+/-]{8,}={0,2}\b/giu, 'Bearer [redacted]')
    .replace(/\b(?:sk|pk|eyJ)[A-Za-z0-9._~+/-]{12,}={0,2}\b/gu, '[redacted]')
    .slice(0, 240)
}

/** Host-only MCP OAuth provider. Its secret-bearing methods are never exposed through RPC. */
export class PandaDataOAuthProvider implements OAuthClientProvider {
  private verifier = ''

  constructor(
    private readonly ctx: Context,
    readonly redirectUrl: string,
    private readonly oauthState: string,
    private readonly onRedirect: (url: URL) => void,
  ) {}

  get clientMetadata(): OAuthClientMetadata {
    return {
      client_name: 'PandaAI Connect for DeepSeek Harness',
      redirect_uris: [this.redirectUrl],
      grant_types: ['authorization_code', 'refresh_token'],
      response_types: ['code'],
      token_endpoint_auth_method: 'none',
    }
  }

  state(): string { return this.oauthState }

  async clientInformation(): Promise<OAuthClientInformationMixed | undefined> {
    return readGrant(await this.ctx.credentials.readRecord(PANDADATA_CREDENTIAL_KEY)).clientInformation
  }

  async saveClientInformation(clientInformation: OAuthClientInformationMixed): Promise<void> {
    await this.update({ clientInformation })
  }

  async tokens(): Promise<OAuthTokens | undefined> {
    return readGrant(await this.ctx.credentials.readRecord(PANDADATA_CREDENTIAL_KEY)).tokens
  }

  async saveTokens(tokens: OAuthTokens): Promise<void> {
    const now = Date.now()
    const seconds = typeof tokens.expires_in === 'number' && Number.isFinite(tokens.expires_in) ? Math.max(0, tokens.expires_in) : undefined
    await this.update({
      tokens,
      validatedAt: new Date(now).toISOString(),
      ...(seconds === undefined ? {} : { expiresAt: new Date(now + seconds * 1_000).toISOString() }),
    })
  }

  redirectToAuthorization(authorizationUrl: URL): void { this.onRedirect(authorizationUrl) }
  saveCodeVerifier(codeVerifier: string): void { this.verifier = codeVerifier }
  codeVerifier(): string { return this.verifier }

  async saveDiscoveryState(discoveryState: OAuthDiscoveryState): Promise<void> {
    await this.update({ discoveryState })
  }

  async discoveryState(): Promise<OAuthDiscoveryState | undefined> {
    return readGrant(await this.ctx.credentials.readRecord(PANDADATA_CREDENTIAL_KEY)).discoveryState
  }

  async invalidateCredentials(scope: 'all' | 'client' | 'tokens' | 'verifier' | 'discovery'): Promise<void> {
    if (scope === 'all') {
      this.verifier = ''
      await this.ctx.credentials.deleteRecord(PANDADATA_CREDENTIAL_KEY)
      return
    }
    if (scope === 'verifier') {
      this.verifier = ''
      return
    }
    await this.ctx.credentials.modifyRecord(PANDADATA_CREDENTIAL_KEY, async current => {
      const next = readGrant(current)
      if (scope === 'client') delete next.clientInformation
    if (scope === 'tokens') { delete next.tokens; delete next.expiresAt }
      if (scope === 'discovery') delete next.discoveryState
      return { kind: 'grant', payload: next }
    })
  }

  private async update(patch: Partial<PandaDataGrantPayload>): Promise<void> {
    await this.ctx.credentials.modifyRecord(PANDADATA_CREDENTIAL_KEY, async current => ({
      kind: 'grant',
      payload: { ...readGrant(current), ...patch },
    } satisfies GrantRecord))
  }
}

interface PendingCallback {
  state: string
  resolve(code: string): void
  reject(error: Error): void
  cleanup(): void
}

export interface OAuthCallbackResult {
  status: 200 | 400
  message: string
}

/**
 * One-shot OAuth callback state machine. Keeping this independent from the
 * HTTP server makes expiry, cancellation, state mismatch, and replacement
 * deterministic and directly testable.
 */
export class OAuthCallbackBroker {
  private pending: PendingCallback | undefined

  begin(state: string, signal: AbortSignal, timeoutMs = 5 * 60_000): Promise<string> {
    if (signal.aborted) {
      const rejected = Promise.reject<string>(new Error('authorization cancelled'))
      // A flow may be withdrawn before it starts awaiting the callback. Mark
      // the rejection as handled while preserving it for the eventual caller.
      void rejected.catch(() => {})
      return rejected
    }
    this.cancel(new Error('authorization replaced by a newer attempt'))
    const pending = new Promise<string>((resolve, reject) => {
      let timer: ReturnType<typeof setTimeout> | undefined
      const onAbort = (): void => { this.cancel(new Error('authorization cancelled')) }
      const cleanup = (): void => {
        if (timer !== undefined) clearTimeout(timer)
        signal.removeEventListener('abort', onAbort)
      }
      const settle = (fn: () => void): void => {
        const current = this.pending
        if (current?.state !== state) return
        this.pending = undefined
        current.cleanup()
        fn()
      }
      this.pending = {
        state,
        resolve: code => { settle(() => { resolve(code) }) },
        reject: error => { settle(() => { reject(error) }) },
        cleanup,
      }
      signal.addEventListener('abort', onAbort, { once: true })
      timer = setTimeout(() => {
        this.cancel(new Error('authorization callback expired'))
      }, timeoutMs)
      timer.unref?.()
    })
    // `authorize()` cancels this promise when a transport fails before it
    // reaches the callback. Keep that expected cleanup from becoming an
    // unhandled rejection that terminates the Host process.
    void pending.catch(() => {})
    return pending
  }

  accept(url: URL): OAuthCallbackResult {
    const pending = this.pending
    const state = url.searchParams.get('state')
    const code = url.searchParams.get('code')
    const oauthError = url.searchParams.get('error')
    if (pending === undefined || state === null || state !== pending.state) {
      return { status: 400, message: 'PandaAI Connect：授权回调无效或已过期。' }
    }
    if (oauthError !== null || code === null || code.length === 0) {
      pending.reject(new Error(`PandaData authorization failed${oauthError === null ? '' : `: ${oauthError}`}`))
      return { status: 400, message: 'PandaAI Connect：授权未完成，请返回应用重试。' }
    }
    pending.resolve(code)
    return { status: 200, message: 'PandaAI Connect：授权信息已收到，可以关闭此页面并返回应用。' }
  }

  cancel(error = new Error('authorization cancelled')): void {
    const pending = this.pending
    if (pending === undefined) return
    pending.reject(error)
  }

  get active(): boolean { return this.pending !== undefined }
}

/** Service shared with PandaAI Data. Secret-bearing provider methods never cross RPC. */
export class PandaAIConnectService extends Service {
  private readonly callbacks = new OAuthCallbackBroker()
  private lastError: string | undefined

  constructor(ctx: Context) { super(ctx, 'pandaaiConnect') }

  /** Create an authenticated MCP transport for a Host consumer such as PandaAI Data. */
  createTransport(): StreamableHTTPClientTransport {
    const redirectUrl = this.callbackUrl()
    const provider = new PandaDataOAuthProvider(
      this.ctx,
      redirectUrl,
      randomBytes(24).toString('base64url'),
      () => { throw new UnauthorizedError('PandaData authorization is required in PandaAI Connect settings') },
    )
    return new StreamableHTTPClientTransport(new URL(PANDADATA_MCP_URL), { authProvider: provider })
  }

  async status(): Promise<PandaAIConnectStatus> {
    const info = await this.ctx.credentials.describeRecord(PANDADATA_CREDENTIAL_KEY)
    const grant = readGrant(await this.ctx.credentials.readRecord(PANDADATA_CREDENTIAL_KEY))
    const connected = typeof grant.tokens?.access_token === 'string' && grant.tokens.access_token.length > 0
    const inFlight = this.ctx.authorization.describe(PANDADATA_CREDENTIAL_KEY)?.inFlight ?? false
    const expiresAt = grant.expiresAt
    const remaining = expiresAt === undefined ? undefined : Date.parse(expiresAt) - Date.now()
    const state: PandaAIConnectStatus['state'] = !info.writable
      ? 'unavailable'
      : inFlight ? 'authorizing'
        : !connected ? (this.lastError === undefined ? 'disconnected' : 'reauthorize')
          : remaining !== undefined && remaining <= 5 * 60_000 ? 'expiring' : 'connected'
    return {
      state,
      connected,
      inFlight,
      writable: info.writable,
      serverUrl: PANDADATA_MCP_URL,
      ...(expiresAt === undefined ? {} : { expiresAt }),
      ...(this.lastError === undefined ? {} : { lastError: this.lastError }),
    }
  }

  async begin(): Promise<{ status: 'connected' | 'waiting'; authorizationUrl?: string }> {
    const current = await this.status()
    if (current.connected && !current.inFlight) return { status: 'connected' }
    if (current.inFlight) return { status: 'waiting' }
    this.lastError = undefined

    let revealUrl!: (url: string) => void
    const url = new Promise<string>((resolve) => { revealUrl = resolve })
    const attempt = this.ctx.authorization.begin({
      key: PANDADATA_CREDENTIAL_KEY,
      interaction: {
        notify: notice => { if (notice.url !== undefined) revealUrl(notice.url) },
        prompt: async () => { throw new Error('PandaData OAuth does not use typed prompts') },
      },
    })
    void attempt.catch((error: unknown) => { this.lastError = safeMessage(error) })

    return Promise.race([
      url.then(authorizationUrl => ({ status: 'waiting' as const, authorizationUrl })),
      attempt.then(outcome => ({ status: outcome.status === 'authorized' ? 'connected' as const : 'waiting' as const })),
    ])
  }

  async disconnect(): Promise<void> {
    await this.cancel()
    await this.ctx.credentials.deleteRecord(PANDADATA_CREDENTIAL_KEY)
  }

  /** Stop the current browser authorization attempt without deleting a grant. */
  async cancel(): Promise<void> {
    this.ctx.authorization.cancel(PANDADATA_CREDENTIAL_KEY)
    this.callbacks.cancel()
    this.lastError = undefined
    // AuthorizationService.cancel() aborts the flow but does not await its
    // cleanup. Wait briefly so the next click can start a fresh attempt rather
    // than racing the previous flow's finally block.
    for (let attempt = 0; attempt < 40; attempt += 1) {
      if (!(this.ctx.authorization.describe(PANDADATA_CREDENTIAL_KEY)?.inFlight ?? false)) return
      await new Promise<void>(resolve => { setTimeout(resolve, 25).unref?.() })
    }
  }

  async authorize(session: AuthorizationSession): Promise<void> {
    const state = randomBytes(24).toString('base64url')
    const code = this.callbacks.begin(state, session.signal)

    const provider = new PandaDataOAuthProvider(this.ctx, this.callbackUrl(), state, authorizationUrl => {
      session.notify({ message: '请在浏览器中完成 PandaData 授权', url: authorizationUrl.toString() })
    })
    const createConnection = (): { client: Client; transport: StreamableHTTPClientTransport } => {
      const transport = new StreamableHTTPClientTransport(new URL(PANDADATA_MCP_URL), { authProvider: provider })
      const client = new Client({ name: 'PandaAI Connect', version: '0.1.0' })
      return { client, transport }
    }
    let connection = createConnection()
    try {
      try {
        // `transport.start()` only initializes the local transport. The MCP
        // initialize request is what actually receives the 401 challenge and
        // lets the SDK discover PandaData's OAuth authorization URL.
        await connection.client.connect(connection.transport as unknown as Parameters<Client['connect']>[0])
      } catch (error) {
        if (!(error instanceof UnauthorizedError)) throw error
        await connection.transport.finishAuth(await code)
        await connection.transport.close().catch(() => {})
        connection = createConnection()
        await connection.client.connect(connection.transport as unknown as Parameters<Client['connect']>[0])
      }
      // A cached token can make connect succeed without a write; record a successful validation.
      await this.ctx.credentials.modifyRecord(PANDADATA_CREDENTIAL_KEY, async current => ({
        kind: 'grant', payload: { ...readGrant(current), validatedAt: new Date().toISOString() },
      }))
    } finally {
      this.callbacks.cancel(new Error('authorization flow finished'))
      await connection.client.close().catch(() => {})
      await connection.transport.close().catch(() => {})
    }
  }

  handleCallback(req: IncomingMessage, res: ServerResponse): void {
    const url = new URL(req.url ?? PANDAAI_OAUTH_CALLBACK_PATH, this.callbackUrl())
    const result = this.callbacks.accept(url)
    this.respond(res, result.status, result.message)
  }

  private callbackUrl(): string {
    return `http://127.0.0.1:${this.ctx.webServer.port}${PANDAAI_OAUTH_CALLBACK_PATH}`
  }

  private respond(res: ServerResponse, status: number, message: string): void {
    const html = `<!doctype html><meta charset="utf-8"><title>PandaAI Connect</title><style>body{font:16px system-ui;margin:12vh auto;max-width:640px;padding:24px;color:#173d34}main{border:1px solid #b7ddd2;border-radius:16px;padding:28px}</style><main><h1>PandaAI Connect</h1><p>${message}</p></main>`
    res.writeHead(status, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store' })
    res.end(html)
  }
}

export function apply(ctx: Context): void {
  const service = new PandaAIConnectService(ctx)
  ctx.effect(() => ctx.authorization.registerFlow({
    key: PANDADATA_CREDENTIAL_KEY,
    label: 'PandaData',
    methods: [{ id: 'oauth-pkce', label: 'PandaData OAuth' }],
    run: session => service.authorize(session),
  }), 'pandaai-connect: authorization flow')
  ctx.effect(() => ctx.webServer.register({
    kind: 'exact',
    path: PANDAAI_OAUTH_CALLBACK_PATH,
    handler: (req, res) => { service.handleCallback(req, res) },
  }), 'pandaai-connect: OAuth callback')
  ctx.connection.rpc.handle(PANDAAI_CONNECT_CHANNEL, async (endpoint) => {
    try {
      switch (endpoint) {
        case 'status': return { ok: true, value: await service.status() }
        case 'begin': return { ok: true, value: await service.begin() }
        case 'cancel': await service.cancel(); return { ok: true, value: await service.status() }
        case 'disconnect': await service.disconnect(); return { ok: true, value: await service.status() }
        default: return { ok: false, error: { code: 'bad-request', message: `unknown PandaAI Connect endpoint: ${endpoint}`, details: { issues: [] } } }
      }
    } catch (error) {
      return { ok: false, error: { code: 'internal', message: safeMessage(error), details: {} } }
    }
  }, { authority: 'loopback' })
}
