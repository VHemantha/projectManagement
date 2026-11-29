import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ComputationStage } from './ComputationStage'
import { QuestionnaireStage } from './QuestionnaireStage'
import { NotesView } from './Statements'
import type { LocalTaxState } from '@/api/localTax'

const m = vi.hoisted(() => {
  const idle = () => ({ mutate: vi.fn(), mutateAsync: vi.fn(async () => ({})), reset: vi.fn(), isPending: false, isError: false, error: null as unknown,
    data: undefined as unknown })
  return { idle, save: idle(), download: vi.fn() }
})
vi.mock('@/api/issues', async (orig) => ({ ...(await orig<typeof import('@/api/issues')>()), useUploadAttachment: m.idle, useAttachments: () => ({ data: [] }) }))
vi.mock('@/api/localTax', async (orig) => ({
  ...(await orig<typeof import('@/api/localTax')>()),
  useMessages: () => ({ data: { messages: [], extractions: [] }, isLoading: false }),
  useAskLocalTax: m.idle, useSaveLocalTax: () => m.save, useAiAgent: m.idle, useSetStage: m.idle, useUpdateWorkflow: m.idle,
  useProposeAdjustment: m.idle, useDecideAdjustment: m.idle, useEditAdjustment: m.idle,
  downloadLocalTax: m.download,
}))

const engagement = {
  id: 1, task: 'LOC-1', entity_type: 'company', residency: 'resident', year_of_assessment: '2025/26', fy_end: '2026-03-31', tax_type: 'CIT',
  legal_name: 'Sample Trading', client_name: 'Sample', tin: '1', nic_or_reg: 'PV1', address: '', activity: 'Trade', reporting_framework: 'smes', audited: true,
  expected_tax: null, expected_basis: 'total', data: { computation: { auto_off: [] }, related_party: {} },
  stages: { questionnaire: { status: 'approved' }, fs: { status: 'approved' }, computation: { status: 'in_progress' }, return: { status: 'not_started' } },
  version: 1, can_approve: true, updated_at: '',
}
const state = {
  engagement, financials: { kind: 'company', tb: [], unmapped: [], checks: [] }, reverse: null, return: null, alerts: [], years: ['2025/26'], adjustments: [], levers: [],
  computation: {
    lines: [{ key: 'ca_schedule', label: 'Capital allowances (per the capital allowance schedule)', amount: '-600000', kind: '', note: '', rule: '', ref: '',
      source: 'Capital allowance schedule', level: 1 }],
    taxable_income: '0', income_tax: '0', credits: '0', payable: '0', flags: [], rules: [], unvalidated: false, capital_allowance_schedule: null,
    standard_adjustments: [
      { key: 'depreciation', label: 'Depreciation (per the accounts)', side: 'add', amount: '400000.00', why: 'Capital allowances are deducted instead.', on: true,
        accounts: ['6030 Depreciation'] },
      { key: 'gratuity_paid', label: 'Gratuity paid during the year', side: 'deduct', amount: '80000.00', why: 'From the gratuity note.', on: true,
        accounts: ['2300 Provision for gratuity'], how: '300,000.00 + 130,000.00 - 350,000.00' }],
  },
  statements: { scope: 'full', equity: null, cash_flows: null, audit_report: null, notes: [{ no: 13, key: 'related', title: 'Related party disclosures', text: '',
    editable: true, sections: [
      { key: 'transactions', title: 'Transactions with directors', text: 'During the year, the directors provided financial assistance to the Company.',
        rows: [{ label: 'Funds advanced by directors', amount: '1850000', comparative: '1200000' }, { label: 'Repayments to directors', amount: '650000', comparative: '400000' }] },
      { key: 'balances', title: 'Outstanding balances', text: 'The amounts due to related parties are unsecured, interest-free and repayable on demand.',
        rows: [{ label: 'Amounts due to related parties', amount: '2500000', comparative: '1300000' }] },
      { key: 'kmp', title: 'Key management personnel compensation', text: '', rows: [{ label: 'Key management personnel compensation', amount: '1200000', comparative: '960000' }] }] }] },
} as unknown as LocalTaxState

