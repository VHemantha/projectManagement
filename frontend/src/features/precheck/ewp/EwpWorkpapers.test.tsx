import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { EwpWorkpapers } from './EwpWorkpapers'
import fixture from './ewp-run.fixture.json'
import type { WpRun } from '@/api/wpAgent'

const m = vi.hoisted(() => ({ save: vi.fn(), review: vi.fn(), download: vi.fn() }))
vi.mock('@/api/wpAgent', async (orig) => ({
  ...(await orig<typeof import('@/api/wpAgent')>()),
  useSaveWorkpaper: () => ({ mutate: m.save, isPending: false, isError: false, data: undefined }),
  useReviewPoint: () => ({ mutate: m.review, isPending: false, isError: false }),
  downloadWorkpaper: m.download,
}))
vi.mock('../DriveSave', () => ({ DriveSave: () => null }))

/** A real run of the WP Agent on the test client's documents (the agent's own test data), cut to six workpapers. */
const run = {
  run_id: 'r1', kind: 'ewp', status: 'complete', finished_at: '2026-12-12T07:00:00Z', requested_by: 'Pat', demo: false, has_workpaper: true,
  options: { setup: { entity: 'TMC Ltd', balance_date: '2026-03-31' } }, progress: [], failure_reason: '', gst: fixture,
} as unknown as WpRun

describe('The electronic workpapers as web views (AFIT, 12 Dec 2026)', () => {
  beforeEach(() => {
    m.save.mockReset()
    m.review.mockReset()
  })

  it('shows a Board of the workpapers by Assets, Liabilities, Income and Expenses, each with its status', () => {
    render(<EwpWorkpapers run={run} jobKey="TMC-1" />)
    const expenses = screen.getByRole('region', { name: 'Expenses' })
    const v5 = within(expenses).getByRole('button', { name: /Accounting fee reconciliation/ })
    expect(v5).toHaveTextContent('Unreconciled') // 3,847.62 against the ledger's 3,913.61
    expect(within(screen.getByRole('region', { name: 'Liabilities' })).getByRole('button', { name: /Accounts payable/ })).toHaveTextContent('Reconciled')
    expect(screen.getByRole('region', { name: 'Summary' })).toBeInTheDocument()
  })

  it('opens a workpaper laid out as its sheet, and its variance follows what is typed', async () => {
    render(<EwpWorkpapers run={run} jobKey="TMC-1" />)
    await userEvent.click(screen.getByRole('button', { name: /Accounting fee reconciliation/ }))
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('Accounting fee reconciliation V5')
    const summary = screen.getByRole('region', { name: 'Reconciliation summary: Accounting fees' })
    expect(summary).toHaveTextContent('3,847.62')
    expect(summary).toHaveTextContent('3,913.61')
    expect(summary).toHaveTextContent('(65.99)')
    // a fee billed after balance date, entered in the template's own line: the variance closes
    const after = screen.getByRole('textbox', { name: /Add fees billed after our balance date/ })
    await userEvent.type(after, '75.89')
    expect(summary).toHaveTextContent('3,913.61Balance per GL3,913.61Variance0.00')
    expect(screen.getByRole('heading', { level: 2 }).parentElement).toHaveTextContent('Reconciled')
    await userEvent.click(screen.getByRole('button', { name: 'Save 1 change' }))
    expect(m.save.mock.calls[0][0]).toEqual([{ id: expect.any(String), value: '75.89' }])
    expect(screen.getByRole('button', { name: /Download workbook/ })).toBeDisabled() // save first
  })

  it('adds a line in an empty row of a table, worked out with its GST', async () => {
    render(<EwpWorkpapers run={run} jobKey="TMC-1" />)
    await userEvent.click(screen.getByRole('button', { name: /Accounts payable/ }))
    const table = screen.getByRole('table', { name: 'Accounts payable with GST' })
    const rows = within(table).getAllByRole('row')
    expect(rows[1]).toHaveTextContent("Posted into the client's general ledger")
    await userEvent.type(within(table).getByRole('textbox', { name: /Gross row 27/ }), '1150')
    expect(within(table).getAllByRole('row')[2]).toHaveTextContent('150.00') // GST at 3/23
    expect(within(table).getAllByRole('row')[2]).toHaveTextContent('1,000.00')
    await userEvent.click(within(table.parentElement!).getByRole('button', { name: /Add line/ }))
    expect(within(table).getByRole('textbox', { name: /Gross row 29/ })).toBeInTheDocument()
  })

  it('lists what supports a workpaper and lets a reviewer clear its review points', async () => {
    render(<EwpWorkpapers run={run} jobKey="TMC-1" />)
    await userEvent.click(screen.getByRole('button', { name: /Accounting fee reconciliation/ }))
    const side = screen.getByRole('complementary', { name: 'Supporting and review points' })
    expect(within(side).getByText(/V5 - Accountancy Fee Statement/)).toBeInTheDocument()
    await userEvent.click(within(side).getByRole('tab', { name: /Review points/ }))
    await userEvent.click(within(side).getAllByRole('button', { name: /Clear/ })[0])
    expect(m.review.mock.calls[0][0]).toMatchObject({ cleared: true })
  })

  it('moves between workpapers and back to the Board', async () => {
    render(<EwpWorkpapers run={run} jobKey="TMC-1" />)
    await userEvent.click(screen.getByRole('button', { name: /Review summary/ }))
    expect(screen.getByRole('table', { name: 'B1 review summary' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Next workpaper' }))
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('Bank reconciliation')
    await userEvent.click(screen.getByRole('button', { name: /All workpapers/ }))
    expect(screen.getByRole('region', { name: 'Expenses' })).toBeInTheDocument()
  })
})
