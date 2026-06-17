import { describe, it, expect } from 'vitest'
import { taskEventsUrl } from './client'

describe('taskEventsUrl', () => {
  it('construit l\'URL du flux SSE', () => {
    expect(taskEventsUrl('abcd1234')).toBe('/api/conversion/tasks/abcd1234/events')
  })
})