describe('Local clients: the tax computation from the books, the related party note (AFIT, 29 Nov 2026)', () => {
  beforeEach(() => {
    m.save = m.idle()
    m.download.mockReset()
  })

  it('shows the adjustments from the books, each switched off one at a time, with the gratuity paid', async () => {
    render(<MemoryRouter><ComputationStage taskKey="LOC-1" state={state} onNext={() => {}} onQuestionnaire={() => {}} /></MemoryRouter>)
    await userEvent.click(within(screen.getByRole('list', { name: /sections/i })).getByRole('button', { name: /Add Backs/ }))
    const table = screen.getByRole('table', { name: 'Adjustments from the books' })
    expect(table).toHaveTextContent('6030 Depreciation')
    expect(table).toHaveTextContent('(300,000.00 + 130,000.00 - 350,000.00)')
    expect(within(table).getByText('(80,000)')).toBeInTheDocument()  // a deduction
    await userEvent.click(within(table).getByRole('checkbox', { name: 'Use: Depreciation (per the accounts)' }))
    expect(m.save.mutate.mock.calls[0][0]).toEqual({ data: { computation: { auto_off: ['depreciation'] } }, stage: 'computation' })
    await userEvent.type(screen.getByRole('textbox', { name: 'Gratuity paid in the year' }), '95000')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(m.save.mutate.mock.calls[1][0]).toEqual({ data: { computation: { gratuity_paid: '95000' } }, stage: 'computation' })
  })

  it('keeps the capital allowance schedule on its own, downloadable', async () => {
    render(<MemoryRouter><ComputationStage taskKey="LOC-1" state={state} onNext={() => {}} onQuestionnaire={() => {}} /></MemoryRouter>)
    await userEvent.click(within(screen.getByRole('list', { name: /sections/i })).getByRole('button', { name: /Capital Allowances/ }))
    await userEvent.click(screen.getByRole('button', { name: /Schedule \(PDF\)/ }))
    expect(m.download).toHaveBeenCalledWith('LOC-1', 'ca', 'pdf')
  })

  it('shows the related party note in its three parts', () => {
    render(<NotesView taskKey="LOC-1" state={state} />)
    const kmp = screen.getByRole('table', { name: 'Key management personnel compensation' })
    expect(kmp).toHaveTextContent('1,200,000')
    expect(screen.getByText('13.1 Transactions with directors')).toBeInTheDocument()
    expect(screen.getByRole('table', { name: 'Outstanding balances' })).toHaveTextContent('Amounts due to related parties')
  })

  it('adds a footnote under a note, and under the notes only the document shows', async () => {
    const st = { ...state, engagement: { ...engagement, data: { ...engagement.data, note_footnotes: { risk: 'Exposure reviewed quarterly.' } } },
      document_notes: [{ key: 'related', no: 13, title: 'Related party disclosures' }, { key: 'risk', no: 14, title: 'Financial risk management' }] } as unknown as LocalTaxState
    render(<NotesView taskKey="LOC-1" state={st} />)
    await userEvent.click(screen.getByRole('button', { name: 'Add a footnote: Related party disclosures' }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Footnote: Related party disclosures' }), 'Balances confirmed by the directors.')
    await userEvent.click(screen.getByRole('button', { name: /Save footnote/ }))
    expect(m.save.mutate.mock.calls[0][0]).toEqual({ data: { note_footnotes: { risk: 'Exposure reviewed quarterly.', related: 'Balances confirmed by the directors.' } }, stage: 'fs' })
    const also = screen.getByRole('region', { name: 'Also in the financial statements' })
    expect(within(also).getByText('14. Financial risk management')).toBeInTheDocument()
    expect(within(also).getByText('Exposure reviewed quarterly.')).toBeInTheDocument()
    expect(within(also).getByRole('button', { name: 'Edit the footnote: Financial risk management' })).toBeInTheDocument()
  })

  it('takes the advances and repayments in Client Info › Disclosures', async () => {
    render(<MemoryRouter><QuestionnaireStage taskKey="LOC-1" state={state} onNext={() => {}} section="disclosures" /></MemoryRouter>)
    await userEvent.type(screen.getByRole('textbox', { name: 'Funds advanced by directors this year' }), '1850000')
    expect(screen.getByRole('textbox', { name: 'Funds advanced by directors this year' })).toHaveValue('1850000')
    expect(screen.getByRole('textbox', { name: 'Key management personnel compensation last year' })).toBeInTheDocument()
  })
})
