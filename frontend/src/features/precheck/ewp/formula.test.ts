import { describe, expect, it } from 'vitest'

import { type Context, type Value, evaluate, round } from './formula'

function ctx(values: Record<string, Value>, formulas: Record<string, string> = {}, vars: Record<string, number> = { gst: 1 }): Context {
  return { value: (s, c) => values[`${s}!${c}`] ?? null, formula: (s, c) => formulas[`${s}!${c}`], vars }
}

describe('The workpapers formula language (AFIT, 12 Dec 2026)', () => {
  it('adds up a bank reconciliation as F1.1 does', () => {
    const c = ctx({ 'F1.1!I12': '63,876.90', 'F1.1!I23': 100, 'F1.1!I24': '50.5', 'F1.1!I45': 20 },
      { 'F1.1!I40': 'SUM(I23:I38)', 'F1.1!I56': 'SUM(I45:I54)', 'F1.1!I14': 'I56', 'F1.1!I16': '-I40', 'F1.1!I18': 'SUM(I12:I16)' })
    expect(evaluate('I18', 'F1.1', c)).toBeCloseTo(63876.9 + 20 - 150.5, 2)
  })

  it('works GST out at 3/23 and switches it off when the entity has none', () => {
    const f = { 'M1!J27': 'IF(gst=1,ROUND(I27*3/23,2),0)', 'M1!K27': 'I27-J27' }
    expect(evaluate('K27', 'M1', ctx({ 'M1!I27': 1150 }, f))).toBe(1000)
    expect(evaluate('K27', 'M1', ctx({ 'M1!I27': 1150 }, f, { gst: 0 }))).toBe(1150)
  })

  it('reads another sheet, compares text and takes the left of a string', () => {
    const c = ctx({ 'B1!G46': -543.61, 'Q1!I11': 'n', 'V2!G16': 'Method 2 - IRD square metre rate', 'V2!H56': 400, 'V2!H55': 300 })
    expect(evaluate('-B1!G46', 'M1', c)).toBe(543.61)
    expect(evaluate('IF(I11="N",5,0)', 'Q1', c)).toBe(5)
    expect(evaluate('IF(LEFT(G16,8)="Method 2",H56,H55)', 'V2', c)).toBe(400)
  })

  it('says whether any ledger balance was there at all', () => {
    const touched = { any: false }
    expect(evaluate('B1!G31+B1!G48', 'Q1', ctx({}), 0, touched)).toBe(0)
    expect(touched.any).toBe(false)
    const seen = { any: false }
    evaluate('B1!G31+B1!G48', 'Q1', ctx({ 'B1!G48': -1200 }), 0, seen)
    expect(seen.any).toBe(true)
  })

  it('rounds as Excel does and never loops for ever', () => {
    expect(round(1.005, 2)).toBe(1.01)
    expect(round(-2.5, 0)).toBe(-3)
    expect(evaluate('A1', 'S', ctx({}, { 'S!A1': 'A1+1' }))).toBe(null)
    expect(evaluate('ABS(J30-K30)', 'D1', ctx({ 'D1!J30': 10, 'D1!K30': 12.5 }))).toBe(2.5)
    expect(evaluate('IF(H13=0,0,H14/H13)', 'V2', ctx({ 'V2!H13': 200, 'V2!H14': 20 }))).toBe(0.1)
  })
})
