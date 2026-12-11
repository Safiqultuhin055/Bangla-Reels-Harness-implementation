import type { SceneOut } from '../types/api'

// Python's `re` `\s` (= str.isspace()), spelled out because JS `\s` differs: it adds U+FEFF and lacks U+001C-U+001F, U+0085.
const PY_WHITESPACE = /[\t\n\v\f\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/g

/**
 * Mirrors backend `app/services/bangla.py` `word_count()` (with its `normalize()`) exactly:
 * NFC-normalise, collapse whitespace runs to one space, split on spaces, ignore empty pieces.
 */
export function wordCount(text: string | null | undefined): number {
  return (text ?? '')
    .normalize('NFC')
    .replace(PY_WHITESPACE, ' ')
    .split(' ')
    .filter((w) => w !== '').length
}

export type WordBudgetState = 'ok' | 'long' | 'too_long'

/** Classify a narration word count against the server-computed budget of its scene. */
export function wordBudgetState(count: number, scene: Pick<SceneOut, 'word_budget_max' | 'word_hard_limit'>): WordBudgetState {
  if (count > scene.word_hard_limit) return 'too_long'
  if (count > scene.word_budget_max) return 'long'
  return 'ok'
}
