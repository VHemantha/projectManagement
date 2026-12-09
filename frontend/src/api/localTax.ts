import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiClient } from './client'

/** The Local Tax workflow (AFIT, 22 Nov 2026), for Team 3 > Local's cards only. Money arrives as strings
 * (exact decimals from the engine). */
export type Money = string | null
export type StageKey = 'questionnaire' | 'fs' | 'computation' | 'return'
export type StageStatus = 'not_started' | 'in_progress' | 'ready_for_review' | 'approved'

export interface IncomeLine {
  id?: string
  category: string
  description: string
  amount: string
  lkr_amount?: string
  treatment: 'auto' | 'taxable' | 'exempt' | 'final_wht' | 'special_rate'
  source?: string
  foreign?: { country: string; currency: string; foreign_amount: string; rate: string; service_used_outside: boolean; received_in_fx_through_bank: boolean; foreign_tax_paid: string }
  expenses: { id?: string; description: string; amount: string; classification: 'allowable' | 'disallowable' | 'capital' | 'clarify' }[]
}
export interface AssetLine { id?: string; kind: string; description: string; value: string; ownership?: string; acquired?: string; notes?: string; source?: string }
export interface LiabilityLine { id?: string; kind: string; description: string; value: string; lender?: string; notes?: string; source?: string }
export interface PaymentLine { id?: string; type: string; amount: string; date: string; reference: string; creditable?: boolean | null; source?: string }
export interface CompLine { id?: string; label: string; amount: string; note?: string; source?: string }
export type StandardAdjustmentKey = 'depreciation' | 'amortisation' | 'doubtful_debts' | 'gratuity_expense' | 'gratuity_paid'
/** An adjustment the computation takes from the books: depreciation, amortisation, doubtful debts, gratuity (AFIT, 29 Nov 2026). */
export interface StandardAdjustment { key: StandardAdjustmentKey; label: string; side: 'add' | 'deduct'; amount: Money; why: string; on: boolean; accounts: string[]; how?: string }
export interface CapitalAllowance { id?: string; label: string; asset_class: string; cost: string; amount: string }
export interface SpecialIncome { id?: string; label: string; amount: string; rate_key: string }

export interface FixedAsset { id?: string; description: string; asset_class: string; acquired?: string; cost: string; ca_claimed_bf?: string; allowance?: string; disposed?: string; proceeds?: string; source?: string }
export interface LossYear { id?: string; ya: string; amount: string; source?: string }
export type DisclosureKey = 'commitments' | 'contingencies' | 'events' | 'related' | 'risk'

export interface EngagementData {
  income?: IncomeLine[]
  assets?: AssetLine[]
  liabilities?: LiabilityLine[]
  payments?: PaymentLine[]
  qualifying_payments?: string
  losses_bf?: string
  expected_skipped?: boolean
  computation?: { add_backs?: CompLine[]; deductions?: CompLine[]; capital_allowances?: CapitalAllowance[]; special_income?: SpecialIncome[]; pbt_manual?: string
    /** standard adjustments from the books switched off, and the gratuity paid where the books can't show it (AFIT, 29 Nov 2026) */
    auto_off?: StandardAdjustmentKey[]; gratuity_paid?: string }
  /** the related party note's figures the books don't give (AFIT, 29 Nov 2026) */
  /** the accountant's footnote under a note of the financial statements, by the note's key (AFIT, 29 Nov 2026) */
  note_footnotes?: Record<string, string>
  related_party?: Partial<Record<'advanced' | 'advanced_py' | 'repaid' | 'repaid_py' | 'kmp' | 'kmp_py', string>>
  return_overrides?: Record<string, string | null>
  fixed_assets?: FixedAsset[]
  loss_history?: LossYear[]
  prior_year?: { ya: string; source: string; items: { label: string; amount: string }[] }
  policy_text?: Record<string, string>
  fs_scope?: 'income_statement' | 'full'
  field_sources?: Record<string, string>
  bank_balances?: { id?: string; bank: string; account: string; date: string; balance: string; source?: string }[]
  directors?: string
  director_count?: number | null
  company_secretary?: string
  shares_issued?: string
  /** The questionnaire's answers the notes are written from (28 Nov 2026): commitments, contingencies, events after
   * the reporting period, related parties and financial risk - "yes" with the details, or "no". */
  disclosures?: Partial<Record<DisclosureKey, { answer: '' | 'yes' | 'no'; details: string }>>
  note_text?: Record<string, string>
  ppe?: PpeData
  tb_source?: { kind: 'upload' | 'entered' | 'story' | 'instructions'; label: string; story?: string; at: string; by: string }
  comparatives_source?: { document: string; at: string; by: string; accounts: number; notes: string[] }
  /** The audit or compilation report's wording as edited, by report and section (AFIT, 26 Nov 2026). */
  report_text?: Partial<Record<'audit' | 'compilation', Record<string, string>>>
  report_date?: string
  last_update?: { at: string; by: string; stage: string; figures: Record<string, string | null> }
  fs_edits?: { items?: Record<string, FsEditItem>; journal?: number | null; notes?: string[]; posted?: string }
  /** Last year's cash flow statement as printed: this year's cash flow comparatives (27 Nov 2026). */
  prior_cash_flow?: { document: string; lines: { section: string; label: string; amount: string }[] }
}

