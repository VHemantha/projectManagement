"""The electronic workpapers as web views (AFIT, 12 Dec 2026): after the WP Agent has read the documents and filled
the workbook, each workpaper is shown on screen laid out as its sheet in the firm's template - its sections, its tables
(with their empty rows, so a person can add a line), its totals, and its "Balance per workpaper / Balance per GL /
Variance" - and the person corrects or adds figures there. What they enter goes into the same input cells of the
workbook (apply_edits): the Excel file keeps the template's format, formulas and macros exactly.

The figures the sheet works out (totals, GST at 3/23, variances) are given as small formulas in the template's own
terms (cell references on the sheet, B1!G46 for a ledger balance), which the screen evaluates as the person types.
Where the template's formula looks something up in another sheet the agent doesn't prepare (L1's GST returns, T1's
accruals), the view uses what the agent knows, and says so.

build(result) -> {"views": [...], "slots": [...]}: the views, and the empty input cells they show (as fields the
person can fill; never a formula cell of the template)."""
from __future__ import annotations

from . import catalogue as C
from .procedures import _id

GROUPS = ["Summary", "Assets", "Liabilities", "Equity", "Income", "Expenses", "Journals"]


class _View:
    """One workpaper's view under construction."""

    def __init__(self, key: str, wp: str, sheet: str, title: str, group: str):
        self.v = {"key": key, "wp": wp, "sheet": sheet, "title": title, "group": group, "blocks": [], "formulas": {}, "recons": [],
                  "accounts": [], "documents": [], "review": [], "notes": []}
        self.inputs: list[tuple[str, str, str, str]] = []  # (sheet, cell, label, kind)

    # --- blocks -------------------------------------------------------------------------------------------------
    def section(self, title: str) -> None:
        self.v["blocks"].append({"type": "section", "title": title})

    def note(self, text: str) -> None:
        self.v["blocks"].append({"type": "note", "text": text})

    def lines(self, rows: list[tuple], title: str = "") -> None:
        """rows: (label, cell, kind[, "input"|"formula"|"total"]) - a formula cell's formula is set with f()."""
        out = []
        for row in rows:
            label, cell, kind = row[:3]
            role = row[3] if len(row) > 3 else ("formula" if cell in self.v["formulas"] else "input")
            out.append({"label": label, "cell": cell, "kind": kind, "total": role == "total"})
            if role == "input":
                self.inputs.append((self.v["sheet"], cell, label, kind))
        self.v["blocks"].append({"type": "lines", "title": title, "rows": out})

    def table(self, title: str, columns: list[tuple], rows: list[int], totals: tuple | None = None, fixed: dict[int, str] | None = None) -> None:
        """columns: (col, header, kind, "input"|"formula"); rows: the sheet rows; totals: (label, {col: cell});
        fixed: {row: label} rows whose first column is the template's own text (not an input)."""
        fixed = fixed or {}
        cols = [{"col": c, "header": h, "kind": k, "input": role == "input"} for c, h, k, role in columns]
        for r in rows:
            for c, h, k, role in columns:
                if role == "input" and not (r in fixed and c == columns[0][0]):
                    self.inputs.append((self.v["sheet"], f"{c}{r}", f"{title} row {r} - {h}", k))
        block = {"type": "table", "title": title, "columns": cols, "rows": [{"r": r, "label": fixed.get(r, "")} for r in rows]}
        if totals:
            block["totals"] = {"label": totals[0], "cells": totals[1]}
        self.v["blocks"].append(block)

    def f(self, cell: str, expr: str) -> None:
        self.v["formulas"][cell] = expr

    def recon(self, label: str, workpaper: str, gl: str | None, gl_label: str = "Balance per GL") -> None:
        self.v["recons"].append({"label": label, "workpaper": workpaper, "gl": gl, "gl_label": gl_label})


