"""The tax computation's standard adjustments, worked out from the books (AFIT, 29 Nov 2026).

Each is found in the profit or loss accounts by its name, and shown in the computation with the accounts it comes
from, so the accountant sees where every figure is from:

- add back depreciation (the accounting charge; capital allowances are deducted instead, from the capital
  allowance schedule);
- add back amortisation;
- add back the provision for doubtful debts (impairment of receivables, expected credit losses): a provision is
  not deductible; a bad debt actually written off is;
- add back the gratuity expense (the provision charged in profit or loss), and deduct the gratuity actually paid
  in the year - from the gratuity note: last year's provision + this year's expense - this year's provision, or
  the amount the accountant enters.

The accountant may switch any of them off (data.computation.auto_off) and give the gratuity paid
(data.computation.gratuity_paid) where the books can't show it.
"""
import re
from decimal import Decimal, InvalidOperation

from . import fs as FS

ZERO = Decimal("0")

AMORT = re.compile(r"amortis|amortiz", re.I)
DEP = re.compile(r"depreciation", re.I)
DOUBTFUL = re.compile(r"doubtful|provision for bad|bad debts? provision|impairment (loss )?(of|on) (trade )?(receivable|debtor)|expected credit loss|\becl\b", re.I)
GRATUITY = re.compile(r"gratuity|retirement benefit|retiring benefit|end of service", re.I)
# the gratuity provision's own account (a liability), not a payment or an expense
LIABILITY = {k for k, v in FS.HEADINGS.items() if v[2] == "liability"}
EXPENSE = FS.EXPENSE_HEADINGS - {"income_tax_expense"}

KINDS = [
    ("depreciation", "Depreciation (per the accounts)", "add", "Capital allowances are deducted instead, per the capital allowance schedule."),
    ("amortisation", "Amortisation (per the accounts)", "add", "Capital allowances on intangible assets, where allowed, are in the schedule."),
    ("doubtful_debts", "Provision for doubtful debts", "add", "A general provision is not deductible; a specific bad debt written off is."),
    ("gratuity_expense", "Gratuity expense (provision)", "add", "Gratuity is deductible when it is paid, not when it is provided for."),
    ("gratuity_paid", "Gratuity paid during the year", "deduct", "From the gratuity note: the provision brought forward plus the expense, less the provision "
                                                                   "carried forward."),
]
LABEL = {k: (label, side, why) for k, label, side, why in KINDS}


def _d(v) -> Decimal:
    try:
        return Decimal(str(v if v not in (None, "") else 0)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return ZERO


def _kind(name: str) -> str | None:
    if AMORT.search(name):
        return "amortisation"
    if DEP.search(name) and not re.search(r"accumulated", name, re.I):
        return "depreciation"
    if DOUBTFUL.search(name):
        return "doubtful_debts"
    if GRATUITY.search(name):
        return "gratuity_expense"
    return None


def standard(lines: list[dict], settings: dict | None) -> dict:
    """{"add_backs": [...], "deductions": [...], "found": [{key, label, side, amount, accounts, why, on}], "flags": [...]}
    from the trial balance lines (adjusted, without the statement edits)."""
    settings = settings or {}
    off = set(settings.get("auto_off") or [])
    by_kind: dict[str, list[dict]] = {}
    for ln in lines:
        if ln.get("edit") or ln.get("heading") not in EXPENSE:
            continue
        kind = _kind(str(ln.get("name") or ""))
        if kind:
            by_kind.setdefault(kind, []).append(ln)
    found, flags = [], []
    for kind in ("depreciation", "amortisation", "doubtful_debts", "gratuity_expense"):
        accts = by_kind.get(kind) or []
        amount = sum((_d(ln.get("amount")) for ln in accts), ZERO)
        if accts and amount:
            found.append(_item(kind, amount, accts, off))
    # the gratuity paid: entered, or from the provision's movement
    expense = sum((_d(ln.get("amount")) for ln in by_kind.get("gratuity_expense") or []), ZERO)
    provision = [ln for ln in lines if not ln.get("edit") and ln.get("heading") in LIABILITY and GRATUITY.search(str(ln.get("name") or ""))]
    entered = settings.get("gratuity_paid")
    if entered not in (None, ""):
        found.append({**_item("gratuity_paid", _d(entered), provision, off), "how": "entered"})
    elif provision:
        cy = -sum((_d(ln.get("amount")) for ln in provision), ZERO)  # a credit balance, shown positive
        if all(ln.get("comparative") is not None for ln in provision):
            py = -sum((_d(ln.get("comparative")) for ln in provision), ZERO)
            paid = py + expense - cy
            if paid < 0:
                flags.append({"severity": "review", "text": f"The gratuity provision rose by more than the year's expense ({-paid:,.2f}): check the "
                                                            "gratuity note, or enter the gratuity paid."})
            elif paid:
                found.append({**_item("gratuity_paid", paid, provision, off), "how": f"{py:,.2f} + {expense:,.2f} - {cy:,.2f}"})
        elif expense:
            flags.append({"severity": "review", "text": "The gratuity paid in the year can't be worked out without last year's provision: enter it "
                                                        "(Tax Computation › Add Backs)."})
    elif expense:
        flags.append({"severity": "review", "text": "A gratuity expense is added back but no gratuity provision account was found: enter the gratuity "
                                                    "paid in the year, if any."})
    on = [f for f in found if f["on"]]
    return {"add_backs": [_line(f) for f in on if f["side"] == "add"], "deductions": [_line(f) for f in on if f["side"] == "deduct"],
            "found": found, "flags": flags}


def _item(kind: str, amount: Decimal, accts: list[dict], off: set) -> dict:
    label, side, why = LABEL[kind]
    return {"key": kind, "label": label, "side": side, "amount": amount, "why": why, "on": kind not in off,
            "accounts": [f"{ln.get('code')} {ln.get('name')}" for ln in accts][:8]}


def _line(f: dict) -> dict:
    return {"id": f"auto_{f['key']}", "label": f["label"], "amount": str(f["amount"]), "note": f["why"], "auto": True,
            "source": "Accounts: " + "; ".join(f["accounts"]) if f["accounts"] else "Entered"}