/** A figure edited on the statements (AFIT, 26 Nov 2026): the change it makes in trial balance signs (debit +). */
export interface FsEditItem { delta: string; from: string; to: string; by: string; at: string }
export interface FsEdits {
  items: (FsEditItem & { heading: string; label: string })[]
  difference: string
  balanced: boolean
  needs_balance: boolean
  journal: { id: number; ref: string; status: string } | null
  can_post: boolean
}
/** The practitioner's report in the firm's format - the auditor's or the compilation report - a document of its own. */
export interface PractitionerReport {
  kind: 'audit' | 'compilation'
  label: string
  date: string
  date_text: string
  sections: { key: string; kind: 'title' | 'addressee' | 'heading' | 'para'; text: string; standard: string; edited: boolean }[]
  signature: string[]
  draft_note: string
}
export interface UpdateChange { key: string; label: string; from: string | null; to: string | null }

// --- PPE & depreciation (AFIT, 24 Nov 2026) ------------------------------------------------------------------------
export interface PpeAddition { id?: string; description: string; category: string; purchase_date: string; available_date: string; cost: string; source?: string; confirmed?: boolean }
export interface PpeDisposal { id?: string; description: string; category: string; date: string; cost: string; accumulated_bf: string; proceeds: string; source?: string }
export interface PpeData {
  accounts?: Record<string, { category: string; role: 'cost' | 'accumulated'; by?: 'person' | 'ai' | 'rule' }>
  opening?: Record<string, { cost: string; accumulated: string; source?: string }>
  additions?: PpeAddition[]
  disposals?: PpeDisposal[]
  options?: { proceeds_code?: string }
}
export interface PolicyRow { key: string; label: string; method: 'straight_line' | 'reducing_balance'; rate: string; residual: string }
export interface PpeCategory {
  key: string; label: string; method: string; rate: string; residual: string
  cost: { opening: Money; additions: Money; disposals: Money; closing: Money }
  accumulated: { opening: Money; charge: Money; disposals: Money; closing: Money }
  nbv: { opening: Money; closing: Money }
  monthly: Money[]; fully_depreciated: boolean; opening_source: string
  additions: (PpeAddition & { months: number; charge: Money })[]
  disposals: (PpeDisposal & { months: number; charge: Money; accumulated_on_disposal: Money; nbv: Money; gain: Money })[]
}
export interface PpeState {
  policy: PolicyRow[]
  policy_about: { saved: boolean; client: string; by?: string; at?: string }
  methods: Record<string, string>
  accounts: { code: string; name: string; category: string; role: 'cost' | 'accumulated'; by: string; amount: Money; comparative: Money }[]
  opening: Record<string, { cost: Money; accumulated: Money; source: string }>
  schedule: { available: boolean; reason?: string; start?: string; end?: string; months?: string[]; categories: PpeCategory[]; monthly?: Money[];
    totals?: Record<'cost_open' | 'additions' | 'disposals_cost' | 'cost_close' | 'acc_open' | 'charge' | 'acc_disposals' | 'acc_close' | 'proceeds' | 'gain', Money>;
    flags: { severity: 'blocking' | 'review' | 'info'; text: string }[]; convention?: string }
  journal: { lines: { code: string; name: string; amount: string; heading: string }[]; explain: string[]; residual: Money; charge: Money }
  status: 'not_approved' | 'approved' | 'changed'
  approved: { at?: string; by?: string; charge?: string }
  journal_ref: string
  reconciliation: { key: string; label: string; schedule_cost: Money; tb_cost: Money; schedule_accumulated: Money; tb_accumulated: Money; agrees: boolean }[]
  options: { proceeds_code: string }
  additions: PpeAddition[]
  disposals: PpeDisposal[]
  blocking: string[]
}
export interface JournalRegister {
  journals: Adjustment[]
  accounts: { code: string; name: string; heading: string; original: string; journals: string; adjusted: string }[]
  approved: number
  proposed: number
}

export interface Engagement {
  id: number
  task: string
  entity_type: 'individual' | 'company' | 'partnership'
  residency: 'resident' | 'non_resident'
  year_of_assessment: string
  fy_end: string | null
  tax_type: 'CIT' | 'IIT' | 'PIT'
  legal_name: string
  client_name: string
  tin: string
  nic_or_reg: string
  address: string
  activity: string
  reporting_framework: 'full' | 'smes' | 'smaller'
  audited: boolean
  expected_tax: Money
  expected_basis: 'total' | 'remaining'
  data: EngagementData
  stages: Record<StageKey, { status: StageStatus; by?: string; at?: string; reopened?: boolean }>
  version: number
  can_approve: boolean
  can_validate?: boolean
  updated_at: string
}