# --- the workpapers ---------------------------------------------------------------------------------------------
def _bank(k: int, sheet: str, result: dict) -> _View:
    row = C.B1_BANK_ROWS[k - 1]
    w = _View(sheet, "F1.1", sheet, "Bank reconciliation", "Assets")
    pay0, pay1 = C.F11_PAYMENTS
    rec0, rec1 = C.F11_RECEIPTS
    w.f(f"I{pay1 + 2}", f"SUM(I{pay0}:I{pay1})")
    w.f(f"I{rec1 + 2}", f"SUM(I{rec0}:I{rec1})")
    w.f("I14", f"I{rec1 + 2}")
    w.f("I16", f"-I{pay1 + 2}")
    w.f("I18", "SUM(I12:I16)")
    w.section("Bank account details")
    w.lines([("Bank account", "D10", "text"), ("Bank statement date", "H12", "date"), ("Closing balance per bank statement", "I12", "money"),
             ("Plus unprocessed receipts / transfers", "I14", "money"), ("Less unprocessed payments / transfers", "I16", "money"),
             ("Balance per workpaper", "I18", "money", "total")])
    cols = [("B", "Date", "date", "input"), ("C", "Ref #", "text", "input"), ("D", "Description", "text", "input"), ("I", "Gross", "money", "input")]
    w.table("Unprocessed payments / transfers", cols, list(range(pay0, pay1 + 1)), ("Totals", {"I": f"I{pay1 + 2}"}))
    w.table("Unprocessed receipts / transfers", cols, list(range(rec0, rec1 + 1)), ("Totals", {"I": f"I{rec1 + 2}"}))
    w.recon("Bank reconciliation", "I18", f"B1!G{row}")
    w.v["accounts_from"] = {"sheet": "B1", "code": f"C{row}", "name": f"D{row}", "balance": f"G{row}"}
    return w


def _m1(gst: bool) -> _View:
    w = _View("M1", "M1", "M1", "Accounts payable", "Liabilities")
    no0, no1 = C.M1_NO_GST
    g0, g1 = C.M1_GST
    for r in range(26, g1 + 1):
        w.f(f"J{r}", f"IF(gst=1,ROUND(I{r}*3/23,2),0)")
        w.f(f"K{r}", f"I{r}-J{r}")
    for r in range(12, no1 + 1):
        w.f(f"K{r}", f"I{r}")
    w.f("I21", f"SUM(I12:I{no1})")
    w.f("K21", f"SUM(K12:K{no1})")
    w.f("I53", f"SUM(I26:I{g1})")
    w.f("J53", f"SUM(J26:J{g1})")
    w.f("K53", f"SUM(K26:K{g1})")
    w.f("I57", "I53+I21")
    w.f("K57", "K53+K21")
    w.f("K59", "-I57")
    cols = [("B", "Description", "text", "input"), ("F", "Ref", "text", "input"), ("I", "Gross", "money", "input"), ("J", "GST", "money", "formula"),
            ("K", "Net", "money", "formula")]
    posted = "Posted into the client's general ledger"
    if gst:
        w.table("Accounts payable with GST", cols, list(range(26, g1 + 1)), ("Sub-total", {"I": "I53", "J": "J53", "K": "K53"}), {26: posted})
        w.table("Accounts payable with no GST", [c for c in cols if c[0] != "J"], list(range(12, no1 + 1)), ("Sub-total", {"I": "I21", "K": "K21"}),
                {12: posted})
    else:
        w.table("Accounts payable", [c for c in cols if c[0] != "J"], list(range(12, no1 + 1)), ("Sub-total", {"I": "I21", "K": "K21"}), {12: posted})
    w.lines([("Total accounts payable", "I57", "money", "total")])
    w.recon("Accounts payable", "K59", "B1!G46")
    w.v["account_groups"] = ["payables"]
    return w


