"""The related party note (AFIT, 29 Nov 2026), in the simple format the firm recommends for a private company:

  x.1 Transactions with directors - the funds the directors advanced and what was repaid to them;
  x.2 Outstanding balances - amounts due to (or from) related parties, unsecured, interest-free, repayable on demand;
  x.3 Key management personnel compensation.

No movement schedule and no director-by-director breakdown. The balances and the compensation come from the trial
balance; the advances and repayments are entered in Client Info › Disclosures (data.related_party) - without them
this year's are taken from the balance's movement (net), and the note says the figures are net.
"""
import re
from decimal import Decimal, InvalidOperation

from . import fs as FS

ZERO = Decimal("0")
PARTY = re.compile(r"director|shareholder|related part|partner|proprietor|owner", re.I)
KMP = re.compile(r"director|key management", re.I)
ASSETS = {k for k, v in FS.HEADINGS.items() if v[2] == "asset"}
LIABILITIES = {k for k, v in FS.HEADINGS.items() if v[2] == "liability"}
WORDS = {
    "company": {"people": "directors", "entity": "the Company"},
    "partnership": {"people": "partners", "entity": "the Partnership"},
    "individual": {"people": "proprietor", "entity": "the business"},
}


def _d(v) -> Decimal | None:
    if v in (None, ""):
        return None
    try:
        return Decimal(str(v)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def _sum(lines, which: str, sign: int) -> Decimal | None:
    vals = [_d(ln.get(which)) for ln in lines]
    if which == "comparative" and lines and all(v is None for v in vals):
        return None
    return sign * sum((v or ZERO for v in vals), ZERO)


def note(lines: list[dict], data: dict, entity: str, has_comp: bool) -> dict | None:
    """The note's sub-sections: [{title, text, rows: [{label, amount, comparative}]}], or None when there is nothing
    to disclose (then the standard nil wording stands)."""
    w = WORDS.get(entity, WORDS["company"])
    tb = [ln for ln in lines if not ln.get("edit")]
    due_to = [ln for ln in tb if ln.get("heading") == "shareholder_current_account"
              or (ln.get("heading") in LIABILITIES and PARTY.search(str(ln.get("name") or "")))]
    due_from = [ln for ln in tb if ln.get("heading") in ASSETS and PARTY.search(str(ln.get("name") or "")) and ln.get("heading") != "cash"]
    kmp = [ln for ln in tb if ln.get("heading") in FS.EXPENSE_HEADINGS and KMP.search(str(ln.get("name") or ""))]
    entered = data.get("related_party") or {}

    to_cy, to_py = _sum(due_to, "amount", -1), (_sum(due_to, "comparative", -1) if has_comp else None)
    from_cy, from_py = _sum(due_from, "amount", 1), (_sum(due_from, "comparative", 1) if has_comp else None)
    kmp_cy = _d(entered.get("kmp")) if entered.get("kmp") not in (None, "") else (_sum(kmp, "amount", 1) if kmp else None)
    kmp_py = _d(entered.get("kmp_py")) if entered.get("kmp_py") not in (None, "") else (_sum(kmp, "comparative", 1) if kmp and has_comp else None)

    advanced, repaid = _d(entered.get("advanced")), _d(entered.get("repaid"))
    net = False
    if advanced is None and repaid is None and due_to and to_py is not None:
        movement = (to_cy or ZERO) - to_py
        advanced, repaid = (movement, ZERO) if movement >= 0 else (ZERO, -movement)
        net = True
    advanced_py, repaid_py = _d(entered.get("advanced_py")), _d(entered.get("repaid_py"))

    sections = []
    if any(x for x in (advanced, repaid, advanced_py, repaid_py)):
        text = (f"During the year, the {w['people']} provided financial assistance to {w['entity']} to meet its operational and working "
                "capital requirements.")
        if net:
            text += " The amounts are the net movement on the balance for the year."
        sections.append({"key": "transactions", "title": f"Transactions with {w['people']}", "text": text, "rows": [
            {"label": f"Funds advanced by {w['people']}", "amount": advanced, "comparative": advanced_py},
            {"label": f"Repayments to {w['people']}", "amount": repaid, "comparative": repaid_py}]})
    rows = []
    if due_to and (to_cy or to_py):
        rows.append({"label": "Amounts due to related parties", "amount": to_cy, "comparative": to_py})
    if due_from and (from_cy or from_py):
        rows.append({"label": "Amounts due from related parties", "amount": from_cy, "comparative": from_py})
    if rows:
        side = "due to" if rows[0]["label"].endswith("to related parties") else "due from"
        sections.append({"key": "balances", "title": "Outstanding balances", "rows": rows,
                         "text": f"The amounts {side} related parties are unsecured, interest-free and repayable on demand. Settlement is expected to be "
                                 "made in cash. No guarantees have been given or received in respect of these balances."})
    if kmp_cy or kmp_py:
        sections.append({"key": "kmp", "title": "Key management personnel compensation", "text": "", "rows": [
            {"label": "Key management personnel compensation", "amount": kmp_cy, "comparative": kmp_py}]})
    return {"sections": sections} if sections else None