export interface CompLineOut { key: string; label: string; amount: Money; kind: string; note: string; rule: string; ref: string; source: string; level: number }
export interface Computation {
  lines: CompLineOut[]
  taxable_income: Money
  income_tax: Money
  credits: Money
  payable: Money
  pbt?: Money
  flags: { severity: string; text: string }[]
  rules: { rule: string; ref: string; validated: boolean; value: unknown; reviewed_by?: string }[]
  unvalidated: boolean
  capital_allowance_schedule?: CaSchedule | null
  standard_adjustments?: StandardAdjustment[]
  loss_schedule?: { rows: { ya: string; bf: Money; utilised: Money; cf: Money; current?: boolean }[]; totals: { bf: Money; utilised: Money; cf: Money } }
}
export interface CaRow { id: string; description: string; asset_class: string; label: string; cost: Money; claimed_bf: Money; wdv_bf: Money; rate: Money; allowance: Money; balancing_charge: Money; balancing_allowance: Money; wdv_cf: Money; disposed: string; manual?: boolean; ref: string }
export interface CaSchedule { rows: CaRow[]; totals: Record<'cost' | 'claimed_bf' | 'allowance' | 'balancing_charge' | 'balancing_allowance' | 'wdv_cf', Money>; flags: { severity: string; text: string }[] }
export interface Check { label: string; passed: boolean; difference: Money }
/** A cash flow line; comparative: last year's figure from last year's statement of cash flows (28 Nov 2026). */
export interface CashRow { label: string; amount: Money; note: string; comparative?: Money; prior_only?: boolean }
export interface CashSection { key: string; title: string; rows: CashRow[]; subtotal: { label: string; amount: Money; comparative?: Money } | null; after?: CashRow[]; total: { label: string; amount: Money; comparative?: Money } }
export interface Note { no: number; key: string; title: string; text?: string; to_complete?: boolean; editable?: boolean; total?: Money; total_comparative?: Money; lines?: { code: string; name: string; amount: Money; comparative: Money }[]; rows?: { label: string; amount: Money }[]; policies?: { key: string; title: string; text: string; standard: boolean }[]
  /** the related party note's parts (AFIT, 29 Nov 2026) */
  sections?: { key: string; title: string; text: string; rows: { label: string; amount: Money | null; comparative: Money | null }[] }[] }
export interface Statements {
  scope?: 'income_statement' | 'full'
  equity: null | { rows: { label: string; share_capital: Money; reserves: Money; retained_earnings: Money; total: Money; kind?: string }[]; check: Check; notes: string[] }
  cash_flows: null | { available: false; reason: string } | { available: true; sections: CashSection[]; net_change: Money; opening_cash: Money; closing_cash: Money; check: Check; notes: string[]; has_comparative?: boolean; comparative_source?: string; net_change_comparative?: Money; opening_cash_comparative?: Money; closing_cash_comparative?: Money }
  notes: Note[]
  audit_report: { label: string; title: string; addressee: string; sections: { title: string; text: string }[]; signature: string } | null
}
export interface TbRow { code: string; name: string; amount: Money; comparative: Money; heading: string; heading_by?: string; adjusted?: boolean; original?: Money; edit?: boolean }
export interface PlFigures { revenue: Money; cost_of_sales: Money; gross_profit: Money; other_income: Money; admin_expenses: Money; distribution_expenses: Money; finance_costs: Money; pbt: Money; income_tax_expense: Money; profit: Money; oci: Money; total_comprehensive_income: Money }
export interface Financials {
  kind: 'company' | 'individual'
  pl?: { current: PlFigures; comparative: PlFigures | null }
  bs?: Record<string, { label: string; kind: string; amount: Money; comparative: Money; lines: { code: string; name: string; amount: Money }[] }>
  totals?: { assets: Money; equity: Money; liabilities: Money }
  pbt?: Money
  checks?: { label: string; passed: boolean; difference: Money }[]
  unusual?: string[]
  unmapped?: { code: string; name: string; amount: Money }[]
  tb?: TbRow[]
  has_comparative?: boolean
  sources?: { id: string; category: string; description: string; income: Money; expenses: { description: string; amount: Money; classification: string }[]; expenses_total: Money; net: Money }[]
  total_income?: Money
  total_expenses?: Money
  net?: Money
}
export interface Scenario { key: string; label: string; group: string; amount: Money; scope: string; feasible: boolean; proposed?: Money; change?: Money; reason?: string }
export interface Reverse {
  expected: Money
  basis: 'total' | 'remaining'
  calculated: Money
  variance: Money
  taxable_income: Money
  required_taxable_income: Money
  taxable_income_difference: Money
  scenarios: Scenario[]
  unsupported?: string
}
export interface ReturnField { code: string; label: string; value: string | null; source: string; required: boolean; missing: boolean; kind: string; overridden?: boolean; computed?: string | null; validated?: boolean; official?: string }
export interface DraftReturn { sections: { key: string; title: string; fields: ReturnField[] }[]; missing: { section: string; code: string; label: string }[]; note: string; validated?: boolean; unchecked?: number }
export interface Adjustment {
  id: number
  kind: 'journal' | 'reclass' | 'tax' | 'reverse'
  scope: 'accounting' | 'tax'
  target: string
  label: string
  original: Money
  proposed: Money
  difference: Money
  lines: { code: string; name?: string; amount: string }[]
  reason: string
  evidence: { id: number; name: string } | null
  evidence_note: string
  status: 'proposed' | 'approved' | 'rejected'
  history: unknown[]
  created_by: string
  created_at: string
  decided_by: string
  decided_at: string | null
  decision_note: string
  ref?: string
  entry_date?: string | null
  reverses?: number | null
  reversed_by?: number[]
  managed?: boolean
}
export interface Lever { key: string; label: string; group: string; amount: Money; scope: string }
export interface Alert { stage: StageKey; severity: 'blocking' | 'review' | 'info'; text: string }