def _t2() -> _View:
    w = _View("T2", "T2", "T2", "Investment income", "Income")
    i0, i1 = C.T2_INTEREST
    d0, d1 = C.T2_DIVIDENDS
    for r in range(i0, i1 + 1):
        w.f(f"J{r}", f"G{r}-H{r}")
    for r in range(d0, d1 + 1):
        w.f(f"M{r}", f"G{r}-H{r}-I{r}")
    w.f("G58", f"SUM(G{i0}:G{i1})")
    w.f("H58", f"SUM(H{i0}:H{i1})")
    w.f("J58", f"SUM(J{i0}:J{i1})")
    w.f("M60", "-G58")
    for col in "GHIM":
        w.f(f"{col}79", f"SUM({col}{d0}:{col}{d1})")
    w.f("M81", "-G79")
    w.section("NZ interest received")
    w.table("Interest", [("B", "Date", "date", "input"), ("C", "Name of payer", "text", "input"), ("G", "Gross interest", "money", "input"),
                         ("H", "RWT", "money", "input"), ("J", "Net interest", "money", "formula")],
            list(range(i0, i1 + 1)), ("Totals", {"G": "G58", "H": "H58", "J": "J58"}))
    w.recon("NZ interest received", "M60", "B1!G161")
    w.section("NZ dividends received")
    w.table("Dividends", [("B", "Date received", "date", "input"), ("C", "Name of company", "text", "input"), ("G", "Gross dividend", "money", "input"),
                          ("H", "RWT / DWT", "money", "input"), ("I", "Imputation credits", "money", "input"), ("M", "Net dividend", "money", "formula")],
            list(range(d0, d1 + 1)), ("Totals", {"G": "G79", "H": "H79", "I": "I79", "M": "M79"}))
    w.recon("NZ dividends received", "M81", "B1!G162")
    w.v["notes"].append("Dividends are compared gross (as the template does when the accounts show them gross); interest receivable and last "
                        "year's accrual (from T1) aren't prepared by the agent.")
    w.v["account_groups"] = ["interest_income", "dividend_income"]
    return w


def _q1() -> _View:
    w = _View("Q1", "Q1", "Q1", "Taxation due", "Liabilities")
    w.f("I16", "T2!H58+T2!H79")
    w.f("I17", "T2!I79")
    w.f("I20", "0")  # overseas tax credits: the template takes them from T2's overseas section, which the agent doesn't prepare
    w.f("I23", "SUM(I16:I18)-I19+I20")
    w.f("I25", "I9+I13-I23")
    w.f("I45", "SUM(I29:I42)-I43")
    w.f("I47", "I25-I45")
    w.f("I48", "0")
    w.f("I50", "I25-I45+I48")
    w.f("I57", "SUM(I53:I55)")
    w.f("I59", "I47+I48+I57")
    w.f("I67", "SUM(I62:I65)")
    w.f("I69", 'IF(I11="N",I9,0)')
    w.f("I70", 'IF(I11="N",I17-I19,0)')
    w.f("I72", "I59-I67-I69+I70")
    w.f("I74", "-I72")
    w.section("Current year")
    w.lines([("Tax payable on current year taxable profit", "I9", "money"), ("Have you posted the tax journal to the general ledger? (Y/N)", "I11", "text"),
             ("Tax on beneficiary income", "I13", "money"), ("Less resident withholding tax paid (from T2)", "I16", "money"),
             ("Less imputation credits on dividends received (from T2)", "I17", "money"), ("Imputation credits attached to PIE & FIF", "I18", "money"),
             ("Imputation credits converted to losses or excess", "I19", "money"), ("Overseas tax credits", "I20", "money"),
             ("Total credits", "I23", "money", "total"), ("RIT (overpayment) for the current year per tax return", "I25", "money", "total")])
    w.section("Provisional tax payments")
    w.lines([("First instalment paid to IR", "I29", "money"), ("Second instalment paid to IR", "I30", "money"), ("Third instalment paid to IR", "I31", "money")])
    w.table("Other payments made", [("B", "Date", "date", "input"), ("C", "Description", "text", "input"), ("I", "Amount", "money", "input")],
            list(range(C.Q1_OTHER_PAYMENTS[0], C.Q1_OTHER_PAYMENTS[1] + 1)))
    w.lines([("Payment made to tax pooling intermediary", "I37", "money"), ("Payment made to tax pooling intermediary", "I38", "money"),
             ("Payment made to tax pooling intermediary", "I39", "money"), ("Voluntary payments", "I41", "money"),
             ("Tax transferred from other taxpayer", "I42", "money"), ("Tax transferred to other taxpayer", "I43", "money"),
             ("Total provisional tax payments", "I45", "money", "total"), ("Terminal tax due (refund) per tax return", "I47", "money", "total"),
             ("Current year tax provision", "I50", "money", "total")])
    w.table("Prior years' terminal tax and arrears not yet paid", [("B", "Description", "text", "input"), ("I", "Amount", "money", "input")],
            list(range(C.Q1_PRIOR_ARREARS[0], C.Q1_PRIOR_ARREARS[1] + 1)), ("Total prior year terminal tax and arrears", {"I": "I57"}))
    w.table("Less refunds not received", [("B", "Description", "text", "input"), ("I", "Amount", "money", "input")],
            list(range(C.Q1_REFUNDS[0], C.Q1_REFUNDS[1] + 1)), ("Total refunds due", {"I": "I67"}))
    w.lines([("Terminal tax due + prior years' terminal tax and arrears", "I59", "money", "total"),
             ("Less tax payable on current year taxable profit if not posted", "I69", "money"),
             ("Add back imputation credits not posted to the general ledger", "I70", "money"),
             ("Taxation liability (asset) per statement of financial position", "I72", "money", "total")])
    w.recon("Taxation due", "I74", "B1!G31+B1!G48")
    w.v["notes"].append("Provisional tax paid after balance date isn't added back here (the template works it out from the payment dates).")
    w.v["account_groups"] = ["tax"]
    return w


