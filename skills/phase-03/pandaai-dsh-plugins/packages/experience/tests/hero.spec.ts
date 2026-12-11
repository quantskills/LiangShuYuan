// @vitest-environment jsdom

import { describe, expect, it } from 'vitest'
import { installHeroHeadline } from '../src/client/hero.js'

describe('PandaAI hero headline', () => {
  it('replaces the default copy, follows rerenders, and restores on cleanup', async () => {
    document.body.innerHTML = '<main><h1>探索未至之境</h1></main>'
    const cleanup = installHeroHeadline('让世界看见你的alpha')
    expect(document.querySelector('h1')?.textContent).toBe('让世界看见你的alpha')

    const rerendered = document.createElement('h1')
    rerendered.textContent = '探索未至之境'
    document.querySelector('main')?.append(rerendered)
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(rerendered.textContent).toBe('让世界看见你的alpha')

    cleanup()
    expect(document.querySelector('h1')?.textContent).toBe('探索未至之境')
    expect(rerendered.textContent).toBe('探索未至之境')
  })
})