export interface LocalTaxState {
  engagement: Engagement
  financials: Financials | null
  computation: Computation | null
  reverse: Reverse | null
  return: DraftReturn | null
  statements?: Statements | null
  alerts: Alert[]
  years: string[]
  rules_status?: string
  adjustments: Adjustment[]
  levers?: Lever[]
  progress?: Record<StageKey, number>
  documents?: { documents: number; unread: number; to_verify: number; open_flags: number }
  ppe?: PpeState | null
  journals?: JournalRegister
  fs_edits?: FsEdits | null
  report?: PractitionerReport | null
  /** the numbered notes of the financial statements, each with a place for a footnote (AFIT, 29 Nov 2026) */
  document_notes?: { key: string; no: number; title: string }[]
}

/** A change the client asked for, proposed by Local_Tax_AI in the chat and checked by code (AFIT, 26 Nov 2026): applied by
 * the accountant one at a time; a journal or a tax adjustment is applied as a proposal, approved like any other. */
export interface ClientChange {
  n: number
  type: 'field' | 'journal' | 'tax_adjustment' | 'note' | 'policy' | 'heading'
  target: string
  value: string
  label: string
  from: string
  to: string
  reason: string
  /** A journal's lines, with the amounts worked out by code ("sets"/"was": the balance asked for, and the one before). */
  lines?: { code: string; name: string; heading: string; amount: string; sets?: string; was?: string }[]
  status: 'proposed' | 'applied' | 'dismissed'
  result?: string
  by?: string
  at?: string
}
export interface AiMessage {
  id: number
  role: 'person' | 'ai'
  text: string
  data: { points?: string[]; uncertain?: boolean; what_if?: WhatIf | null; changes?: ClientChange[]; changes_dropped?: string[] }
  by: string
  at: string
}
export interface WhatIf { lever: { key: string; label: string }; original: Money; proposed: Money; difference: Money; taxable_before: Money; taxable_after: Money; tax_before: Money; tax_after: Money; remaining_variance?: Money; hypothetical: true }
export interface PriorProposal { index: number; action: 'match' | 'new' | 'ppe' | 'cash_flow' | 'tax_rec' | 'ignore'; code: string; heading: string; why?: string; category?: string }
export interface Extraction { id: number; kind: string; document: string; status: string; created_at: string; data: { lines: { description: string; amount: string; category: string; code: string; comparative: string; date?: string; cite: string }[]; gaps: string[]; summary: string; year_of_assessment?: string; proposals?: PriorProposal[]; link?: string } }
export const EXTRACTION_USES: { key: string; label: string }[] = [
  { key: 'trial_balance', label: 'Trial balance' }, { key: 'general_ledger', label: 'General ledger (summed into the TB)' },
  { key: 'income', label: 'Income lines' }, { key: 'payments', label: 'Tax payments' },
  { key: 'prior_return', label: "Prior year's return / computation" }, { key: 'fixed_assets', label: 'Fixed asset register' },
]
export interface AiItems { summary: string; questions: string[]; items: { title: string; text: string; reference: string; lever: string | null; severity: string; needs_review: boolean }[] }

const base = (key: string) => `/local-tax/tasks/${key}/`
const qk = (key: string) => ['local-tax', key]

export function useLocalTax(key: string) {
  return useQuery({ queryKey: qk(key), queryFn: async () => (await apiClient.get<LocalTaxState>(base(key))).data })
}

