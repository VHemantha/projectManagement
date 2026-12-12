import { format, parseISO } from 'date-fns'
import { ArrowLeft, Check, ChevronLeft, ChevronRight, FileSpreadsheet, FileText, Landmark, LayoutGrid, List, Plus, RotateCcw, Save, Undo2 } from 'lucide-react'
import { useMemo, useState } from 'react'

import styles from './Ewp.module.css'
import { type Context, type Value, asNumber, evaluate } from './formula'
import { fileName, money } from './format'
import { B1Table } from '../EwpResult'
import { DriveSave } from '../DriveSave'
import { extractErrorMessage } from '@/api/errors'
import {
  type EwpBlock, type EwpField, type EwpView, type WpRun, downloadWorkpaper, useReviewPoint, useSaveWorkpaper,
} from '@/api/wpAgent'
import { Button } from '@/design-system'

const GROUPS: EwpView['group'][] = ['Summary', 'Assets', 'Liabilities', 'Equity', 'Income', 'Expenses', 'Journals']

type Status = 'Reconciled' | 'Unreconciled' | 'No GL balance' | 'No reconciliation'
const TONE: Record<Status, string> = { Reconciled: 'success', Unreconciled: 'danger', 'No GL balance': 'warning', 'No reconciliation': '' }

interface Recon { label: string; glLabel: string; workpaper: number; gl: number | null; variance: number | null }

/** The electronic workpapers as web views (AFIT, 12 Dec 2026): after the WP Agent has read the documents, each
 * workpaper is laid out as its sheet in the firm's template - a Board of them by Assets, Liabilities, Equity, Income
 * and Expenses, then each one with its tables, totals and "Balance per workpaper / per GL / Variance", worked out as the
 * person types, beside what supports it and the agent's review points. Saving writes the input cells into the
 * workbook - formulas and macros untouched - so the downloaded Excel file keeps the template's format. */
