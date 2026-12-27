import { describe, it, expect } from 'vitest'
import { formatSize, mergeTaskList, restoreTaskList } from './format'

describe('formatSize', () => {
  it('gère zéro et valeurs invalides', () => {
    expect(formatSize(0)).toBe('0 o')
    expect(formatSize(undefined)).toBe('0 o')
    expect(formatSize(-5)).toBe('0 o')
  })

  it('formate octets / Ko / Mo / Go', () => {
    expect(formatSize(512)).toBe('512.0 o')
    expect(formatSize(1024)).toBe('1.0 Ko')
    expect(formatSize(5 * 1024 * 1024)).toBe('5.0 Mo')
    expect(formatSize(3 * 1024 * 1024 * 1024)).toBe('3.0 Go')
  })
})

describe('mergeTaskList', () => {
  const t = (id, status, progress = 0) => ({ task_id: id, status, progress })

  it('remplace les tâches connues et signale une tâche active', () => {
    const { tasks, anyActive } = mergeTaskList(
      [t('a', 'downloading', 5), t('b', 'pending')],
      [t('a', 'downloading', 20), t('zz', 'completed')],
    )
    expect(tasks).toEqual([t('a', 'downloading', 20), t('b', 'pending')])
    expect(anyActive).toBe(true)
  })

  it('ne signale plus d’activité quand tout est terminé', () => {
    const { anyActive } = mergeTaskList([t('a', 'downloading')], [t('a', 'completed')])
    expect(anyActive).toBe(false)
  })

  it('garde une tâche absente de la réponse (évincée) telle quelle', () => {
    expect(mergeTaskList([t('a', 'failed')], []).tasks).toEqual([t('a', 'failed')])
  })
})

describe('restoreTaskList', () => {
  it('ajoute les tâches du serveur sans dupliquer ni remplacer celles affichées', () => {
    const shown = { task_id: 'a', status: 'converting', progress: 50 }
    const older = { task_id: 'b', status: 'completed', progress: 100 }
    expect(restoreTaskList([shown], [{ ...shown, progress: 40 }, older])).toEqual([shown, older])
  })
})