function useStateMutation<T>(key: string, fn: (vars: T) => Promise<LocalTaxState>) {
  const queryClient = useQueryClient()
  return useMutation({ mutationFn: fn, onSuccess: (data) => queryClient.setQueryData(qk(key), data) })
}

export function useSaveLocalTax(key: string) {
  return useStateMutation(key, async (patch: Partial<Omit<Engagement, 'data'>> & { data?: EngagementData; stage?: StageKey; reason?: string }) =>
    (await apiClient.patch<LocalTaxState>(base(key), patch)).data)
}

export function usePutTb(key: string) {
  return useStateMutation(key, async (rows: Partial<TbRow>[]) => (await apiClient.put<LocalTaxState>(`${base(key)}tb/`, { rows })).data)
}

/** A dummy trial balance made up by Local_Tax_AI from the accountant's story (previewed, then used). */
export interface StoryTb {
  rows: { code: string; name: string; heading: string; amount: string; comparative: string }[]
  story: string
  assumptions: string[]
  notes: string[]
  /** Any figure made up (dummy data); false when every figure came from the accountant's instructions. */
  made_up?: boolean
}
export function useTbStory(key: string) {
  return useMutation({ mutationFn: async (story: string) => (await apiClient.post<StoryTb>(`${base(key)}ai/tb-story/`, { story })).data })
}
export function useUseStoryTb(key: string) {
  return useStateMutation(key, async ({ rows, story, made_up = true }: { rows: StoryTb['rows']; story: string; made_up?: boolean }) =>
    (await apiClient.put<LocalTaxState>(`${base(key)}tb/`, { rows, source: made_up ? 'story' : 'instructions', story })).data)
}

/** Last year's financial statements read for this year's comparatives: a Drive link or a document attached. */
export function usePriorFs(key: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: { link?: string; attachment_id?: number }) =>
      (await apiClient.post<{ extraction: Extraction; state: LocalTaxState }>(`${base(key)}prior-fs/`, body)).data,
    onSuccess: (data) => queryClient.setQueryData(qk(key), data.state),
  })
}
export function useApplyComparatives(key: string) {
  return useStateMutation(key, async ({ id, mapping }: { id: number; mapping: PriorProposal[] }) =>
    (await apiClient.post<LocalTaxState>(`${base(key)}extractions/${id}/decide/`, { decision: 'confirm', use_as: 'comparatives', mapping })).data)
}

// --- PPE & depreciation, journals -----------------------------------------------------------------------------------
export function useSavePolicy(key: string) {
  return useStateMutation(key, async (policy: PolicyRow[]) => (await apiClient.put<LocalTaxState>(`${base(key)}ppe/policy/`, { policy })).data)
}
export function useApproveDepreciation(key: string) {
  return useStateMutation(key, async () => (await apiClient.post<LocalTaxState>(`${base(key)}ppe/approve/`, {})).data)
}
export interface PpeClassify { suggestions: { code: string; category: string; role: 'cost' | 'accumulated'; reason: string }[]; notes: string[] }
export function usePpeClassify(key: string) {
  return useMutation({ mutationFn: async () => (await apiClient.post<PpeClassify>(`${base(key)}ai/ppe-classify/`, {})).data })
}
export function useReverseJournal(key: string) {
  return useStateMutation(key, async ({ id, reason }: { id: number; reason: string }) =>
    (await apiClient.post<LocalTaxState>(`${base(key)}adjustments/${id}/reverse/`, { reason })).data)
}

export function useUploadTb(key: string) {
  return useStateMutation(key, async (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return (await apiClient.post<LocalTaxState>(`${base(key)}tb/upload/`, form, { headers: { 'Content-Type': 'multipart/form-data' } })).data
  })
}

export function useMapLine(key: string) {
  return useStateMutation(key, async ({ code, heading }: { code: string; heading: string }) =>
    (await apiClient.patch<LocalTaxState>(`${base(key)}tb/${encodeURIComponent(code)}/`, { heading })).data)
}

export interface AdjustmentInput {
  kind: Adjustment['kind']
  target?: string
  proposed?: string
  label?: string
  reason: string
  evidence_id?: number | null
  evidence_note?: string
  lines?: { code: string; name?: string; amount: string; heading?: string }[]
  entry_date?: string
}

export function useProposeAdjustment(key: string) {
  return useStateMutation(key, async (body: AdjustmentInput) => (await apiClient.post<LocalTaxState>(`${base(key)}adjustments/`, body)).data)
}

export function useEditAdjustment(key: string) {
  return useStateMutation(key, async ({ id, ...body }: Partial<AdjustmentInput> & { id: number }) =>
    (await apiClient.patch<LocalTaxState>(`${base(key)}adjustments/${id}/`, body)).data)
}

