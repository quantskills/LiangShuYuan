import { describe, expect, it } from 'vitest'
import { publicToolName } from '../src/index.js'

describe('PandaAI Data tool naming', () => {
  it('keeps the six ordinary PandaData names readable', () => {
    expect(publicToolName('call_pandadata')).toBe('mcp__pandadata__call_pandadata')
    expect(publicToolName('search_methods')).toBe('mcp__pandadata__search_methods')
  })

  it('normalizes unsupported or overlong names without collisions', () => {
    const a = publicToolName(`method.with spaces/${'a'.repeat(80)}`)
    const b = publicToolName(`method.with spaces/${'b'.repeat(80)}`)
    expect(a).toMatch(/^[A-Za-z0-9_-]{1,64}$/u)
    expect(b).toMatch(/^[A-Za-z0-9_-]{1,64}$/u)
    expect(a).not.toBe(b)
    expect(publicToolName(`method.with spaces/${'a'.repeat(80)}`)).toBe(a)
  })
})