def _q3a() -> _View:
    w = _View("Q3a", "Q3a", "Q3a", "Imputation credit account", "Equity")
    w.f("H15", "Q1!I45")
    w.f("H16", "0")
    w.f("I33", "-SUM(H15:H31)")
    w.f("H35", "T2!H58")
    w.f("H36", "T2!H79")
    w.f("H37", "T2!I79")
    for r in (35, 36, 37, 40, 41):
        w.f(f"I{r}", f"-H{r}")
    for r in (44, 45, 46, 47, 50, 51, 54, 55, 56):
        w.f(f"I{r}", f"H{r}")
    w.f("I58", "SUM(I33:I56)-I10")
    w.f("I59", "-I58")
    w.lines([("Opening ICA balance (credit +)", "I10", "money")])
    w.section("Taxation payments")
    w.lines([("Provisional tax payments (from Q1)", "H15", "money"), ("Less payments made outside the imputation year", "H16", "money")])
    cols = [("C", "Date", "date", "input"), ("D", "Description", "text", "input"), ("H", "Amount", "money", "input")]
    w.table("Add payments made for prior year not already recorded", cols, [19, 20, 21])
    w.table("Terminal tax payments", cols, list(range(C.Q3A_TERMINAL[0], C.Q3A_TERMINAL[1] + 1)))
    w.lines([("Use of money interest applied as tax payments", "H30", "money"), ("Amounts paid as penalties and UOMI", "H31", "money"),
             ("Total taxation payments", "I33", "money", "total")])
    w.section("Credits received")
    w.lines([("RWT attached to interest (from T2)", "H35", "money"), ("RWT attached to dividends received (from T2)", "H36", "money"),
             ("Imputation credits (from T2)", "H37", "money")])
    w.table("Other credits", cols, [40, 41])
    w.section("Debits")
    w.table("Income tax refunds", cols, list(range(C.Q3A_REFUNDS[0], C.Q3A_REFUNDS[1] + 1)) + [47])
    w.table("Imputation credits attached to dividends paid", cols, list(range(C.Q3A_DIVIDENDS[0], C.Q3A_DIVIDENDS[1] + 1)))
    w.table("Other debits (e.g. credits forfeited, small balances)", cols, [54, 55, 56])
    w.lines([("Closing ICA balance (credit +)", "I59", "money", "total")])
    w.note("Enter all amounts as positive figures: the template shows the direction itself.")
    return w


def _s2() -> _View:
    w = _View("S2", "S2", "S2", "Income reconciliation", "Income")
    w.f("G29", "0")
    w.f("H34", "G29+G31-G32")
    w.f("G36", "IF(gst=1,(G31*3/23)-(G32*3/23),0)")
    w.f("H38", "H34-G36")
    w.f("H44", "H38-G40-G41-G42")
    w.f("H48", "H44-H46")
    w.lines([("Income per the GST returns (from L1)", "G29", "money"), ("Closing accounts receivable", "G31", "money"),
             ("Less: opening accounts receivable", "G32", "money"), ("Gross sales", "H34", "money", "total"),
             ("Less: GST on the receivables movement", "G36", "money"), ("Net sales", "H38", "money", "total"),
             ("Less: net asset sales per ledger", "G40", "money"), ("Expense reimbursements", "G41", "money"),
             ("Adjustments per GST reconciliation", "G42", "money"), ("Total income", "H44", "money", "total"),
             ("Net income per ledger", "H46", "money"), ("Discrepancy", "H48", "money", "total")])
    w.v["notes"].append("The GST returns' income comes from L1, which the WP Agent's GST reconciliation prepares: until L1 is filled in the workbook, "
                        "the discrepancy here isn't meaningful (Excel completes it when L1 is there).")
    w.v["account_groups"] = ["receivables", "sales"]
    return w