export function useDecideAdjustment(key: string) {
  return useStateMutation(key, async ({ id, decision, note }: { id: number; decision: 'approve' | 'reject'; note?: string }) =>
    (await apiClient.post<LocalTaxState>(`${base(key)}adjustments/${id}/decide/`, { decision, note })).data)
}

export function useSetStage(key: string) {
  return useStateMutation(key, async ({ stage, status, acknowledge }: { stage: StageKey; status: StageStatus; acknowledge?: boolean }) =>
    (await apiClient.post<LocalTaxState>(`${base(key)}stages/${stage}/`, { status, acknowledge_unvalidated: acknowledge || undefined })).data)
}

/** The 409 the API answers when approving figures that rest on rules not yet validated: the rules, to confirm. */
export function needsAcknowledgement(error: unknown): string[] | null {
  const data = (error as { response?: { status?: number; data?: { needs_acknowledgement?: boolean; unvalidated?: string[] } } })?.response
  return data?.status === 409 && data.data?.needs_acknowledgement ? data.data.unvalidated ?? [] : null
}

// --- Phase 4: the tax professional's review of the rules and the return's field references -----------------------
export interface ReviewedRule {
  rule: string; label: string; value: unknown; file_value: unknown; ref: string; validated: boolean; reviewed_by: string; reviewed_at: string; conditions: string[]
  history: { status: 'validated' | 'corrected'; value: unknown; file_value: unknown; ref: string; note: string; active: boolean; by: string; at: string }[]
}
export interface FieldReview { id: number; entity_type: 'company' | 'partnership' | 'individual'; code: string; official: string; note: string; active: boolean; by: string; at: string }
export interface RuleRegister { year_of_assessment: string; status: string; legislation: string; rules: ReviewedRule[]; validated: number; total: number; fields: FieldReview[]; can_validate: boolean }
export interface RuleCheckResult { agrees: 'yes' | 'no' | 'unclear'; value_in_document: string; quote: string; cite: string; note: string; document: string }

const ya = (year: string) => year.replace('/', '-')

export function useRuleRegister(year: string) {
  return useQuery({ queryKey: ['local-tax-rules', year], queryFn: async () => (await apiClient.get<RuleRegister>(`/local-tax/rules/${ya(year)}/review/`)).data })
}

function useRegisterMutation<T>(year: string, fn: (vars: T) => Promise<RuleRegister>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: (data) => {
      queryClient.setQueryData(['local-tax-rules', year], data)
      queryClient.invalidateQueries({ queryKey: ['local-tax'] })
    },
  })
}

export function useReviewRule(year: string) {
  return useRegisterMutation(year, async (body: { rule: string; action: 'validate' | 'correct' | 'withdraw'; value?: unknown; ref?: string; note?: string }) =>
    (await apiClient.post<RuleRegister>(`/local-tax/rules/${ya(year)}/review/`, body)).data)
}

export function useReviewField(year: string) {
  return useRegisterMutation(year, async (body: { entity_type: 'company' | 'partnership' | 'individual'; code: string; official?: string; note?: string; withdraw?: boolean }) =>
    (await apiClient.post<RuleRegister>(`/local-tax/rules/${ya(year)}/fields/`, body)).data)
}

export function useRuleCheck(year: string) {
  return useMutation({
    mutationFn: async ({ rule, file }: { rule: string; file: File }) => {
      const form = new FormData()
      form.append('rule', rule)
      form.append('file', file)
      return (await apiClient.post<RuleCheckResult>(`/local-tax/rules/${ya(year)}/review/check/`, form, { headers: { 'Content-Type': 'multipart/form-data' } })).data
    },
  })
}

export async function reverseEffect(key: string, lever: string, proposed: string) {
  return (await apiClient.post<WhatIf>(`${base(key)}reverse/effect/`, { lever, proposed })).data
}

export function useMessages(key: string) {
  return useQuery({
    queryKey: [...qk(key), 'messages'],
    queryFn: async () => (await apiClient.get<{ messages: AiMessage[]; extractions: Extraction[] }>(`${base(key)}messages/`)).data,
  })
}

export function useAskLocalTax(key: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (question: string) => (await apiClient.post<{ message: AiMessage }>(`${base(key)}ai/chat/`, { question })).data,
    onSettled: () => queryClient.invalidateQueries({ queryKey: [...qk(key), 'messages'] }),
  })
}

/** Apply or dismiss a change the client asked for (from the chat). A journal whose balances have moved since comes back
 * worked out again (409) for the accountant to check: the conversation is reloaded either way. */
export function useClientChange(key: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ message, n, decision }: { message: number; n: number; decision: 'apply' | 'dismiss' }) =>
      (await apiClient.post<LocalTaxState>(`${base(key)}messages/${message}/changes/${n}/`, { decision })).data,
    onSuccess: (data) => queryClient.setQueryData(qk(key), data),
    onSettled: () => queryClient.invalidateQueries({ queryKey: [...qk(key), 'messages'] }),
  })
}

