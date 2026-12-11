// @vitest-environment jsdom

import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { ExperienceSection } from '../src/client/ExperienceSection.js'
import { DEFAULT_EXPERIENCE_CONFIG } from '../src/client/config.js'

afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('PandaAI Experience client', () => {
  it('shows branded finance tasks and copies a prompt accessibly', async () => {
    const writeText = vi.fn(async () => {})
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    render(<ExperienceSection config={DEFAULT_EXPERIENCE_CONFIG} />)
    expect(screen.getByRole('heading', { name: 'PandaAI Experience' })).toBeTruthy()
    const task = DEFAULT_EXPERIENCE_CONFIG.quickTasks[0]!
    fireEvent.click(screen.getByRole('button', { name: task }))
    expect(writeText).toHaveBeenCalledWith(task)
    expect((await screen.findByRole('status')).textContent).toContain('已复制')
  })
})
