export function channels(names, time, rows) {
  const remaining = new Set(names.map((_, i) => i))
  remaining.delete(time)
  const result = []
  function append({i, label, color, group}) {
    if (!remaining.delete(i)) return
    result.push({
      i, label: typeof label === 'string' && !/[<>]/.test(label) ? label.trim().slice(0,64) : '',
      color: typeof color === 'string' && /^#[0-9a-f]{6}$/i.test(color) ? color : '',
      group: typeof group === 'string' ? group.trim().slice(0,40) : '',
    })
  }
  if (Array.isArray(rows)) for (const row of rows) if (row) append(row)
  for (const i of remaining) append({i})
  return result
}

export function ordered(rows, selection) {
  const ids = new Set(selection)
  return rows.map(row => row.i).filter(i => ids.has(i))
}
