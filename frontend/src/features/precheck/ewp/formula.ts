/** The electronic workpapers' sums and variances, worked out as the person types (AFIT, 12 Dec 2026). The agent gives
 * each workpaper's formulas in the template's own terms - cell references on the sheet (I12), another sheet's cell
 * (B1!G46), SUM(I23:I38), IF, ROUND, ABS, OR, AND, LEFT, MIN, MAX - and this evaluates them over the cells' current
 * values. Excel works the same figures out from the same input cells when the workbook is opened. */

export type Value = number | string | null

export interface Context {
  /** A cell's current value ("Sheet!A1"): what the person typed, else what is saved. */
  value: (sheet: string, cell: string) => Value
  /** A formula cell's formula ("Sheet!A1"), if the cell is one. */
  formula: (sheet: string, cell: string) => string | undefined
  vars?: Record<string, number>
}

type Token =
  | { t: 'num'; v: number }
  | { t: 'str'; v: string }
  | { t: 'ref'; sheet: string | null; a: string; b: string | null }
  | { t: 'id'; v: string }
  | { t: 'op'; v: string }

const REF = /^(?:'([^']+)'!|([A-Za-z0-9_.]+)!)?(\$?[A-Z]{1,3}\$?\d+)(?::(\$?[A-Z]{1,3}\$?\d+))?/

function tokenize(src: string): Token[] {
  const out: Token[] = []
  let i = 0
  while (i < src.length) {
    const ch = src[i]
    if (/\s/.test(ch)) { i++; continue }
    if (/[0-9.]/.test(ch)) {
      const m = /^\d*\.?\d+(?:[eE][-+]?\d+)?/.exec(src.slice(i))!
      out.push({ t: 'num', v: Number(m[0]) })
      i += m[0].length
      continue
    }
    if (ch === '"') {
      const end = src.indexOf('"', i + 1)
      out.push({ t: 'str', v: src.slice(i + 1, end < 0 ? undefined : end) })
      i = end < 0 ? src.length : end + 1
      continue
    }
    // A cell (I12), a range (I23:I38) or another sheet's cell (B1!G46) - never a function name such as LOG10(
    const ref = REF.exec(src.slice(i))
    if (ref && src[i + ref[0].length] !== '(') {
      out.push({ t: 'ref', sheet: ref[1] ?? ref[2] ?? null, a: ref[3].replace(/\$/g, ''), b: ref[4] ? ref[4].replace(/\$/g, '') : null })
      i += ref[0].length
      continue
    }
    const id = /^[A-Za-z_][A-Za-z0-9_]*/.exec(src.slice(i))
    if (id) {
      out.push({ t: 'id', v: id[0] })
      i += id[0].length
      continue
    }
    const two = src.slice(i, i + 2)
    if (two === '<>' || two === '<=' || two === '>=') {
      out.push({ t: 'op', v: two })
      i += 2
      continue
    }
    out.push({ t: 'op', v: ch })
    i++
  }
  return out
}

const num = (v: Value): number => {
  if (v === null || v === '') return 0
  if (typeof v === 'number') return v
  const n = Number(String(v).replace(/[,$\s]/g, '').replace(/^\((.*)\)$/, '-$1'))
  return Number.isNaN(n) ? 0 : n
}

/** Excel's ROUND: halves away from zero, without binary-fraction surprises (1.005 -> 1.01). */
export function round(x: number, digits: number): number {
  const f = 10 ** digits
  return (Math.sign(x) * Math.round(Number((Math.abs(x) * f).toPrecision(15)))) / f
}

function cells(a: string, b: string): string[] {
  const pa = /^([A-Z]+)(\d+)$/.exec(a)!, pb = /^([A-Z]+)(\d+)$/.exec(b)!
  const col = (s: string) => [...s].reduce((n, c) => n * 26 + c.charCodeAt(0) - 64, 0)
  const name = (n: number) => { let s = ''; while (n > 0) { const m = (n - 1) % 26; s = String.fromCharCode(65 + m) + s; n = Math.floor((n - 1) / 26) } return s }
  const [c0, c1] = [col(pa[1]), col(pb[1])].sort((x, y) => x - y)
  const [r0, r1] = [Number(pa[2]), Number(pb[2])].sort((x, y) => x - y)
  const out: string[] = []
  for (let c = c0; c <= c1; c++) for (let r = r0; r <= r1; r++) out.push(`${name(c)}${r}`)
  return out
}

interface State { tokens: Token[]; pos: number; sheet: string; ctx: Context; depth: number; touched: { any: boolean } }

/** Evaluate a formula on a sheet. `touched.any` says whether any non-empty input cell was read (a GL with no ledger
 * balance at all is "—", not nil). */