def _v1(gst: bool, result: dict) -> _View:
    w = _View("V1", "V1", "V1", "Expenses", "Expenses")
    used = {f["cell"] for f in result.get("fields") or [] if f.get("sheet") == "V1"}
    groups = []
    for group, (title, first, last, dcol, acol, basis) in C.V1_SECTIONS.items():
        rows = list(range(first, last + 1))
        if not any(f"{c}{r}" in used for r in rows for c in ("B", dcol, acol)):
            continue
        groups.append(group)
        total = f"{acol}{last + 2}"
        w.f(total, f"SUM({acol}{first}:{acol}{last})")
        if basis == "gross":
            for r in rows:
                w.f(f"O{r}", f"IF(gst=1,ROUND({acol}{r}/23*20,2),{acol}{r})")
            w.f(f"O{last + 2}", f"SUM(O{first}:O{last})")
            wp_cell = f"O{last + 2}"
            cols = [("B", "Code", "text", "input"), (dcol, "Description", "text", "input"), (acol, "Gross amount", "money", "input"),
                    ("O", "This year (excl GST)", "money", "formula")]
            totals = {acol: total, "O": wp_cell}
        else:
            wp_cell = total
            cols = [("B", "Code", "text", "input"), (dcol, "Description", "text", "input"), (acol, "This year (excl GST)", "money", "input")]
            totals = {acol: total}
        w.section(title)
        w.table(title, cols, rows, (f"Total {title.lower()}", totals))
        w.recon(title, wp_cell, f"B1!G{C.B1[group]}")
    if any(f["cell"] in (C.V1_ENTERTAINMENT[0], C.V1_ENTERTAINMENT[1]) for f in result.get("fields") or [] if f.get("sheet") == "V1"):
        n, p = C.V1_ENTERTAINMENT
        w.f("N41", "N39-N40")
        w.f("N42", f'ROUND(IF(OR(gst=0,{p}="No"),N41/2,(N41-(N41*3/23))/2),2)')
        w.f("N44", "IF(gst=1,ROUND(N42*0.15,2),0)")
        w.f("N43", "N42+N44")
        w.f("N46", f'N42+IF({p}="No",N40,(N40-(N40*3/23)))')
        w.f("N48", "ROUND(N46+N47,2)")
        w.section("Entertainment")
        w.lines([("Total entertainment per GL requiring adjustment", n, "money"), ("GST inclusive? (Yes/No)", p, "text"),
                 ("Less fully deductible", "N40", "money"), ("Total", "N41", "money", "total"), ("Deductible portion (50%)", "N42", "money"),
                 ("GST adjustment", "N44", "money"), ("Non-deductible portion including GST adjustment", "N43", "money"),
                 ("Total (excluding GST per GL) adjusted by client", "N47", "money"), ("Total (excluding GST per GL)", "N48", "money", "total")])
        w.recon("Entertainment (deductible)", "N48", f"B1!G{C.B1['entertainment']}")
        groups.append("entertainment")
    if not groups:
        w.note("No expense accounts were taken to V1.")
    w.v["account_groups"] = groups
    return w


