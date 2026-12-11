/** Wire-safe PandaAI Connect types shared with the browser bundle. */
export interface PandaAIConnectStatus {
  state: 'disconnected' | 'authorizing' | 'connected' | 'expiring' | 'reauthorize' | 'unavailable'
  connected: boolean
  inFlight: boolean
  writable: boolean
  serverUrl: string
  expiresAt?: string
  lastError?: string
}
