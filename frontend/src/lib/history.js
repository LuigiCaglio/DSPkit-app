// Preprocessing fields are primitives. Each committed edit is one transaction.
export function historyOf(settings) {
  return { past: [], current: { ...settings }, future: [] }
}

export function record(history, settings) {
  const keys = new Set([...Object.keys(history.current), ...Object.keys(settings)])
  if ([...keys].every(k => Object.is(history.current[k], settings[k]))) return history
  return { past: [...history.past.slice(-49), history.current], current: { ...settings }, future: [] }
}

export function step(history, undo) {
  const from = undo ? 'past' : 'future'
  const to = undo ? 'future' : 'past'
  if (!history[from].length) return history
  return { [from]:history[from].slice(0,-1), current:history[from].at(-1),
    [to]:[...history[to],history.current] }
}
