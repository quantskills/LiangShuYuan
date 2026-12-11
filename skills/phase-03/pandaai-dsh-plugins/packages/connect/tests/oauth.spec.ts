import { describe, expect, it, vi } from 'vitest'
import type { Context } from '@deepseek-ai/cordis'
import type { CredentialKey, CredentialRecord } from '@deepseek-ai/dsh-credentials'
import {
  OAuthCallbackBroker,
  PandaDataOAuthProvider,
  safeMessage,
} from '../src/index.js'

function credentialsHarness(): { ctx: Context; records: Map<CredentialKey, CredentialRecord> } {
  const records = new Map<CredentialKey, CredentialRecord>()
  const credentials = {
    readRecord: async (key: CredentialKey) => records.get(key),
    modifyRecord: async (
      key: CredentialKey,
      mutate: (current: CredentialRecord | undefined) => Promise<CredentialRecord | undefined>,
    ) => {
      const next = await mutate(records.get(key))
      if (next !== undefined) records.set(key, next)
      return next
    },
    deleteRecord: async (key: CredentialKey) => { records.delete(key) },
  }
  return { ctx: { credentials } as unknown as Context, records }
}

describe('PandaData OAuth provider', () => {
  it('persists client registration, discovery, and refreshed tokens only in Host credentials', async () => {
    const { ctx, records } = credentialsHarness()
    const redirected: string[] = []
    const provider = new PandaDataOAuthProvider(
      ctx,
      'http://127.0.0.1:60998/pandaai/oauth/callback',
      'state-1',
      url => { redirected.push(url.toString()) },
    )

    expect(provider.state()).toBe('state-1')
    expect(provider.clientMetadata).toMatchObject({
      token_endpoint_auth_method: 'none',
      grant_types: ['authorization_code', 'refresh_token'],
    })
    await provider.saveClientInformation({ client_id: 'client-1' })
    await provider.saveDiscoveryState({ authorizationServerUrl: 'https://auth.example' })
    await provider.saveTokens({ access_token: 'access-secret', refresh_token: 'refresh-secret', token_type: 'bearer' })
    provider.saveCodeVerifier('verifier-secret')
    provider.redirectToAuthorization(new URL('https://auth.example/authorize'))

    expect(await provider.clientInformation()).toEqual({ client_id: 'client-1' })
    expect(await provider.discoveryState()).toEqual({ authorizationServerUrl: 'https://auth.example' })
    expect(await provider.tokens()).toMatchObject({ access_token: 'access-secret', refresh_token: 'refresh-secret' })
    expect(provider.codeVerifier()).toBe('verifier-secret')
    expect(redirected).toEqual(['https://auth.example/authorize'])
    expect(records.size).toBe(1)

    await provider.invalidateCredentials('tokens')
    expect(await provider.tokens()).toBeUndefined()
    expect(await provider.clientInformation()).toEqual({ client_id: 'client-1' })
    await provider.invalidateCredentials('verifier')
    expect(provider.codeVerifier()).toBe('')
    await provider.invalidateCredentials('all')
    expect(records.size).toBe(0)
  })

  it('redacts OAuth query secrets and bearer-shaped values from diagnostics', () => {
    const output = safeMessage(new Error('failed?code=abc&access_token=access-secret access_token="json-secret" Bearer eyJabcdefghijklmnop'))
    expect(output).not.toContain('abc')
    expect(output).not.toContain('access-secret')
    expect(output).not.toContain('json-secret')
    expect(output).not.toContain('eyJabcdefghijklmnop')
    expect(output).toContain('[redacted]')
  })
})

describe('OAuth callback broker', () => {
  it('accepts one matching callback and rejects replay or a wrong state', async () => {
    const broker = new OAuthCallbackBroker()
    const waiting = broker.begin('expected', new AbortController().signal)
    expect(broker.accept(new URL('http://localhost/callback?state=wrong&code=nope')).status).toBe(400)
    expect(broker.active).toBe(true)
    expect(broker.accept(new URL('http://localhost/callback?state=expected&code=good')).status).toBe(200)
    await expect(waiting).resolves.toBe('good')
    expect(broker.accept(new URL('http://localhost/callback?state=expected&code=replay')).status).toBe(400)
  })

  it('settles denial, cancellation, expiry, and concurrent replacement', async () => {
    vi.useFakeTimers()
    try {
      const denied = new OAuthCallbackBroker()
      const denial = denied.begin('s1', new AbortController().signal)
      expect(denied.accept(new URL('http://localhost/callback?state=s1&error=access_denied')).status).toBe(400)
      await expect(denial).rejects.toThrow(/access_denied/u)

      const cancelled = new OAuthCallbackBroker()
      const controller = new AbortController()
      const cancellation = cancelled.begin('s2', controller.signal)
      const cancelledExpectation = expect(cancellation).rejects.toThrow(/cancelled/u)
      controller.abort()
      await cancelledExpectation

      const expiring = new OAuthCallbackBroker()
      const expiration = expiring.begin('s3', new AbortController().signal, 10)
      const expirationExpectation = expect(expiration).rejects.toThrow(/expired/u)
      await vi.advanceTimersByTimeAsync(11)
      await expirationExpectation

      const replacing = new OAuthCallbackBroker()
      const first = replacing.begin('old', new AbortController().signal)
      const replacedExpectation = expect(first).rejects.toThrow(/newer attempt/u)
      const second = replacing.begin('new', new AbortController().signal)
      await replacedExpectation
      replacing.accept(new URL('http://localhost/callback?state=new&code=fresh'))
      await expect(second).resolves.toBe('fresh')
    } finally {
      vi.useRealTimers()
    }
  })
})