/** Update (AFIT, 26 Nov 2026): the workflow worked out again from everything entered, with what changed since the last update. */
export function useUpdateWorkflow(key: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (stage: StageKey) =>
      (await apiClient.post<{ state: LocalTaxState; changes: UpdateChange[]; first: boolean; at: string }>(`${base(key)}update/`, { stage })).data,
    onSuccess: (data) => {
      queryClient.setQueryData(qk(key), data.state)
      void queryClient.invalidateQueries({ queryKey: [...qk(key), 'messages'] })
    },
  })
}

/** A line of the statements shown at a new figure (never a total); flagged until the edits balance. */
export function useFsEdit(key: string) {
  return useStateMutation(key, async ({ heading, value }: { heading: string; value: string }) =>
    (await apiClient.post<LocalTaxState>(`${base(key)}fs/edit/`, { heading, value })).data)
}

export function useUndoFsEdit(key: string) {
  return useStateMutation(key, async (heading?: string) =>
    (await apiClient.delete<LocalTaxState>(`${base(key)}fs/edit/`, { data: heading ? { heading } : {} })).data)
}

/** The balanced statement edits to the trial balance: Local_Tax_AI chooses the accounts; a journal is proposed. */
export function usePostFsEdits(key: string) {
  return useStateMutation(key, async () => (await apiClient.post<LocalTaxState>(`${base(key)}fs/edits/post/`, {})).data)
}

export function useAiAgent<T>(key: string, agent: 'map-tb' | 'analyse' | 'reverse' | 'return' | 'policies') {
  return useMutation({ mutationFn: async (request?: string) => (await apiClient.post<T>(`${base(key)}ai/${agent}/`, { request })).data })
}

export function useExtract(key: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ attachmentId, kind }: { attachmentId: number; kind: string }) =>
      (await apiClient.post<{ extraction: Extraction }>(`${base(key)}ai/extract/`, { attachment_id: attachmentId, kind })).data,
    onSettled: () => queryClient.invalidateQueries({ queryKey: [...qk(key), 'messages'] }),
  })
}

export function useDecideExtraction(key: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, decision, use_as }: { id: number; decision: 'confirm' | 'reject'; use_as?: string }) =>
      (await apiClient.post<LocalTaxState>(`${base(key)}extractions/${id}/decide/`, { decision, use_as })).data,
    onSuccess: (data) => {
      queryClient.setQueryData(qk(key), data)
      queryClient.invalidateQueries({ queryKey: [...qk(key), 'messages'] })
    },
  })
}

/** A document (fs, computation or return) as PDF or Excel, saved by the browser - or, for a preview, opened. */
export async function downloadLocalTax(key: string, doc: 'fs' | 'computation' | 'return' | 'journals' | 'report' | 'ca', fmt: 'pdf' | 'xlsx' | 'docx', open = false) {
  const res = await apiClient.get<Blob>(`${base(key)}export/${doc}.${fmt}`, { responseType: 'blob' })
  const url = URL.createObjectURL(res.data)
  if (open) {
    window.open(url, '_blank', 'noopener')
    return
  }
  const disposition = String(res.headers?.['content-disposition'] ?? '')
  const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? `${key}-${doc}.${fmt}`
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  URL.revokeObjectURL(url)
}

export const money = (v: Money | number | undefined, opts: { brackets?: boolean } = {}) => {
  if (v === null || v === undefined || v === '') return '—'
  const n = Number(v)
  if (Number.isNaN(n)) return String(v)
  const text = Math.abs(n).toLocaleString('en-LK', { minimumFractionDigits: 0, maximumFractionDigits: 2 })
  return n < 0 ? (opts.brackets === false ? `-${text}` : `(${text})`) : text
}

export const STAGES: { key: StageKey; n: number; title: string; purpose: string }[] = [
  { key: 'questionnaire', n: 1, title: 'Client Info', purpose: 'Client details & documents' },
  { key: 'fs', n: 2, title: 'Financial Statements', purpose: 'Prepare financials' },
  { key: 'computation', n: 3, title: 'Tax Computation', purpose: 'Calculate income tax' },
  { key: 'return', n: 4, title: 'Draft Tax Return', purpose: 'Generate draft return' },
]

export const STATUS_LABEL: Record<StageStatus, string> = {
  not_started: 'Not Started',
  in_progress: 'In Progress',
  ready_for_review: 'Ready for Review',
  approved: 'Approved',
}