export function evaluate(expr: string, sheet: string, ctx: Context, depth = 0, touched = { any: false }): Value {
  try {
    return run(expr, sheet, ctx, depth, touched)
  } catch {
    return null // a formula that refers to itself, or one the screen can't read
  }
}

function run(expr: string, sheet: string, ctx: Context, depth: number, touched: { any: boolean }): Value {
  if (depth > 60) throw new Error('circular')
  return comparison({ tokens: tokenize(expr), pos: 0, sheet, ctx, depth, touched })
}

function peek(st: State) { return st.tokens[st.pos] }
function next(st: State) { return st.tokens[st.pos++] }
function isOp(t: Token | undefined, v: string) { return !!t && t.t === 'op' && t.v === v }

function comparison(st: State): Value {
  const left = additive(st)
  const t = peek(st)
  if (t && t.t === 'op' && ['=', '<>', '<', '>', '<=', '>='].includes(t.v)) {
    next(st)
    const right = additive(st)
    const both = typeof left === 'string' || typeof right === 'string'
    const a = both ? String(left ?? '').toLowerCase() : num(left)
    const b = both ? String(right ?? '').toLowerCase() : num(right)
    switch (t.v) {
      case '=': return a === b ? 1 : 0
      case '<>': return a !== b ? 1 : 0
      case '<': return a < b ? 1 : 0
      case '>': return a > b ? 1 : 0
      case '<=': return a <= b ? 1 : 0
      default: return a >= b ? 1 : 0
    }
  }
  return left
}

function additive(st: State): Value {
  let v = term(st)
  while (isOp(peek(st), '+') || isOp(peek(st), '-') || isOp(peek(st), '&')) {
    const op = (next(st) as { v: string }).v
    const r = term(st)
    v = op === '&' ? `${v ?? ''}${r ?? ''}` : op === '+' ? num(v) + num(r) : num(v) - num(r)
  }
  return v
}

function term(st: State): Value {
  let v = unary(st)
  while (isOp(peek(st), '*') || isOp(peek(st), '/')) {
    const op = (next(st) as { v: string }).v
    const r = unary(st)
    if (op === '*') v = num(v) * num(r)
    else v = num(r) === 0 ? 0 : num(v) / num(r)
  }
  return v
}

function unary(st: State): Value {
  if (isOp(peek(st), '-')) { next(st); return -num(unary(st)) }
  if (isOp(peek(st), '+')) { next(st); return num(unary(st)) }
  return primary(st)
}

function cellValue(st: State, sheet: string, cell: string): Value {
  const f = st.ctx.formula(sheet, cell)
  if (f !== undefined) return run(f, sheet, st.ctx, st.depth + 1, st.touched)
  const v = st.ctx.value(sheet, cell)
  if (v !== null && v !== '') st.touched.any = true
  return v
}

function args(st: State): Value[][] {
  const out: Value[][] = []
  if (isOp(peek(st), ')')) { next(st); return out }
  for (;;) {
    const t = peek(st)
    if (t && t.t === 'ref' && t.b) {
      next(st)
      const sheet = t.sheet ?? st.sheet
      out.push(cells(t.a, t.b).map((c) => cellValue(st, sheet, c)))
    } else {
      out.push([comparison(st)])
    }
    const sep = next(st)
    if (!sep || isOp(sep, ')')) break
  }
  return out
}

function primary(st: State): Value {
  const t = next(st)
  if (!t) return null
  if (t.t === 'num') return t.v
  if (t.t === 'str') return t.v
  if (t.t === 'ref') return cellValue(st, t.sheet ?? st.sheet, t.a)
  if (t.t === 'op' && t.v === '(') {
    const v = comparison(st)
    next(st)
    return v
  }
  if (t.t === 'id') {
    if (!isOp(peek(st), '(')) return st.ctx.vars?.[t.v] ?? 0
    next(st)
    const a = args(st)
    const flat = a.flat()
    switch (t.v.toUpperCase()) {
      case 'SUM': return flat.reduce<number>((s, v) => s + num(v), 0)
      case 'MIN': return Math.min(...flat.map(num))
      case 'MAX': return Math.max(...flat.map(num))
      case 'ROUND': return round(num(a[0]?.[0] ?? 0), num(a[1]?.[0] ?? 0))
      case 'ABS': return Math.abs(num(a[0]?.[0] ?? 0))
      case 'IF': return num(a[0]?.[0] ?? 0) !== 0 ? (a[1]?.[0] ?? 0) : (a[2]?.[0] ?? 0)
      case 'OR': return flat.some((v) => num(v) !== 0) ? 1 : 0
      case 'AND': return flat.every((v) => num(v) !== 0) ? 1 : 0
      case 'LEFT': return String(a[0]?.[0] ?? '').slice(0, num(a[1]?.[0] ?? 1))
      default: return null
    }
  }
  return null
}

export const asNumber = num
