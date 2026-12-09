import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { CashFlowStatement } from './Statements'
import type { Statements } from '@/api/localTax'

const cf = (extra: object = {}) => ({
  scope: 'full', equity: null, notes: [], audit_report: null,
  cash_flows: {
    available: true, net_change: '14500', opening_cash: '0', closing_cash: '14500', notes: ['No prior-year balances in the trial balance.'],
    check: { label: 'Opening cash + net change = closing cash', passed: true, difference: '0' },
    sections: [{ key: 'operating', title: 'Cash flows from operating activities', rows: [{ label: 'Profit before tax', amount: '12000', note: '', comparative: '9000' }],
      subtotal: null, after: [], total: { label: 'Net cash from operating activities', amount: '14500', comparative: '11000' } }],
    ...extra,
  },
}) as unknown as Statements

describe('Local clients: the statement of cash flows (AFIT, 9 Dec 2026)', () => {
  it('shows this year only when there are no comparatives', () => {
    render(<CashFlowStatement st={cf()} ye="31 March 2026" />)
    const table = screen.getByRole('table', { name: 'Statement of cash flows' })
    expect(within(table).getByRole('columnheader', { name: '2026 LKR' })).toBeInTheDocument()
    expect(within(table).queryByRole('columnheader', { name: '2025 LKR' })).not.toBeInTheDocument()
    const row = within(table).getByRole('row', { name: /Profit before tax/ })
    expect(within(row).getAllByRole('cell').map((c) => c.textContent)).toEqual(['12,000'])
    expect(screen.getByText('No prior-year balances in the trial balance.')).toBeInTheDocument()
  })

  it('fills last year\'s column once last year\'s statement of cash flows is read', () => {
    render(<CashFlowStatement st={cf({ has_comparative: true, net_change_comparative: '11000' })} ye="31 March 2026" />)
    const row = screen.getByRole('row', { name: /Profit before tax/ })
    expect(within(row).getAllByRole('cell').map((c) => c.textContent)).toEqual(['12,000', '9,000'])
  })
})