export function EwpWorkpapers({ run, jobKey }: { run: WpRun; jobKey: string }) {
  const g = run.gst
  const views = useMemo(() => g.views ?? [], [g.views])
  const fields = useMemo(() => g.fields ?? [], [g.fields])
  const [open, setOpen] = useState<string | null>(null)
  const [tab, setTab] = useState<'board' | 'list' | 'documents'>('board')
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const save = useSaveWorkpaper(jobKey, run.run_id)
  const dirty = Object.keys(draft).length
  const gst = String((g.settings as Record<string, unknown> | undefined)?.GST ?? 'We do GST') !== 'N/A'
  const tolerance = Math.max(asNumber(String((g.settings as Record<string, unknown> | undefined)?.Tolerance ?? '1')), 0.005)

  const byCell = useMemo(() => new Map(fields.map((f) => [`${f.sheet}!${f.cell}`, f])), [fields])
  const formulas = useMemo(() => {
    const m = new Map<string, string>()
    for (const v of views) for (const [cell, expr] of Object.entries(v.formulas)) m.set(`${v.sheet}!${cell}`, expr)
    return m
  }, [views])
  const locked = useMemo(() => {
    const m = new Map<string, string>()
    for (const v of views) for (const [cell, text] of Object.entries(v.locked ?? {})) m.set(`${v.sheet}!${cell}`, text)
    return m
  }, [views])

  const shown = (f: EwpField) => (f.id in draft ? draft[f.id] : (f.value ?? ''))
  const edit = (f: EwpField, value: string) =>
    setDraft((d) => {
      const next = { ...d }
      if (value === (f.value ?? '')) delete next[f.id]
      else next[f.id] = value
      return next
    })
  const ctx: Context = {
    value: (sheet, cell) => {
      const f = byCell.get(`${sheet}!${cell}`)
      if (f) return shown(f)
      return locked.get(`${sheet}!${cell}`) ?? null
    },
    formula: (sheet, cell) => formulas.get(`${sheet}!${cell}`),
    vars: { gst: gst ? 1 : 0 },
  }
  const recons = (v: EwpView): Recon[] =>
    v.recons.map((r) => {
      const wp = asNumber(evaluate(r.workpaper, v.sheet, ctx))
      const touched = { any: false }
      const glRaw = r.gl ? evaluate(r.gl, v.sheet, ctx, 0, touched) : null
      const gl = r.gl && touched.any ? asNumber(glRaw) : null
      return { label: r.label, glLabel: r.gl_label, workpaper: wp, gl, variance: gl === null ? null : Math.round((wp - gl) * 100) / 100 }
    })
  const statusOf = (rs: Recon[]): Status => {
    if (!rs.length) return 'No reconciliation'
    if (rs.some((r) => r.variance !== null && Math.abs(r.variance) > tolerance)) return 'Unreconciled'
    if (rs.every((r) => r.gl === null)) return 'No GL balance'
    return 'Reconciled'
  }
  const reviewState = g.review_state ?? {}
  const openPoints = (v: EwpView) => v.review.filter((id) => !reviewState[id]?.cleared && (g.exceptions ?? []).find((x) => x.id === id)?.severity !== 'info').length

  const submit = () =>
    save.mutate(Object.entries(draft).map(([id, value]) => ({ id, value: value === '' ? null : value })), { onSuccess: (out) => {
      if (!out.errors || !Object.keys(out.errors).length) setDraft({})
    } })
  const download = async () => {
    setBusy(true)
    setError('')
    try {
      await downloadWorkpaper(run.run_id, fileName(run))
    } catch (e) {
      setError(extractErrorMessage(e, 'The workbook could not be downloaded.'))
    } finally {
      setBusy(false)
    }
  }

  const index = open ? views.findIndex((v) => v.key === open) : -1
  const current = index >= 0 ? views[index] : null
  const saveErrors = save.data?.errors ?? {}

  return (
    <section className={styles.shell} aria-label="Electronic workpapers">
      <div className={styles.topbar}>
        {current ? (
          <>
            <Button size="sm" variant="subtle" onClick={() => setOpen(null)}><ArrowLeft size={14} /> All workpapers</Button>
            <span className={styles.nav}>
              <button type="button" aria-label="Previous workpaper" disabled={index <= 0} onClick={() => setOpen(views[index - 1].key)}><ChevronLeft size={15} /></button>
              Workpaper {index + 1}/{views.length}
              <button type="button" aria-label="Next workpaper" disabled={index >= views.length - 1} onClick={() => setOpen(views[index + 1].key)}><ChevronRight size={15} /></button>
            </span>
          </>
        ) : (
          <div className={styles.switch} role="group" aria-label="Show">
            <button type="button" aria-pressed={tab === 'board'} onClick={() => setTab('board')}><LayoutGrid size={14} /> Board</button>
            <button type="button" aria-pressed={tab === 'list'} onClick={() => setTab('list')}><List size={14} /> List</button>
            <button type="button" aria-pressed={tab === 'documents'} onClick={() => setTab('documents')}><FileText size={14} /> Documents</button>
          </div>
        )}
        <span className={styles.meta}>
          {run.finished_at ? format(parseISO(run.finished_at), 'dd-MM-yy HH:mm') : ''} · {run.requested_by}{run.demo ? ' · demo mode' : ''}
        </span>
        <span className={styles.spacer} />
        {dirty > 0 && (
          <>
            <Button size="sm" variant="primary" disabled={save.isPending} onClick={submit}>
              <Save size={14} /> {save.isPending ? 'Saving…' : `Save ${dirty} change${dirty > 1 ? 's' : ''}`}
            </Button>
            <Button size="sm" variant="secondary" disabled={save.isPending} onClick={() => setDraft({})}><Undo2 size={14} /> Discard</Button>
          </>
        )}
        {run.has_workpaper && (
          <Button size="sm" variant={dirty ? 'secondary' : 'primary'} onClick={download} disabled={busy || dirty > 0} title={dirty ? 'Save your changes first' : undefined}>
            <FileSpreadsheet size={14} /> {busy ? 'Preparing…' : 'Download workbook (.xlsm)'}
          </Button>
        )}
        <DriveSave run={run} jobKey={jobKey} disabled={dirty > 0} />
      </div>
      {error && <p role="alert" className={styles.error}>{error}</p>}
      {save.isError && <p role="alert" className={styles.error}>{extractErrorMessage(save.error, 'The changes could not be saved.')}</p>}
      {Object.keys(saveErrors).length > 0 && <p role="alert" className={styles.error}>{Object.values(saveErrors).join(' ')}</p>}

      {current ? (
        <WorkpaperPage
          view={current} run={run} jobKey={jobKey} ctx={ctx} recons={recons(current)} status={statusOf(recons(current))} tolerance={tolerance}
          byCell={byCell} shown={shown} edit={edit} draft={draft} views={views} reconsOf={recons} />
      ) : tab === 'documents' ? (
        <table className={styles.grid} aria-label="Documents">
          <thead><tr><th>Document</th><th>Kind</th><th>Workpaper</th><th>Status</th></tr></thead>
          <tbody>
            {(g.inventory ?? []).map((d) => (
              <tr key={d.sid}>
                <th scope="row">{d.path}{d.name}</th><td>{d.kind.replace(/_/g, ' ')}</td><td>{d.wp}</td>
                <td><span className={styles.chip} data-tone={d.status === 'used' ? 'success' : ''}>{d.status}</span>{d.note && <small className={styles.hint}> {d.note}</small>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <>
          {g.summary && <p className={styles.summary}>{g.summary}</p>}
          {tab === 'board' ? (
            <div className={styles.board}>
              {GROUPS.filter((grp) => views.some((v) => v.group === grp)).map((grp) => (
                <section key={grp} className={styles.column} aria-label={grp}>
                  <h3 className={styles.columnHead} data-group={grp}>{grp} <span>{views.filter((v) => v.group === grp).length}</span></h3>
                  {views.filter((v) => v.group === grp).map((v) => {
                    const st = statusOf(recons(v))
                    return (
                      <button key={v.key} type="button" className={styles.card} data-tone={TONE[st]} onClick={() => setOpen(v.key)}>
                        <span className={styles.cardTitle}>{v.title}{v.key !== v.wp ? ` (${v.key})` : ''}</span>
                        <span className={styles.cardMeta}>
                          <span className={styles.chip} data-tone={TONE[st]}>{st}</span>
                          <code>{v.key}</code>
                          <span title="Ledger accounts"><Landmark size={12} /> {accountsOf(v, byCell).length}</span>
                          <span title="Supporting documents"><FileText size={12} /> {v.documents.length}</span>
                          {openPoints(v) > 0 && <span className={styles.points} title="Open review points">{openPoints(v)} to review</span>}
                        </span>
                      </button>
                    )
                  })}
                </section>
              ))}
            </div>
          ) : (
            <table className={styles.grid} aria-label="Workpapers">
              <thead><tr><th>Workpaper</th><th>Group</th><th>Status</th><th className={styles.num}>Variance</th><th>Review points</th></tr></thead>
              <tbody>
                {views.map((v) => {
                  const rs = recons(v)
                  const st = statusOf(rs)
                  const variance = rs.reduce<number | null>((s, r) => (r.variance === null ? s : (s ?? 0) + r.variance), null)
                  return (
                    <tr key={v.key} className={styles.rowLink} onClick={() => setOpen(v.key)}>
                      <th scope="row"><button type="button" className={styles.link} onClick={() => setOpen(v.key)}>{v.key} {v.title}</button></th>
                      <td>{v.group}</td><td><span className={styles.chip} data-tone={TONE[st]}>{st}</span></td>
                      <td className={styles.num}>{variance === null ? '—' : money(variance.toFixed(2))}</td><td>{openPoints(v) || ''}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </>
      )}
      <p className={styles.hint}>
        Prepared by the WP Agent in the firm&apos;s workbook. What you change here is written into the workbook&apos;s input cells only - formulas and
        macros stay as they are, and Excel works the figures out on opening. Journals on D1 are proposals, not posted. Task {jobKey}.
      </p>
    </section>
  )
}

function accountsOf(v: EwpView, byCell: Map<string, EwpField>) {
  if (v.accounts_from) {
    const at = (c: string) => byCell.get(`${v.accounts_from!.sheet}!${c}`)?.value ?? ''
    const name = at(v.accounts_from.name)
    return name ? [{ code: at(v.accounts_from.code), name, group: 'bank', closing: at(v.accounts_from.balance) || null }] : []
  }
  return v.accounts
}

interface PageProps {
  view: EwpView
  run: WpRun
  jobKey: string
  ctx: Context
  recons: Recon[]
  status: Status
  tolerance: number
  byCell: Map<string, EwpField>
  shown: (f: EwpField) => string
  edit: (f: EwpField, value: string) => void
  draft: Record<string, string>
  views: EwpView[]
  reconsOf: (v: EwpView) => Recon[]
}

/** One workpaper, laid out as its sheet, with what supports it and the agent's review points beside it. */
function WorkpaperPage(p: PageProps) {
  const { view, run, recons, status, tolerance } = p
  const [side, setSide] = useState<'supporting' | 'review'>('supporting')
  const variance = recons.reduce<number | null>((s, r) => (r.variance === null ? s : (s ?? 0) + r.variance), null)
  return (
    <div className={styles.page}>
      <header className={styles.pageHead}>
        <h2>{view.title} <code>{view.key}</code></h2>
        <span className={styles.chip} data-tone={TONE[status]}>{status}</span>
        {variance !== null && <span className={styles.varianceHead} data-off={Math.abs(variance) > tolerance || undefined}>Variance {money(variance.toFixed(2))}</span>}
      </header>
      <div className={styles.pageBody}>
        <div className={styles.main}>
          {view.blocks.map((b, i) => <Block key={i} block={b} {...p} />)}
          {recons.map((r) => <ReconBox key={r.label} r={r} tolerance={tolerance} />)}
          {view.notes.map((n) => <p key={n} className={styles.hint}>{n}</p>)}
        </div>
        <aside className={styles.side} aria-label="Supporting and review points">
          <div className={styles.sideTabs} role="tablist">
            <button type="button" role="tab" aria-selected={side === 'supporting'} onClick={() => setSide('supporting')}>Supporting</button>
            <button type="button" role="tab" aria-selected={side === 'review'} onClick={() => setSide('review')}>
              Review points {view.review.length > 0 && <span className={styles.count}>{view.review.length}</span>}
            </button>
          </div>
          {side === 'supporting' ? <Supporting view={view} byCell={p.byCell} /> : <ReviewPoints view={view} run={run} jobKey={p.jobKey} />}
        </aside>
      </div>
    </div>
  )
}

function display(v: Value, kind: EwpField['kind']): string {
  if (v === null || v === '') return ''
  if (kind === 'money') return money(String(asNumber(v).toFixed(2)))
  if (kind === 'percent') return `${(asNumber(v) * 100).toFixed(2)}%`
  if (kind === 'number') return typeof v === 'number' ? String(Math.round(v * 100) / 100) : String(v)
  if (kind === 'date' && /^\d{4}-\d{2}-\d{2}/.test(String(v))) return format(parseISO(String(v).slice(0, 10)), 'dd-MM-yyyy')
  return String(v)
}

/** A cell: the person's input (where the template takes one), the sheet's own figure, or its fixed text. */
function Cell({ sheet, cell, kind, label, p, align }: { sheet: string; cell: string; kind: EwpField['kind']; label: string; p: PageProps; align?: 'num' }) {
  const f = p.byCell.get(`${sheet}!${cell}`)
  const formula = p.view.formulas[cell]
  if (formula !== undefined) {
    const v = evaluate(formula, sheet, p.ctx)
    return <span className={styles.computed} data-negative={typeof v === 'number' && v < 0 && kind === 'money' ? 'yes' : undefined}>{display(v, kind) || (kind === 'money' ? '0.00' : '')}</span>
  }
  if (p.view.locked?.[cell] !== undefined) return <span className={styles.fixed}>{p.view.locked[cell]}</span>
  if (!f) return <span className={styles.fixed}>—</span>
  if (!f.editable) return <span className={styles.fixed} title={f.source}>{display(f.value, kind)}</span>
  return <CellInput f={f} kind={kind} label={`${label} (${sheet}!${cell})`} p={p} align={align} />
}

/** An input cell: amounts shown as the workpapers show them (1,234.50; negatives in brackets) until it is being typed in. */
function CellInput({ f, kind, label, p, align }: { f: EwpField; kind: EwpField['kind']; label: string; p: PageProps; align?: 'num' }) {
  const [focused, setFocused] = useState(false)
  const changed = f.id in p.draft
  const raw = p.shown(f)
  const numeric = kind === 'money' || kind === 'number' || kind === 'percent'
  const value = !focused && kind === 'money' && raw !== '' && !Number.isNaN(asNumber(raw)) && /\d/.test(raw) ? money(String(asNumber(raw))) : raw
  return (
    <input
      className={`${styles.input} ${align === 'num' || numeric ? styles.inputNum : ''}`}
      data-changed={changed ? 'yes' : f.status === 'edited' ? 'edited' : f.status === 'empty' ? undefined : 'agent'}
      aria-label={label}
      title={[f.source, f.note, f.edited_by ? `changed by ${f.edited_by} (agent: ${f.agent_value ?? '—'})` : ''].filter(Boolean).join(' — ') || undefined}
      type={kind === 'date' ? 'date' : 'text'}
      inputMode={numeric ? 'decimal' : undefined}
      value={value}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      onChange={(e) => p.edit(f, e.target.value)}
    />
  )
}

function Block({ block, ...p }: { block: EwpBlock } & PageProps) {
  const sheet = p.view.sheet
  if (block.type === 'section') return <h3 className={styles.section}>{block.title}</h3>
  if (block.type === 'note') return <p className={styles.hint}>{block.text}</p>
  if (block.type === 'b1') return <B1Block {...p} />
  if (block.type === 'lines') {
    return (
      <table className={styles.lines} aria-label={block.title || `${p.view.key} figures`}>
        <tbody>
          {block.rows.map((r) => (
            <tr key={r.cell} data-total={r.total || undefined}>
              <th scope="row">{r.label}</th>
              <td className={styles.num}><Cell sheet={sheet} cell={r.cell} kind={r.kind} label={r.label} p={p} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    )
  }
  return <TableBlock block={block} p={p} />
}

/** A table of the sheet: the rows with figures, one empty row to add a line, and "Add line" for more. */
function TableBlock({ block, p }: { block: Extract<EwpBlock, { type: 'table' }>; p: PageProps }) {
  const sheet = p.view.sheet
  const filled = (r: number) => block.columns.some((c) => {
    const f = p.byCell.get(`${sheet}!${c.col}${r}`)
    return !!f && p.shown(f) !== ''
  })
  const lastFilled = block.rows.reduce((last, row, i) => (filled(row.r) || row.label ? i : last), -1)
  const [extra, setExtra] = useState(1)
  const visible = block.rows.slice(0, Math.min(block.rows.length, lastFilled + 1 + extra))
  const more = visible.length < block.rows.length
  return (
    <div className={styles.tableWrap}>
      <h4 className={styles.tableTitle}>{block.title}</h4>
      <table className={styles.grid} aria-label={block.title}>
        <thead>
          <tr>{block.columns.map((c) => <th key={c.col} className={c.kind === 'money' || c.kind === 'percent' ? styles.num : undefined}>{c.header}</th>)}</tr>
        </thead>
        <tbody>
          {visible.map((row) => (
            <tr key={row.r}>
              {block.columns.map((c, i) => (
                <td key={c.col} className={c.kind === 'money' || c.kind === 'percent' ? styles.num : undefined}>
                  {i === 0 && row.label ? <span className={styles.fixed}>{row.label}</span> : (
                    <Cell sheet={sheet} cell={`${c.col}${row.r}`} kind={c.kind} label={`${block.title} - ${c.header}${row.label ? ` (${row.label})` : ''} row ${row.r}`} p={p} />
                  )}
                </td>
              ))}
            </tr>
          ))}
          {block.totals && (
            <tr data-total>
              {block.columns.map((c, i) => (
                <td key={c.col} className={c.kind === 'money' || c.kind === 'percent' ? styles.num : undefined}>
                  {block.totals!.cells[c.col] ? <Cell sheet={sheet} cell={block.totals!.cells[c.col]} kind={c.kind} label={block.totals!.label} p={p} /> : i === 0 ? block.totals!.label : ''}
                </td>
              ))}
            </tr>
          )}
        </tbody>
      </table>
      {more && (
        <button type="button" className={styles.addLine} onClick={() => setExtra((n) => n + 1)}><Plus size={12} /> Add line</button>
      )}
    </div>
  )
}

/** B1, the review summary: every balance with its workpaper; a workpaper's balance follows its view as it changes. */
function B1Block(p: PageProps) {
  const g = p.run.gst
  const live = new Map<string, number>()
  for (const v of p.views) {
    const r = p.reconsOf(v)[0]
    if (r && !live.has(v.key)) live.set(v.key, r.workpaper)
  }
  const rows = (g.b1_rows ?? []).map((r) => (live.has(r.workpaper) && r.wp_balance !== null ? { ...r, wp_balance: live.get(r.workpaper)!.toFixed(2) } : r))
  if (!rows.length) return <p className={styles.hint}>No general ledger or trial balance was found, so B1 has nothing to compare.</p>
  return <B1Table rows={rows} fields={g.fields ?? []} shown={p.shown} edit={p.edit} tolerance={p.tolerance} />
}

function ReconBox({ r, tolerance }: { r: Recon; tolerance: number }) {
  const off = r.variance !== null && Math.abs(r.variance) > tolerance
  return (
    <section className={styles.recon} aria-label={`Reconciliation summary: ${r.label}`}>
      <h4>Reconciliation summary <small>{r.label}</small></h4>
      <dl>
        <dt>Balance per workpaper</dt><dd>{money(r.workpaper.toFixed(2))}</dd>
        <dt>{r.glLabel}</dt><dd>{r.gl === null ? '— (not in the ledger)' : money(r.gl.toFixed(2))}</dd>
        <dt>Variance</dt><dd data-off={off || undefined}>{r.variance === null ? '—' : money(r.variance.toFixed(2))}</dd>
      </dl>
    </section>
  )
}

function Supporting({ view, byCell }: { view: EwpView; byCell: Map<string, EwpField> }) {
  const accounts = accountsOf(view, byCell)
  return (
    <div className={styles.sideBody}>
      <h4><Landmark size={13} /> Accounts <small>{accounts.length}</small></h4>
      {accounts.length ? (
        <ul className={styles.items}>
          {accounts.map((a) => (
            <li key={`${a.code}-${a.name}`}><code>{a.code}</code> <span>{a.name}</span><b>{money(a.closing)}</b></li>
          ))}
        </ul>
      ) : <p className={styles.hint}>No ledger account is taken to this workpaper.</p>}
      <h4><FileText size={13} /> Documents <small>{view.documents.length}</small></h4>
      {view.documents.length ? (
        <ul className={styles.items}>
          {view.documents.map((d) => (
            <li key={`${d.path}${d.name}`} title={d.note}><span>{d.name}</span><span className={styles.chip} data-tone={d.status === 'used' ? 'success' : ''}>{d.status}</span></li>
          ))}
        </ul>
      ) : <p className={styles.hint}>No document in the folder supports this workpaper.</p>}
    </div>
  )
}

function ReviewPoints({ view, run, jobKey }: { view: EwpView; run: WpRun; jobKey: string }) {
  const g = run.gst
  const mutate = useReviewPoint(jobKey, run.run_id)
  const points = view.review.map((id) => (g.exceptions ?? []).find((x) => x.id === id)).filter((x): x is NonNullable<typeof x> => !!x)
  if (!points.length) return <div className={styles.sideBody}><p className={styles.hint}>The agent raised nothing on this workpaper.</p></div>
  return (
    <div className={styles.sideBody}>
      <ul className={styles.pointList}>
        {points.map((x) => {
          const state = g.review_state?.[x.id]
          const cleared = !!state?.cleared
          return (
            <li key={x.id} data-cleared={cleared || undefined}>
              <span className={styles.tag} data-severity={x.severity}>{x.severity}</span>
              <p>{x.text}</p>
              {x.next_evidence && <small>Next evidence: {x.next_evidence}</small>}
              {state && <small>{cleared ? 'Cleared' : 'Reopened'} by {state.by} {state.at ? format(parseISO(state.at), 'dd-MM-yy HH:mm') : ''}</small>}
              <Button size="sm" variant="subtle" disabled={mutate.isPending} onClick={() => mutate.mutate({ id: x.id, cleared: !cleared })}>
                {cleared ? <><RotateCcw size={12} /> Reopen</> : <><Check size={12} /> Clear</>}
              </Button>
            </li>
          )
        })}
      </ul>
      {mutate.isError && <p role="alert" className={styles.error}>{extractErrorMessage(mutate.error, 'The review point could not be updated.')}</p>}
    </div>
  )
}
