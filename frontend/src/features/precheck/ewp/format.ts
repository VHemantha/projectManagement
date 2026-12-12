import type { WpRun } from '@/api/wpAgent'

/** Money as the workpapers show it: 1,234.50, negatives in brackets. */
export const money = (v: string | null | undefined) => {
  if (v === null || v === undefined || v === '') return '—'
  const n = Number(v)
  if (Number.isNaN(n)) return v
  const text = Math.abs(n).toLocaleString('en-NZ', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  return n < 0 ? `(${text})` : text
}

export function fileName(run: WpRun) {
  const s = run.options.setup
  return `Electronic workpapers ${s?.entity || ''} ${s?.balance_date || ''}`.replace(/\s+/g, ' ').trim() + '.xlsm'
}