def _v2() -> _View:
    w = _View("V2", "V2", "V2", "Use of home as office", "Expenses")
    w.f("H15", "IF(H13=0,0,H14/H13)")
    m1 = list(range(21, 32))
    m1b = list(range(35, 39))
    for r in m1 + m1b + [49, 50, 52]:
        if r != 27:
            w.f(f"E{r}", "H15")
        w.f(f"H{r}", f"ROUND(G{r}*E{r},2)")
    w.f("E44", "H14")
    w.f("H44", "ROUND(G44*E44,2)")
    w.f("H32", "SUM(H21:H31)")
    w.f("H39", "SUM(H35:H38)")
    w.f("H45", "H44")
    w.f("H53", "SUM(H49:H52)")
    w.f("H55", "H32+H39")
    w.f("H56", "H45+H53")
    w.f("H58", 'IF(LEFT(G16,8)="Method 2",H56,H55)')
    w.f("H60", 'IF(OR(gst=0,D60="n"),0,IF(LEFT(G16,8)="Method 2",ROUND((H44+H52)*3/23,2),ROUND(H32*3/23,2)))')
    w.f("H62", "H58-H60")
    w.section("Property information")
    w.lines([("Address of property", "E11", "text"), ("Area of house (m²)", "H13", "number"), ("Area used for business purpose (m²)", "H14", "number"),
             ("Percentage to claim", "H15", "percent"), ("Method to calculate claim (Method 1 - Percentage based / Method 2 - IRD square metre rate)",
                                                        "G16", "text")])
    cols = [("B", "Expense", "text", "input"), ("E", "% to claim", "percent", "formula"), ("G", "Gross amount", "money", "input"),
            ("H", "Amount to claim", "money", "formula")]
    fixed1 = {21: "Power & gas", 22: "Insurance - building", 23: "Insurance - contents", 24: "Repairs & maintenance", 25: "Rates", 26: "Water rates",
              27: "Telephone rental"}
    w.section("Method 1 - Percentage based")
    w.table("Expenses with GST", cols, m1, ("Total", {"H": "H32"}), fixed1)
    w.table("Expenses without GST", cols, m1b, ("Total", {"H": "H39"}), {35: "Mortgage interest", 36: "Rent"})
    w.section("Method 2 - IRD square metre rate")
    w.lines([("Area (m²)", "E44", "number"), ("IRD square metre rate", "G44", "money"), ("Utilities to claim", "H44", "money", "total")])
    w.table("Premise costs", cols, [49, 50, 52], ("Total", {"H": "H53"}), {49: "Mortgage interest (no GST)", 50: "Rent (no GST)", 52: "Rates (with GST)"})
    w.lines([("Method 1 total", "H55", "money", "total"), ("Method 2 total", "H56", "money", "total"), ("Selected method total", "H58", "money", "total"),
             ("GST (y/n)", "D60", "text"), ("GST", "H60", "money"), ("Total to be claimed", "H62", "money", "total")])
    w.recon("Use of home as office", "H62", f"B1!G{C.B1['home_office']}")
    w.v["account_groups"] = ["home_office"]
    return w


def _v5() -> _View:
    w = _View("V5", "V5", "V5", "Accounting fee reconciliation", "Expenses")
    w.f("E9", f"B1!G{C.B1['accounting_fees']}")
    w.f("D15", "D12+D13-D14")
    w.f("D16", "IF(gst=1,D15*3/23,0)")
    w.f("D17", "D15-D16")
    w.f("D25", "SUM(D20:D23)")
    w.f("E27", "D17+D25")
    w.lines([("Accounting fee as per financial statements", "E9", "money"), ("Annual accounting fees as per our debtors system", "D12", "money"),
             ("Add fees billed after our balance date but before the client's", "D13", "money"),
             ("Deduct fees billed after the client's balance date but before ours", "D14", "money"), ("Sub total", "D15", "money", "total"),
             ("Less GST", "D16", "money"), ("Net fees charged", "D17", "money", "total")])
    w.table("Other adjustments to be made (e.g. accounting software)", [("B", "Description", "text", "input"), ("D", "Amount", "money", "input")],
            [20, 21, 22, 23], ("Total other adjustments made", {"D": "D25"}))
    w.lines([("Total accounting fees based on our debtors software", "E27", "money", "total")])
    w.recon("Accounting fees", "E27", f"B1!G{C.B1['accounting_fees']}")
    w.v["account_groups"] = ["accounting_fees"]
    return w


def _d1() -> _View:
    w = _View("D1", "D1", "D1", "Journals", "Journals")
    r0, r1 = C.D1_ROWS
    w.f("J30", f"SUM(J{r0}:J{r1})")
    w.f("K30", f"SUM(K{r0}:K{r1})")
    w.f("J32", "ABS(J30-K30)")
    w.table("Proposed journals (not posted)", [("B", "Date", "date", "input"), ("C", "Account", "text", "input"), ("H", "Code", "text", "input"),
                                               ("J", "Debit", "money", "input"), ("K", "Credit", "money", "input"), ("L", "Narration", "text", "input")],
            list(range(r0, r1 + 1)), ("Balance", {"J": "J30", "K": "K30"}))
    w.lines([("Debits less credits (must be nil)", "J32", "money", "total")])
    w.note("These are the agent's proposals: nothing is posted to the client's ledger - the accountant decides.")
    return w