// --- Client Info: supporting documents, the client's Google Drive folder and the AI pre-fill ---------------------------
export interface SourceDoc {
  id: number; attachment_id: number; name: string; url: string; origin: 'upload' | 'drive'; drive_path: string; drive_url: string; kind: string
  summary: string; period_end: string | null; read_at: string | null; read_error: string; found: { fields: number; lines: number; balances: number }
}
export interface DocSource { document: string; attachment_id: number; document_id: number; cite: string }
export interface Suggestion { id: number; target: string; value: unknown; sources: DocSource[]; status: 'pending' | 'confirmed' | 'rejected'; edited: boolean; decided_by: string; decided_at: string | null }
export interface DocFlag { id: number; kind: 'missing' | 'unclear' | 'inconsistent'; target: string; text: string; sources: DocSource[]; status: 'open' | 'resolved'; resolution: string; resolved_by: string; resolved_at: string | null }
export interface DocsPayload {
  documents: SourceDoc[]; suggestions: Suggestion[]; flags: DocFlag[]; drive: { url: string; folder_id: string; synced_at: string | null }
  sync?: { added: number; updated: number; unchanged: number; skipped: { name: string; reason: string }[]; left: number }
  account_email?: string
}

const docsKey = (key: string) => ['local-tax', key, 'documents']

export function useDocuments(key: string) {
  return useQuery({ queryKey: docsKey(key), queryFn: async () => (await apiClient.get<DocsPayload>(`${base(key)}documents/`)).data })
}

export function useDriveAccount(enabled = true) {
  return useQuery({ queryKey: ['local-tax-drive-account'], enabled, staleTime: 60 * 60 * 1000,
    queryFn: async () => (await apiClient.get<{ account_email: string; configured: boolean; detail?: string }>('/local-tax/drive-account/')).data })
}

function useDocsMutation<T>(key: string, fn: (vars: T) => Promise<DocsPayload>) {
  const queryClient = useQueryClient()
  return useMutation({ mutationFn: fn, onSuccess: (data) => queryClient.setQueryData(docsKey(key), data) })
}

export function useLinkDrive(key: string) {
  return useDocsMutation(key, async (url: string) => (await apiClient.put<DocsPayload>(`${base(key)}drive/`, { url })).data)
}

export function useSyncDrive(key: string) {
  return useDocsMutation(key, async () => (await apiClient.post<DocsPayload>(`${base(key)}drive/sync/`, {})).data)
}

/** Local_Tax_AI reads the documents not yet read (or all, again), one at a time so the screen can show progress,
 * then puts the readings together into suggestions and flags. */
export function usePrefill(key: string) {
  const queryClient = useQueryClient()
  const [progress, setProgress] = useState<{ done: number; total: number; current: string } | null>(null)
  const mutation = useMutation({
    mutationFn: async ({ again, names }: { again?: boolean; names: Record<number, string> }) => {
      const { documents } = (await apiClient.post<{ documents: number[] }>(`${base(key)}prefill/start/`, { again })).data
      for (let i = 0; i < documents.length; i++) {
        setProgress({ done: i, total: documents.length, current: names[documents[i]] ?? 'document' })
        await apiClient.post(`${base(key)}prefill/read/`, { document_id: documents[i] })
      }
      setProgress({ done: documents.length, total: documents.length, current: '' })
      return (await apiClient.post<DocsPayload>(`${base(key)}prefill/finish/`, {})).data
    },
    onSuccess: (data) => {
      queryClient.setQueryData(docsKey(key), data)
      queryClient.invalidateQueries({ queryKey: qk(key), exact: true })
    },
    onSettled: () => setProgress(null),
  })
  return { ...mutation, progress }
}

export function useDecideSuggestion(key: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, decision, value }: { id: number; decision: 'confirm' | 'reject'; value?: unknown }) =>
      (await apiClient.post<DocsPayload & { state: LocalTaxState }>(`${base(key)}suggestions/${id}/decide/`, value === undefined ? { decision } : { decision, value })).data,
    onSuccess: ({ state, ...docs }) => {
      queryClient.setQueryData(qk(key), state)
      queryClient.setQueryData(docsKey(key), docs)
    },
  })
}

export function useResolveFlag(key: string) {
  return useDocsMutation(key, async ({ id, resolution }: { id: number; resolution: string }) =>
    (await apiClient.post<DocsPayload>(`${base(key)}flags/${id}/resolve/`, { resolution })).data)
}

export const DOC_KINDS: Record<string, string> = {
  trial_balance: 'Trial balance', bank_statement: 'Bank statement', bank_confirmation: 'Bank balance confirmation', general_ledger: 'General ledger',
  financial_statements: 'Financial statements', prior_return: 'Prior return / computation', fixed_assets: 'Fixed asset register',
  salary_certificate: 'Salary certificate', wht_certificate: 'WHT certificate', tax_payment: 'Tax payment', invoice_or_receipt: 'Invoice / receipt',
  registration: 'Registration document', loan_statement: 'Loan statement', other: 'Other',
}
