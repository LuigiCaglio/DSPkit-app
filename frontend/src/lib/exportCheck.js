export function completeGrid(expected, cells) {
  return cells?.length === expected.length && expected.every(({ col }, i) => {
    const cell = cells[i]
    return cell?.col === col && !!cell?.data && !cell.error && !cell.data.decimated
  })
}