def _b1() -> _View:
    w = _View("B1", "B1", "B1", "Review summary", "Summary")
    w.v["blocks"].append({"type": "b1"})
    return w


def _year(value) -> int | None:
    text = str(value or "")
    return int(text[:4]) if text[:4].isdigit() else None


def _locked_text(sheet: str, cell: str, year: int | None) -> str:
    """The text the template writes into a cell of its own (Q3a's row descriptions, from the balance date)."""
    if sheet != "Q3a" or year is None:
        return ""
    return {"D19": f"3rd Provisional tax payment {year - 1} tax year", "D20": f"Other Voluntary Provisional tax payments {year - 1} tax year",
            "D24": f"Terminal tax payment {year - 1} tax year", "D25": f"Other Voluntary Terminal tax payments {year - 1} tax year",
            "D26": f"Terminal tax payment {year - 2} tax year", "D44": f"Terminal tax refund {year - 1} tax year"}.get(cell, "")


def build(result: dict, template: bytes | None = None) -> dict:
    """The views of a finished run, and the empty input cells they show (slots)."""
    from .run import protected, template_bytes

    template = template or template_bytes()
    selected = result.get("selected") or [w["key"] for w in result.get("workpapers") or []]
    settings = result.get("settings") or {}
    gst = (settings.get("GST") or "We do GST") != "N/A"
    views: list[_View] = []
    if "B1" in selected:
        views.append(_b1())
    if "F1.1" in selected:
        for k, sheet in enumerate(result.get("bank_sheets") or ["F1.1"], start=1):
            views.append(_bank(k, sheet, result))
    builders = {"M1": lambda: _m1(gst), "Q1": _q1, "Q3a": _q3a, "S2": _s2, "T2": _t2, "V1": lambda: _v1(gst, result), "V2": _v2, "V5": _v5, "D1": _d1}
    for key in ("M1", "Q1", "Q3a", "S2", "T2", "V1", "V2", "V5", "D1"):
        if key in selected:
            views.append(builders[key]())

    year = _year(settings.get("Balance date"))
    fields = {(f["sheet"], f["cell"]) for f in result.get("fields") or []}
    sheets = {s for v in views for s, _, _, _ in v.inputs}
    formula = protected(template, sheets) if sheets else {}
    slots, seen = [], set()
    for v in views:
        for sheet, cell, label, kind in v.inputs:
            key = (sheet, cell)
            if cell in formula.get(sheet, set()) and key not in fields:
                # the template works this cell out itself (a description from the balance date): shown, never entered
                v.v.setdefault("locked", {})[cell] = _locked_text(sheet, cell, year)
                continue
            if key in fields or key in seen:
                continue
            seen.add(key)
            slots.append({"id": _id(sheet, cell), "wp": v.v["wp"], "sheet": sheet, "cell": cell, "label": label, "value": None, "agent_value": None,
                          "kind": kind, "source": "", "how": "person", "status": "empty", "note": "", "editable": True})

    by_wp: dict[str, list[dict]] = {}
    for d in result.get("inventory") or []:
        if d.get("wp"):
            by_wp.setdefault(d["wp"], []).append({"name": d.get("name", ""), "path": d.get("path", ""), "kind": d.get("kind", ""),
                                                   "status": d.get("status", ""), "note": d.get("note", "")})
    accounts = result.get("ledger_accounts") or []
    for v in views:
        wp = v.v["wp"]
        v.v["documents"] = by_wp.get(wp, []) + (by_wp.get("B1", []) if wp == "B1" else [])
        v.v["review"] = [x["id"] for x in result.get("exceptions") or [] if x.get("wp") == wp]
        groups = v.v.pop("account_groups", None)
        if groups:
            v.v["accounts"] = [a for a in accounts if a.get("group") in groups or (a.get("group") in ("gst", "tax") and "tax" in groups)]
        elif wp == "B1":
            v.v["accounts"] = accounts
    return {"views": [v.v for v in views], "slots": slots, "tolerance": str(settings.get("Tolerance") or "1")}


__all__ = ["build", "GROUPS"]
