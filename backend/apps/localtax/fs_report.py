"""The financial statements as a document, in AFIT's house format (Team 3 > Local cards).

A full set is laid out as AFIT's sample statements are:
- a cover page and a contents page, neither of them numbered;
- the independent auditor's report on the firm's letterhead (audited engagements only). Page numbering starts here.
  The report is a labelled template, never an opinion;
- the comprehensive income statement;
- the statement of financial position, with the accountant's certificate and the directors' approval;
- the statement of changes in equity (both years);
- the cash flow statement;
- the numbered accounting policies;
- the numbered notes, each statement line pointing to its note.

Every page has the company's name, the statement's title and its page number. Amounts are whole rupees, negatives in
brackets, nothing is "Nil", and the current year is shaded.

An income-statement-only engagement is one page, as AFIT's sole proprietor income statement: the revenue, direct
expense and operating expense accounts line by line, the gross and net profit.

All figures come from the engine's statements (services.state). Nothing is computed here but presentation totals and
the cash flow's interest received, which is moved out of the operating activities. The statements say DRAFT until the
Financial Statements stage is approved.
"""
import difflib
import io
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

ZERO = Decimal("0")
GREY = "#e8e8e8"
# Totals with a tinted band: only in the statement of changes in equity and the PPE note (AFIT, 28 Nov 2026);
# elsewhere totals are bold and ruled.
TOTAL_BG = "#dce6f2"
OFFSET = 2  # the cover and the contents are not numbered
LOGO = Path(__file__).resolve().parent / "assets" / "afit_logo.png"  # optional: drawn on the auditor's report when present
FIRM = {
    "name": "AFIT Connect (Chartered Accountants)",
    "lines": ["P.O. Box – 58/8/H, Ihala Karagahamuna, Kadawatha, Gampaha, Sri Lanka",
              "Tel - +94 11 292 99 49 | +94 11 365 27 91 | +94 77 125 30 35",
              "Email – info@afitconnect.com     Web - www.afitconnect.com",
              "Practitioner - Dushan Thumbovila (FCA, ACCA, BSc)     Director – Nuwan Srimal (ACA, ACCA, BSc)"],
    "auditor": "AFIT Connect, Chartered Accountants, Kadawatha, Gampaha.",
}
TITLES = {"is": "Comprehensive income statement", "sofp": "Statement of financial position", "soce": "Statement of changes in equity",
          "cf": "Cash flow statement", "policies": "Accounting policies", "notes": "Notes to the financial statements"}
STATEMENTS = ("is", "sofp", "soce", "cf")
SIGN_ROOM = 36  # points of space above a signature line
DIRECTOR = re.compile(r"director", re.I)
# What each entity calls its owners' funds and the people who sign.
ENTITY = {
    "company": {"noun": "Company", "capital": "Stated capital", "retained": "Retained earnings", "owner_account": "Shareholder’s current account",
                "drawings": "Dividends", "issue": "Issue of shares", "issue_cf": "Proceeds from the issue of shares",
                "advances": ("Net advances from shareholders", "Net repayments to shareholders"), "drawings_cf": "Dividends paid",
                "signers": ("Director", "Director"), "owners": "shareholders", "related": "Related parties and stated capital",
                "owner_balance": "Shareholder advances outstanding",
                "related_text": "Shareholder advances are unsecured, interest-free and repayable on demand. Key management compensation comprises "
                                "short-term salaries. Ordinary shares carry one vote each and rank equally for dividends and distributions."},
    "partnership": {"noun": "Partnership", "capital": "Partners’ capital", "retained": "Undistributed profits",
                    "owner_account": "Partners’ current accounts", "drawings": "Partners’ drawings", "issue": "Capital introduced",
                    "issue_cf": "Capital introduced by the partners", "advances": ("Net advances from partners", "Net repayments to partners"),
                    "drawings_cf": "Partners’ drawings", "signers": ("Partner", "Partner"), "owners": "partners",
                    "related": "Related parties and partners’ capital", "owner_balance": "Amounts due to partners",
                    "related_text": "Amounts due to the partners are unsecured, interest-free and repayable on demand. Profits and losses are shared "
                                    "in accordance with the partnership agreement."},
    "individual": {"noun": "business", "capital": "Proprietor’s capital", "retained": "Accumulated profits",
                   "owner_account": "Proprietor’s current account", "drawings": "Drawings", "issue": "Capital introduced",
                   "issue_cf": "Capital introduced by the proprietor", "advances": ("Net advances from the proprietor", "Net repayments to the proprietor"),
                   "drawings_cf": "Drawings", "signers": ("Proprietor",), "owners": "the proprietor", "related": "Related parties and capital",
                   "owner_balance": "Amount due to the proprietor",
                   "related_text": "The amount due to the proprietor is unsecured, interest-free and repayable on demand."},
}
# What each entity calls its owners' funds and the people who sign.
ENTITY = {
    "company": {"noun": "Company", "capital": "Stated capital", "retained": "Retained earnings", "owner_account": "Shareholder’s current account",
                "drawings": "Dividends", "issue": "Issue of shares", "issue_cf": "Proceeds from the issue of shares",
                "advances": ("Net advances from shareholders", "Net repayments to shareholders"), "drawings_cf": "Dividends paid",
                "signers": ("Director", "Director"), "owners": "shareholders", "related": "Related parties and stated capital",
                "owner_balance": "Shareholder advances outstanding",
                "related_text": "Shareholder advances are unsecured, interest-free and repayable on demand. Key management compensation comprises "
                                "short-term salaries. Ordinary shares carry one vote each and rank equally for dividends and distributions."},
    "partnership": {"noun": "Partnership", "capital": "Partners’ capital", "retained": "Undistributed profits",
                    "owner_account": "Partners’ current accounts", "drawings": "Partners’ drawings", "issue": "Capital introduced",
                    "issue_cf": "Capital introduced by the partners", "advances": ("Net advances from partners", "Net repayments to partners"),
                    "drawings_cf": "Partners’ drawings", "signers": ("Partner", "Partner"), "owners": "partners",
                    "related": "Related parties and partners’ capital", "owner_balance": "Amounts due to partners",
                    "related_text": "Amounts due to the partners are unsecured, interest-free and repayable on demand. Profits and losses are shared "
                                    "in accordance with the partnership agreement."},
    "individual": {"noun": "business", "capital": "Proprietor’s capital", "retained": "Accumulated profits",
                   "owner_account": "Proprietor’s current account", "drawings": "Drawings", "issue": "Capital introduced",
                   "issue_cf": "Capital introduced by the proprietor", "advances": ("Net advances from the proprietor", "Net repayments to the proprietor"),
                   "drawings_cf": "Drawings", "signers": ("Proprietor",), "owners": "the proprietor", "related": "Related parties and capital",
                   "owner_balance": "Amount due to the proprietor",
                   "related_text": "The amount due to the proprietor is unsecured, interest-free and repayable on demand."},
}
# What each entity calls its owners' funds and the people who sign.
ENTITY = {
    "company": {"noun": "Company", "capital": "Stated capital", "retained": "Retained earnings", "owner_account": "Shareholder\’s current account",
                "drawings": "Dividends", "issue": "Issue of shares", "issue_cf": "Proceeds from the issue of shares",
                "advances": ("Net advances from shareholders", "Net repayments to shareholders"), "drawings_cf": "Dividends paid",
                "signers": ("Director", "Director"), "owners": "shareholders", "related": "Related parties and stated capital",
                "owner_balance": "Shareholder advances outstanding",
                "related_text": "Shareholder advances are unsecured, interest-free and repayable on demand. Key management compensation comprises "
                                "short-term salaries. Ordinary shares carry one vote each and rank equally for dividends and distributions."},
    "partnership": {"noun": "Partnership", "capital": "Partners\’ capital", "retained": "Undistributed profits",
                    "owner_account": "Partners\’ current accounts", "drawings": "Partners\’ drawings", "issue": "Capital introduced",
                    "issue_cf": "Capital introduced by the partners", "advances": ("Net advances from partners", "Net repayments to partners"),
                    "drawings_cf": "Partners\’ drawings", "signers": ("Partner", "Partner"), "owners": "partners",
                    "related": "Related parties and partners\’ capital", "owner_balance": "Amounts due to partners",
                    "related_text": "Amounts due to the partners are unsecured, interest-free and repayable on demand. Profits and losses are shared "
                                    "in accordance with the partnership agreement."},
    "individual": {"noun": "business", "capital": "Proprietor\’s capital", "retained": "Accumulated profits",
                   "owner_account": "Proprietor\’s current account", "drawings": "Drawings", "issue": "Capital introduced",
                   "issue_cf": "Capital introduced by the proprietor", "advances": ("Net advances from the proprietor", "Net repayments to the proprietor"),
                   "drawings_cf": "Drawings", "signers": ("Proprietor",), "owners": "the proprietor", "related": "Related parties and capital",
                   "owner_balance": "Amount due to the proprietor",
                   "related_text": "The amount due to the proprietor is unsecured, interest-free and repayable on demand."},
}
# What each entity calls its owners' funds and the people who sign.
ENTITY = {
    "company": {"noun": "Company", "capital": "Stated capital", "retained": "Retained earnings", "owner_account": "Shareholder\’s current account",
                "drawings": "Dividends", "issue": "Issue of shares", "issue_cf": "Proceeds from the issue of shares",
                "advances": ("Net advances from shareholders", "Net repayments to shareholders"), "drawings_cf": "Dividends paid",
                "signers": ("Director", "Director"), "owners": "shareholders", "related": "Related parties and stated capital",
                "owner_balance": "Shareholder advances outstanding",
                "related_text": "Shareholder advances are unsecured, interest-free and repayable on demand. Key management compensation comprises "
                                "short-term salaries. Ordinary shares carry one vote each and rank equally for dividends and distributions."},
    "partnership": {"noun": "Partnership", "capital": "Partners\’ capital", "retained": "Undistributed profits",
                    "owner_account": "Partners\’ current accounts", "drawings": "Partners\’ drawings", "issue": "Capital introduced",
                    "issue_cf": "Capital introduced by the partners", "advances": ("Net advances from partners", "Net repayments to partners"),
                    "drawings_cf": "Partners\’ drawings", "signers": ("Partner", "Partner"), "owners": "partners",
                    "related": "Related parties and partners\’ capital", "owner_balance": "Amounts due to partners",
                    "related_text": "Amounts due to the partners are unsecured, interest-free and repayable on demand. Profits and losses are shared "
                                    "in accordance with the partnership agreement."},
    "individual": {"noun": "business", "capital": "Proprietor\’s capital", "retained": "Accumulated profits",
                   "owner_account": "Proprietor\’s current account", "drawings": "Drawings", "issue": "Capital introduced",
                   "issue_cf": "Capital introduced by the proprietor", "advances": ("Net advances from the proprietor", "Net repayments to the proprietor"),
                   "drawings_cf": "Drawings", "signers": ("Proprietor",), "owners": "the proprietor", "related": "Related parties and capital",
                   "owner_balance": "Amount due to the proprietor",
                   "related_text": "The amount due to the proprietor is unsecured, interest-free and repayable on demand."},
}
# What each entity calls its owners' funds and the people who sign.
ENTITY = {
    "company": {"noun": "Company", "capital": "Stated capital", "retained": "Retained earnings", "owner_account": "Shareholder\u2019s current account",
                "drawings": "Dividends", "issue": "Issue of shares", "issue_cf": "Proceeds from the issue of shares",
                "advances": ("Net advances from shareholders", "Net repayments to shareholders"), "drawings_cf": "Dividends paid",
                "signers": ("Director", "Director"), "owners": "shareholders", "related": "Related parties and stated capital",
                "owner_balance": "Shareholder advances outstanding",
                "related_text": "Shareholder advances are unsecured, interest-free and repayable on demand. Key management compensation comprises "
                                "short-term salaries. Ordinary shares carry one vote each and rank equally for dividends and distributions."},
    "partnership": {"noun": "Partnership", "capital": "Partners\u2019 capital", "retained": "Undistributed profits",
                    "owner_account": "Partners\u2019 current accounts", "drawings": "Partners\u2019 drawings", "issue": "Capital introduced",
                    "issue_cf": "Capital introduced by the partners", "advances": ("Net advances from partners", "Net repayments to partners"),
                    "drawings_cf": "Partners\u2019 drawings", "signers": ("Partner", "Partner"), "owners": "partners",
                    "related": "Related parties and partners\u2019 capital", "owner_balance": "Amounts due to partners",
                    "related_text": "Amounts due to the partners are unsecured, interest-free and repayable on demand. Profits and losses are shared "
                                    "in accordance with the partnership agreement."},
    "individual": {"noun": "business", "capital": "Proprietor\u2019s capital", "retained": "Accumulated profits",
                   "owner_account": "Proprietor\u2019s current account", "drawings": "Drawings", "issue": "Capital introduced",
                   "issue_cf": "Capital introduced by the proprietor", "advances": ("Net advances from the proprietor", "Net repayments to the proprietor"),
                   "drawings_cf": "Drawings", "signers": ("Proprietor",), "owners": "the proprietor", "related": "Related parties and capital",
                   "owner_balance": "Amount due to the proprietor",
                   "related_text": "The amount due to the proprietor is unsecured, interest-free and repayable on demand."},
}


def r(v) -> str:
    """Whole rupees: 1234567.5 -> "1,234,568"; negatives in brackets; zero -> "Nil"; nothing -> ""."""
    if v in (None, ""):
        return "Nil"  # no figure in the statements is left blank (AFIT, 29 Nov 2026)
    n = Decimal(str(v)).quantize(Decimal("1"))
    if n == 0:
        return "Nil"
    return f"({abs(n):,})" if n < 0 else f"{n:,}"


def signer_names(text: str) -> list[str]:
    """The directors' (or partners') names as Client Info lists them: "Mr. A. Perera, Ms. B. Silva and Mr. C. Fernando"."""
    return [x.strip() for x in re.split(r",|;|\n|\band\b|&", text or "") if x.strip()]


def _int(v) -> int:
    try:
        return max(0, int(str(v).strip()))
    except (TypeError, ValueError):
        return 0


def _all_nil(values) -> bool:
    """Every figure nothing or zero (whole rupees)."""
    for v in values:
        if v in (None, "", "Nil"):
            continue
        try:
            if Decimal(str(v)).quantize(Decimal("1")) != 0:
                return False
        except (ArithmeticError, ValueError):
            return False
    return True


def _without_nil(rows: list[dict], cols: int) -> list[dict]:
    """A statement's rows without those Nil in every column (but Other comprehensive income), and without a heading
    left with nothing under it before the next heading (AFIT, 29 Nov 2026)."""
    kept = [row for row in rows if row.get("kind", "line") in ("head", "caps", "blank")
            or str(row.get("label") or "").strip().lower() == "other comprehensive income"
            or not _all_nil([row.get("cy"), row.get("py")][:cols])]
    out = []
    for i, row in enumerate(kept):
        if row.get("kind") == "head":
            nxt = next((x for x in kept[i + 1:]), None)
            if nxt is None or nxt.get("kind", "line") in ("head", "caps", "blank"):
                continue
        if row.get("kind") == "blank" and out and out[-1].get("kind") == "blank":
            continue  # a section left out leaves no double gap
        out.append(row)
    return out


def _d(v) -> Decimal:
    return Decimal(str(v)) if v not in (None, "") else ZERO


# --- the cash flow statement's comparatives (27-28 Nov 2026): engine/cf_compare.py ------------------------------------
def cash_flow_comparatives(rows: list[dict], prior: list[dict], fin: dict) -> list[dict]:
    """This year's cash flow rows with last year's figures ("py") from last year's statement as printed, matched by
    what each line is (engine/cf_compare.py). Profit before tax and the closing cash fall back to the trial balance's
    comparative figures (cash net of bank overdrafts)."""
    from .engine.cf_compare import annotate
    from .engine.depth import overdraft

    comp = (fin.get("pl") or {}).get("comparative") or {}
    cash = ((fin.get("bs") or {}).get("cash") or {}).get("comparative")
    fallback = {"pbt": comp.get("pbt"), "end": (_d(cash) - overdraft(fin, "comparative")) if cash is not None else None}
    return annotate(rows, prior, fallback)


# --- the tax reconciliation's comparatives (28 Nov 2026) --------------------------------------------------------------
def _rec_role(label: str) -> str:
    low = (label or "").lower()
    if re.search(r"deferred|under.?\s*/?\s*\(?over|over.?provision", low):
        return "deferred"
    if re.search(r"profit before tax|accounting profit|loss before tax", low) and not re.search(r"\btax (at|on)\b|rate", low):
        return "pbt"
    if re.search(r"standard rate|statutory rate|at the rate|tax at \d|@ ?\d|\d+ ?%", low):
        return "at_rate"
    if re.search(r"taxable income|per the tax computation|current (income )?tax", low):
        return "current"
    if re.search(r"tax expense|charge for the year|in profit or loss|total", low):
        return "total"
    return "line"


def tax_rec_comparatives(rows: list[dict], prior: list[dict], computed: dict) -> list[tuple]:
    """The reconciliation to accounting profit with last year's figures: (label, this year, last year, kind). Last
    year's reconciliation as printed when it was read - each line to this year's by what it is (profit before tax, tax
    at the standard rate, current tax, deferred tax, the tax expense) or by wording; a line printed only last year comes
    in before current tax. Without it (last year's statements have none), it is worked out from last year's figures:
    tax at the standard rate on last year's profit before tax, the balance to last year's current tax as one line, then
    deferred tax - so it adds up to last year's tax expense."""
    out = [[x["label"], _d(x["amount"]), None, {"subtotal": "sub", "total": "total"}.get(x.get("kind") or "")] for x in rows]
    if prior:
        pool = [{"i": i, "label": x.get("label", ""), "role": _rec_role(x.get("label", "")), "amount": _d(x.get("amount"))} for i, x in enumerate(prior)]
        used: set[int] = set()
        for row in out:
            role = "current" if row[3] == "sub" else "total" if row[3] == "total" else _rec_role(row[0])
            if role != "line":
                hit = next((p for p in pool if p["i"] not in used and p["role"] == role), None)
            else:
                cands = [p for p in pool if p["i"] not in used and p["role"] == "line"]
                hit = max(cands, key=lambda p: difflib.SequenceMatcher(None, row[0].lower(), p["label"].lower()).ratio(), default=None)
                if hit and difflib.SequenceMatcher(None, row[0].lower(), hit["label"].lower()).ratio() < 0.6:
                    hit = None
            if hit:
                used.add(hit["i"])
                row[2] = hit["amount"]
        at = next((i for i, row in enumerate(out) if row[3] == "sub"), len(out))
        extra = [[p["label"], None, p["amount"], None] for p in pool if p["i"] not in used and p["role"] in ("line", "at_rate", "deferred")]
        out[at:at] = extra
        for row in out:
            if row[2] is None and row[1] is not None:
                row[2] = ZERO  # last year's reconciliation was read in full: a line it doesn't show was nil
        return [tuple(r) for r in out]
    pbt, rate, cur, dfr = computed.get("pbt"), computed.get("rate"), computed.get("current"), computed.get("deferred") or ZERO
    if pbt is None or cur is None:
        return [tuple(r) for r in out]
    expense = cur + dfr
    for row in out:
        role = "current" if row[3] == "sub" else "total" if row[3] == "total" else _rec_role(row[0])
        row[2] = {"pbt": pbt, "current": cur, "total": expense, "deferred": dfr}.get(role)
        if role == "at_rate" and rate:
            row[2] = (pbt * _d(rate)).quantize(Decimal("0.01"))
    if rate:
        at_rate = (pbt * _d(rate)).quantize(Decimal("0.01"))
        at = next((i for i, row in enumerate(out) if row[3] == "sub"), len(out))
        if cur - at_rate:
            out.insert(at, ["Tax effect of disallowable expenses, deductions and other items (prior year, net)", None, cur - at_rate, None])
    if dfr and not any(_rec_role(r[0]) == "deferred" for r in out):
        at = next((i for i, row in enumerate(out) if row[3] == "total"), len(out))
        out.insert(at, ["Deferred tax and under- / (over-) provision", None, dfr, None])
    return [tuple(r) for r in out]


def _long(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


def _flowable_mark(**attrs):
    """A zero-size flowable that records where a part of the document starts or ends."""
    from reportlab.platypus import Flowable

    class Mark(Flowable):
        def wrap(self, *_):
            return 0, 0

        def draw(self):
            pass

    m = Mark()
    for k, v in attrs.items():
        setattr(m, k, v)
    return m


class _Report:
    def __init__(self, st: dict):
        from reportlab.lib import colors
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm

        self.st, self.colors, self.mm = st, colors, mm
        e = st["engagement"]
        self.e = e
        self.data = e.get("data") or {}
        self.fin = st.get("financials") or {}
        self.dp = st.get("statements") or {}
        self.full = (self.dp.get("scope") or self.fin.get("scope") or "full") == "full"
        self.audited = bool(e.get("audited")) and self.full
        # The auditor's (or compilation) report - the firm's format as edited on the Report stage (reports.py) - is the first
        # page of the financial statements again (AFIT, 10 Dec 2026), after the cover and the contents; still also its own document.
        self.report = st.get("report") or {}
        self.with_report = bool(self.report.get("sections")) and self.full
        self.legal = e.get("legal_name") or e.get("task") or ""
        self.name = self.legal.upper()
        self.entity = e.get("entity_type") if e.get("entity_type") in ENTITY else "company"
        self.L = ENTITY[self.entity]
        self.entity = e.get("entity_type") if e.get("entity_type") in ENTITY else "company"
        self.L = ENTITY[self.entity]
        self.entity = e.get("entity_type") if e.get("entity_type") in ENTITY else "company"
        self.L = ENTITY[self.entity]
        self.entity = e.get("entity_type") if e.get("entity_type") in ENTITY else "company"
        self.L = ENTITY[self.entity]
        self.entity = e.get("entity_type") if e.get("entity_type") in ENTITY else "company"
        self.L = ENTITY[self.entity]
        ye = date.fromisoformat(e["fy_end"]) if e.get("fy_end") else None
        self.ye = ye
        self.cy = str(ye.year) if ye else "Current"
        self.py = str(ye.year - 1) if ye else "Prior"
        self.ye_text = _long(ye) if ye else "[year end]"
        self.start = (ye.replace(year=ye.year - 1) + timedelta(days=1)) if ye else None
        self.has_comp = bool(self.fin.get("has_comparative"))
        fs_stage = (e.get("stages") or {}).get("fs", {})
        self.draft = fs_stage.get("status") != "approved"
        # A trial balance Local_Tax_AI made up from a story: dummy data, said on every page.
        self.dummy = ((e.get("data") or {}).get("tb_source") or {}).get("kind") == "story"
        self.ppe = st.get("ppe") or {}
        self.approved_on = None
        if not self.draft and fs_stage.get("at"):
            try:
                self.approved_on = _long(datetime.fromisoformat(str(fs_stage["at"]).replace("Z", "+00:00")).date())
            except ValueError:
                pass
        base = getSampleStyleSheet()["Normal"]

        def S(name, **kw):
            return ParagraphStyle(name, parent=base, **kw)

        self.s = {
            "cover": S("cover", fontName="Times-Bold", fontSize=12, alignment=1, leading=16),
            "co_t": S("co_t", fontName="Times-Bold", fontSize=11.5, leading=16, spaceAfter=10),
            "body": S("body", fontName="Helvetica", fontSize=8.5, leading=11, alignment=4),
            "ind": S("ind", fontName="Helvetica", fontSize=8.5, leading=11, alignment=4, leftIndent=10 * mm, spaceAfter=4),
            "nt": S("nt", fontName="Helvetica", fontSize=8.5, leading=11, alignment=4, leftIndent=10 * mm, spaceBefore=4, spaceAfter=4),
            "sub": S("sub", fontName="Helvetica-Bold", fontSize=8.5, leading=11, leftIndent=10 * mm),
            "fn": S("fn", fontName="Helvetica-Oblique", fontSize=7.5, leading=9.5, leftIndent=10 * mm, spaceBefore=4, spaceAfter=2),
            "cell": S("cell", fontName="Helvetica", fontSize=8.5, leading=10),
            "cellb": S("cellb", fontName="Helvetica-Bold", fontSize=8.5, leading=10),
            "cellh": S("cellh", fontName="Helvetica-Bold", fontSize=8.5, leading=10, alignment=2),
            "cellhc": S("cellhc", fontName="Helvetica-Bold", fontSize=8.5, leading=10, alignment=1),
            "nh": S("nh", fontName="Helvetica-Bold", fontSize=9.5, leading=12),
            "tr": S("tr", fontName="Times-Roman", fontSize=8.5, leading=10.2, alignment=4, spaceAfter=7),
            "th": S("th", fontName="Times-Bold", fontSize=8.5, leading=11, spaceBefore=8, spaceAfter=5),
            # the auditor's report in the statements, as the firm's report reads (AFIT, 10 Dec 2026)
            "ra": S("ra", fontName="Times-Roman", fontSize=10.5, leading=13.5, spaceAfter=10),
            "rh": S("rh", fontName="Times-Bold", fontSize=10.5, leading=13.5, spaceBefore=6, spaceAfter=4, keepWithNext=1),
            "rp": S("rp", fontName="Times-Roman", fontSize=10, leading=13, alignment=4, spaceAfter=7),
            "rs": S("rs", fontName="Times-Roman", fontSize=10, leading=13),
            "pname": S("pname", fontName="Helvetica-Bold", fontSize=16, leading=20, spaceAfter=14),
            "ptitle": S("ptitle", fontName="Helvetica-Bold", fontSize=11.5, leading=15, spaceAfter=14),
            "psmall": S("psmall", fontName="Helvetica", fontSize=7.5, leading=10),
        }
        self.pages: dict[str, int] = {}
        self.starts: dict[str, int] = {}
        self.layout: dict[str, int] = {}  # the previous pass's part starts, for the page headers
        self.notes: dict[str, int] = {}
        if self.full:
            self._number_notes()

    # --- the notes' numbers: profit or loss first, income tax, the financial position, then the disclosures ---------
    def _bs(self, h, which="amount") -> Decimal:
        return _d(((self.fin.get("bs") or {}).get(h) or {}).get(which))

    def _has(self, *hs) -> bool:
        return any(self._bs(h) or (self.has_comp and self._bs(h, "comparative")) for h in hs)

    def _number_notes(self):
        n = 1
        rows = {row["heading"]: row for row in (self.fin.get("pl") or {}).get("rows") or []}
        for h in ("revenue", "cost_of_sales", "other_income", "admin_expenses", "distribution_expenses", "finance_costs"):
            lines = rows.get(h, {}).get("lines") or []
            if lines and not (h == "other_income" and len(lines) == 1):  # a single other income line is shown on the face
                self.notes[h] = n
                n += 1
        if self._pbt_items():
            self.notes["pbt"] = n
            n += 1
        cur, comp = (self.fin.get("pl") or {}).get("current") or {}, (self.fin.get("pl") or {}).get("comparative") or {}
        if cur.get("income_tax_expense") or comp.get("income_tax_expense") or self._tax_rec():
            self.notes["tax"] = n
            n += 1
        bs = self.fin.get("bs") or {}
        for h in ("ppe", "intangibles", "investments", "other_non_current_assets", "inventories", "trade_receivables", "other_current_assets", "cash",
                  "borrowings_non_current", "trade_payables", "borrowings_current", "other_current_liabilities"):
            hs = (h, "tax_payable") if h == "trade_payables" else (h,)  # the income tax payable is in trade and other payables
            if any((bs.get(x) or {}).get("lines") for x in hs) and self._has(*hs):
                self.notes[h] = n
                n += 1
        for key in ("commitments", "contingencies", "events", "related", "risk"):
            self.notes[key] = n
            n += 1
        # the stated capital is no longer in the related party note (AFIT, 29 Nov 2026): only the directors' balance points there
        self.notes["shareholder_current_account"] = self.notes["related"]

    # "Profit before tax is stated after charging" (AFIT, 28 Nov 2026): auditors' remuneration, depreciation and
    # amortisation and directors' remuneration, from the expense accounts' names - each only when the books have it.
    PBT_ITEMS = (("Auditors' remuneration", re.compile(r"\baudit", re.I)), ("Depreciation", re.compile(r"depreciation", re.I)),
                 ("Amortisation", re.compile(r"amorti[sz]", re.I)), ("Directors' remuneration", None))

    def _pbt_items(self) -> list[tuple]:
        lines = [ln for row in (self.fin.get("pl") or {}).get("rows") or [] if row["kind"] == "expense" for ln in row["lines"]]
        out = []
        for label, pattern in self.PBT_ITEMS:
            pat = pattern or DIRECTOR
            hits = [ln for ln in lines if pat.search(ln.get("name") or "")]
            if label == "Directors' remuneration" and self.entity != "company":
                continue
            cy = sum((_d(ln["amount"]) for ln in hits), ZERO)
            py = sum((_d(ln.get("comparative")) for ln in hits), ZERO) if self.has_comp else None
            if hits and (cy or py):
                out.append((label, cy, py))
        return out

    def pbt_note(self, no):
        return [self.note_head(no, "Profit before tax"), self.P("Profit before tax is stated after charging:", "nt"),
                self.note_table(self._pbt_items())]

    def _tax_rec(self):
        return next((x for x in self.dp.get("notes") or [] if x.get("key") == "tax_reconciliation"), None)

    # --- building blocks -------------------------------------------------------------------------------------------
    def P(self, text, style="body"):
        from reportlab.platypus import Paragraph

        return Paragraph(text, self.s[style])

    def shown(self, key, default=""):
        p = self.pages.get(key)
        return p - OFFSET if p else default

    def years(self, cols=2):
        return [self.cy, self.py][:cols] if self.has_comp else [self.cy]

    def statement_table(self, rows: list[dict], period: str, cols: int = 2, pad: float = 4.2):
        """A primary statement: rows {"label", "note", "cy", "py", "kind": caps|head|line|sub|grand|blank, "indent"},
        the period over the year columns, the current year shaded. A row Nil in every column is left out (AFIT, 29 Nov
        2026) - but for Other comprehensive income - and so is a heading left with nothing under it."""
        from reportlab.platypus import Table, TableStyle

        c, mm = self.colors, self.mm
        years = self.years(cols)
        rows = _without_nil(rows, len(years))
        data = [["", "", period] + [""] * (len(years) - 1), ["", "Notes"] + years]
        last = 1 + len(years)
        # The year labels centred over their columns (AFIT, 9 Dec 2026).
        style = [("FONTNAME", (0, 0), (-1, 1), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
                 ("ALIGN", (2, 1), (last, 1), "CENTER"),
                 ("ALIGN", (1, 0), (1, -1), "CENTER"), ("SPAN", (2, 0), (last, 0)), ("ALIGN", (2, 0), (last, 0), "CENTER"),
                 ("LINEBELOW", (2, 0), (last, 0), 0.7, c.black), ("BACKGROUND", (2, 1), (2, -1), c.HexColor(GREY)),
                 ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), pad), ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
                 ("TOPPADDING", (0, 0), (-1, 1), 1), ("BOTTOMPADDING", (0, 0), (-1, 1), 1)]
        for i, row in enumerate(rows, start=2):
            kind = row.get("kind", "line")
            label = ("&nbsp;" * 4 * row.get("indent", 0)) + escape(row.get("label", ""))
            vals = [row.get("cy"), row.get("py")][: len(years)]
            bold = kind in ("head", "sub", "grand")
            data.append([self.P(label, "cellb" if bold else "cell"), str(row.get("note") or "")] +
                        (["" for _ in vals] if kind in ("head", "caps", "blank") else [r(v) for v in vals]))
            if kind in ("sub", "grand"):
                style += [("FONTNAME", (2, i), (-1, i), "Helvetica-Bold"), ("LINEABOVE", (2, i), (-1, i), 0.7, c.black)]
            if kind == "grand":
                style.append(("LINEBELOW", (2, i), (-1, i), 1.8, c.black))
            if kind == "blank":
                style += [("TOPPADDING", (0, i), (-1, i), 1), ("BOTTOMPADDING", (0, i), (-1, i), 1)]
        widths = [98 * mm, 16 * mm] + ([29 * mm] * len(years) if len(years) > 1 else [36 * mm])
        t = Table(data, colWidths=widths, hAlign="LEFT", repeatRows=2)
        t.setStyle(TableStyle(style))
        return t

    def note_head(self, no, title):
        from reportlab.platypus import Table, TableStyle

        t = Table([[str(no), self.P(escape(title), "nh")]], colWidths=[10 * self.mm, 160 * self.mm], hAlign="LEFT")
        t.setStyle(TableStyle([("FONTNAME", (0, 0), (0, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (0, 0), 9.5), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 10), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        return t

    def note_table(self, lines: list[tuple], total=None, header=True, cols=None, kinds=None, keep_nil=False):
        """A note's accounts: lines (label, current, comparative); the total with a line above and a double line under.
        kinds: {row index: "sub" | "total" | "head"} for reconciliation rows. A line Nil in every column is left out
        (AFIT, 29 Nov 2026), unless `keep_nil` (the reconciliation to accounting profit); a note left with nothing
        but a Nil total shows nothing."""
        from reportlab.platypus import Spacer, Table, TableStyle

        c, mm = self.colors, self.mm
        years = cols or self.years()
        if not keep_nil:
            n = len(years)
            kept = [(i, ln) for i, ln in enumerate(lines) if (kinds or {}).get(i) == "head" or not _all_nil(ln[1:1 + n])
                    or str(ln[0]).strip().lower() == "other comprehensive income"]
            kinds = {j: (kinds or {})[i] for j, (i, _) in enumerate(kept) if i in (kinds or {})}
            lines = [ln for _, ln in kept]
            if not lines and (total is None or _all_nil(list(total)[:n])):
                return Spacer(1, 0)
        data = [["", ""] + years] if header else []
        off = len(data)
        style = [("FONTSIZE", (0, 0), (-1, -1), 8.5), ("ALIGN", (2, 0), (-1, -1), "RIGHT"), ("BACKGROUND", (2, 0), (2, -1), c.HexColor(GREY)),
                 ("TOPPADDING", (0, 0), (-1, -1), 1.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
        if header:  # the year labels centred over their columns (AFIT, 9 Dec 2026)
            style += [("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("TOPPADDING", (0, 0), (-1, 0), 5), ("BOTTOMPADDING", (0, 0), (-1, 0), 7),
                      ("ALIGN", (2, 0), (-1, 0), "CENTER")]
        for i, (label, a, b) in enumerate(lines):
            kind = (kinds or {}).get(i)
            data.append(["", self.P(escape(label), "cellb" if kind else "cell")] + ([r(a)] + ([r(b)] if len(years) > 1 else []) if kind != "head" else [""] * len(years)))
            if kind in ("sub", "total"):
                style += [("FONTNAME", (2, off + i), (-1, off + i), "Helvetica-Bold"),
                          ("LINEABOVE", (2, off + i), (-1, off + i), 0.6, c.black)]
            if kind == "total":
                style.append(("LINEBELOW", (2, off + i), (-1, off + i), 1.6, c.black))
        if total is not None:
            data.append(["", ""] + [r(total[0])] + ([r(total[1])] if len(years) > 1 else []))
            style += [("FONTNAME", (2, -1), (-1, -1), "Helvetica-Bold"),
                      ("LINEABOVE", (2, -1), (-1, -1), 0.6, c.black), ("LINEBELOW", (2, -1), (-1, -1), 1.6, c.black)]
        t = Table(data, colWidths=[10 * mm, 102 * mm] + [29 * mm] * len(years), hAlign="LEFT")
        t.setStyle(TableStyle(style))
        return t

    # --- the pages ---------------------------------------------------------------------------------------------------
    def cover(self):
        from reportlab.platypus import PageBreak, Spacer

        return [_flowable_mark(_sec="cover"), Spacer(1, 18 * self.mm), self.P(escape(self.name), "cover"), Spacer(1, 66 * self.mm),
                self.P(f"FINANCIAL STATEMENTS - {self.ye_text.upper()}", "cover"), PageBreak()]

    def contents(self):
        from reportlab.platypus import PageBreak, Table, TableStyle

        c, mm = self.colors, self.mm
        items = []
        if self.with_report:
            items.append(("Independent auditor’s report" if self.report.get("kind") == "audit" else "Compilation report", "auditor", "auditor_end"))
        items += [("Comprehensive income statement", "is", None), ("Statement of financial position", "sofp", None),
                  ("Statement of changes in equity", "soce", None), ("Cash flow statement", "cf", None),
                  ("Accounting policies", "policies", "policies_end"), ("Notes to the financial statements", "notes", "notes_end")]
        data = [["CONTENTS", ""], ["", "PAGE"]]
        for label, k, k_end in items:
            a, b = self.shown(k), (self.shown(k_end) if k_end else "")
            data.append([label, f"{a}–{b}" if b and b != a else str(a)])
        t = Table(data, colWidths=[128 * mm, 32 * mm], hAlign="LEFT")
        t.setStyle(TableStyle([("SPAN", (0, 0), (1, 0)), ("ALIGN", (0, 0), (1, 0), "CENTER"), ("FONTNAME", (0, 0), (1, 1), "Times-Bold"),
                               ("FONTSIZE", (0, 0), (1, 0), 11), ("LINEBELOW", (0, 0), (1, 0), 0.7, c.black), ("FONTSIZE", (0, 1), (-1, -1), 8.5),
                               ("FONTNAME", (0, 2), (-1, -1), "Helvetica"), ("FONTSIZE", (1, 1), (1, 1), 9.5), ("ALIGN", (1, 1), (1, -1), "CENTER"),
                               ("TOPPADDING", (0, 1), (-1, 1), 22), ("TOPPADDING", (0, 2), (-1, -1), 15), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        return [_flowable_mark(_sec="contents"), self.P(escape(self.name), "co_t"), self.P(f"FINANCIAL STATEMENTS - {self.ye_text.upper()}", "co_t"),
                self.P("", "body"), t, PageBreak()]

    def auditor(self):
        from reportlab.platypus import KeepTogether, PageBreak, Spacer

        rep = self.report
        out = [_flowable_mark(_toc="auditor", _sec="auditor", _title="INDEPENDENT AUDITOR’S REPORT" if rep.get("kind") == "audit" else "")]
        for sec in rep.get("sections") or []:
            kind, text = sec.get("kind"), (sec.get("text") or "").strip()
            if not text or (kind == "title" and rep.get("kind") == "audit"):  # the letterhead carries the auditor's report's title
                continue
            style = {"title": "rh", "heading": "rh", "addressee": "ra"}.get(kind, "rp")
            for para in text.split("\n\n"):
                if para.strip():
                    out.append(self.P(escape(para.strip()).replace("\n", "<br/>"), style))
        sign = [self.P(f"<b>{escape(line)}</b>", "rs") for line in rep.get("signature") or []]
        out.append(KeepTogether([Spacer(1, 14 * self.mm)] + sign[:2] + [Spacer(1, 8)] + sign[2:] + [Spacer(1, 8),
                                self.P(f"<b>{escape(rep.get('date_text') or '')}</b>", "rs")]))
        return out + [_flowable_mark(_toc="auditor_end"), PageBreak()]

    def _period(self, prefix="Year ended") -> str:
        return f"{prefix} {self.ye.day} {self.ye:%B}" if self.ye else prefix

    def income_statement(self):
        from reportlab.platypus import PageBreak

        pl = self.fin.get("pl") or {}
        cur, comp = pl.get("current") or {}, pl.get("comparative") or {}
        other_names = [ln["name"] for row in pl.get("rows") or [] if row["heading"] == "other_income" for ln in row["lines"]]
        other_label = "Interest income" if other_names and all(re.search(r"interest", x, re.I) for x in other_names) else "Other income"
        n = self.notes

        def row(label, key, sign=1, kind="line", note_key=None):
            return {"label": label, "cy": sign * _d(cur.get(key)), "py": sign * _d(comp.get(key)) if comp else None, "kind": kind,
                    "note": n.get(note_key or key, "")}

        rows = [row("Revenue", "revenue"), row("Cost of sales", "cost_of_sales", -1), row("Gross profit", "gross_profit", kind="sub")]
        if cur.get("other_income") or comp.get("other_income"):
            rows.append(row(other_label, "other_income"))
        rows.append({"label": "Operating expenses", "kind": "head"})
        for key, label in (("admin_expenses", "Administrative expenses"), ("distribution_expenses", "Distribution expenses"),
                           ("finance_costs", "Finance and other expenses")):
            if cur.get(key) or comp.get(key):
                rows.append(row(label, key, -1))
        rows += [row("Profit from operating activities", "pbt", kind="sub"), row("Income tax expense", "income_tax_expense", -1, note_key="tax"),
                 row("Profit for the year", "profit", kind="sub"), row("Other comprehensive income", "oci"),
                 row("Total comprehensive income for the year", "total_comprehensive_income", kind="grand")]
        return [_flowable_mark(_toc="is", _sec="is"), self.statement_table(rows, self._period(), pad=5.5), PageBreak()]

    def financial_position(self):
        from reportlab.platypus import KeepTogether, PageBreak, Spacer, Table, TableStyle

        pl = self.fin.get("pl") or {}
        cur_tci = _d((pl.get("current") or {}).get("total_comprehensive_income"))
        comp_tci = _d((pl.get("comparative") or {}).get("total_comprehensive_income"))
        n, amt, hc = self.notes, self._bs, self.has_comp

        def line(label, hs, note=None):
            hs = hs if isinstance(hs, tuple) else (hs,)
            return {"label": label, "cy": sum((amt(h) for h in hs), ZERO), "py": sum((amt(h, "comparative") for h in hs), ZERO) if hc else None,
                    "note": n.get(note or hs[0], "")}

        def group(title, total_label, items):
            keep = [line(lb, hs) for lb, hs in items if self._has(*(hs if isinstance(hs, tuple) else (hs,)))]
            if not keep:
                return [], ZERO, ZERO
            s_cy, s_py = sum((x["cy"] for x in keep), ZERO), sum((x["py"] or ZERO for x in keep), ZERO)
            return [{"label": title, "kind": "head"}] + keep + [{"label": total_label, "cy": s_cy, "py": s_py if hc else None, "kind": "sub"}], s_cy, s_py

        nca, nca_cy, nca_py = group("Non-current assets", "Total non-current assets", [
            ("Property, plant and equipment", "ppe"), ("Intangible assets", "intangibles"), ("Investments", "investments"),
            ("Other non-current assets", "other_non_current_assets")])
        ca, ca_cy, ca_py = group("Current assets", "Total current assets", [
            ("Inventories", "inventories"), ("Trade and other receivables", "trade_receivables"), ("Other current assets", "other_current_assets"),
            ("Cash and cash equivalents", "cash")])
        rows = [{"label": "ASSETS", "kind": "caps"}] + nca + ca + [
            {"label": "Total assets", "cy": nca_cy + ca_cy, "py": (nca_py + ca_py) if hc else None, "kind": "grand"}, {"label": "", "kind": "blank"}]
        # retained earnings at the year end = brought forward + the year's result + dividends
        L = self.L
        eq = [line(L["capital"], "share_capital")]
        if self._has("reserves"):
            eq.append(line("Reserves", "reserves"))
        eq.append({"label": L["retained"], "cy": amt("retained_earnings") + cur_tci + amt("dividends"),
                   "py": amt("retained_earnings", "comparative") + comp_tci + amt("dividends", "comparative") if hc else None})
        eq_cy, eq_py = sum((x["cy"] for x in eq), ZERO), sum((x["py"] or ZERO for x in eq), ZERO)
        rows += [{"label": "EQUITY AND LIABILITIES", "kind": "caps"}] + eq + [{"label": "Total equity", "cy": eq_cy, "py": eq_py if hc else None, "kind": "sub"}]
        ncl, ncl_cy, ncl_py = group("Non-current liabilities", "Total non-current liabilities", [
            ("Borrowings", "borrowings_non_current"), ("Deferred tax", "deferred_tax")])
        cl, cl_cy, cl_py = group("Current liabilities", "Total current liabilities", [
            ("Trade and other payables", ("trade_payables", "tax_payable")), (L["owner_account"], "shareholder_current_account"),
            ("Short-term borrowings", "borrowings_current"), ("Other current liabilities", "other_current_liabilities")])
        rows += ncl + cl + [{"label": "Total liabilities", "cy": ncl_cy + cl_cy, "py": (ncl_py + cl_py) if hc else None, "kind": "sub"},
                            {"label": "Total equity and liabilities", "cy": eq_cy + ncl_cy + cl_cy, "py": (eq_py + ncl_py + cl_py) if hc else None,
                             "kind": "grand"}]
        dots = "…" * 26
        directors = self.signature_block(dots)
        responsible = {"company": ("The Board of Directors is responsible for the preparation and presentation of these financial statements.",
                                   "Signed for and on behalf of the Board."),
                       "partnership": ("The partners are responsible for the preparation and presentation of these financial statements.",
                                       "Signed for and on behalf of the partners."),
                       "individual": ("The proprietor is responsible for the preparation and presentation of these financial statements.",
                                      "Signed by the proprietor.")}[self.entity]
        certificate = ("I certify that these financial statements are in compliance with the requirements of the Companies Act No. 7 of 2007."
                       if self.entity == "company" else "I certify that these financial statements have been prepared from the books and records of the "
                                                        f"{self.L['noun'].lower()}.")
        # room to sign above each line (AFIT, 9 Dec 2026: 36pt, about 13 mm); the certificate and the directors' declaration
        # each stay on one page with their signatures - if the signatures would fall on the next page, the wording goes too
        sign = [Spacer(1, 12), KeepTogether([self.P(certificate), Spacer(1, SIGN_ROOM), self.P(f"{dots}<br/>Accountant"), Spacer(1, 7),
                                             self.P(self.approved_on or "Date: " + "…" * 18)]), Spacer(1, 10),
                KeepTogether([self.P(responsible[0]), Spacer(1, 5), self.P(responsible[1]), Spacer(1, SIGN_ROOM), directors])]
        return [_flowable_mark(_toc="sofp", _sec="sofp"), self.statement_table(rows, self._period("As at"), pad=2.9)] + sign + [PageBreak()]

    def signature_block(self, dots: str):
        """Where the directors (or partners) sign (AFIT, 9 Dec 2026): two signatures at most - more directors still
        sign as two - and one when there is only one director (or a proprietor). Only the role under each line, no names."""
        from reportlab.platypus import Table, TableStyle

        role = self.L["signers"][0]
        if self.entity == "individual":
            count = 1
        else:
            count = _int(self.data.get("director_count")) or len(signer_names(self.data.get("directors") or "")) or 2
        count = max(1, min(count, 2))
        cells = [self.P(f"{dots}<br/>{escape(role)}", "cell") for _ in range(count)]
        grid = [cells[i:i + 2] + [""] * (2 - len(cells[i:i + 2])) for i in range(0, len(cells), 2)]
        t = Table(grid, colWidths=[88 * self.mm, 88 * self.mm], hAlign="LEFT")
        t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                               ("TOPPADDING", (0, 1), (-1, -1), 22)]))
        return t

    def changes_in_equity(self):
        from reportlab.platypus import PageBreak, Table, TableStyle

        c, mm, amt = self.colors, self.mm, self._bs
        pl = self.fin.get("pl") or {}
        cur, comp = pl.get("current") or {}, pl.get("comparative") or {}
        with_res = self._has("reserves") or _d(cur.get("oci")) or _d(comp.get("oci"))
        sc_c, res_c = (amt("share_capital", "comparative"), amt("reserves", "comparative")) if self.has_comp else (amt("share_capital"), amt("reserves"))

        def block(start, end, sc_open, res_open, re_open, profit, oci, issue, res_move, dividends):
            rows = [("open", f"Balance at {_long(start) if start else 'the start of the year'}", sc_open, res_open, re_open),
                    ("line", "Profit for the year", ZERO, ZERO, profit), ("line", "Other comprehensive income", ZERO, oci, ZERO)]
            if issue:
                rows.append(("line", self.L["issue"], issue, ZERO, ZERO))
            if res_move:
                rows.append(("line", "Other movements in reserves", ZERO, res_move, ZERO))
            if dividends:
                rows.append(("line", self.L["drawings"], ZERO, ZERO, dividends))
            rows.append(("close", f"Balance at {_long(end) if end else 'the end of the year'}", sum((x[2] for x in rows), ZERO),
                         sum((x[3] for x in rows), ZERO), sum((x[4] for x in rows), ZERO)))
            return rows

        blocks = []
        if self.has_comp and self.start:
            p_start, p_end = self.start.replace(year=self.start.year - 1), self.ye.replace(year=self.ye.year - 1)
            blocks.append(block(p_start, p_end, sc_c, res_c - _d(comp.get("oci")), amt("retained_earnings", "comparative"), _d(comp.get("profit")),
                                _d(comp.get("oci")), ZERO, ZERO, amt("dividends", "comparative")))
        blocks.append(block(self.start, self.ye, sc_c, res_c, amt("retained_earnings"), _d(cur.get("profit")), _d(cur.get("oci")),
                            amt("share_capital") - sc_c, amt("reserves") - res_c - _d(cur.get("oci")) if self.has_comp else ZERO, amt("dividends")))
        two = lambda s: escape(s).replace(" ", "<br/>", 1)  # noqa: E731 - two-line column headings
        header = ["", self.P(two(self.L["capital"]), "cellh")] + ([self.P("Reserves", "cellh")] if with_res else []) + \
            [self.P(two(self.L["retained"]), "cellh"), self.P("Total", "cellh")]
        data, style = [header], [("FONTSIZE", (0, 0), (-1, -1), 8.5), ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                                 ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, 0), 12)]
        for b in blocks:
            if len(data) > 1:
                data.append([""] * len(header))
            for kind, label, sc, res, ret in b:
                i = len(data)
                data.append([self.P(escape(label), "cellb" if kind != "line" else "cell"), r(sc)] + ([r(res)] if with_res else []) + [r(ret), r(sc + res + ret)])
                if kind == "open":
                    style += [("LINEABOVE", (1, i), (-1, i), 0.7, c.black), ("FONTNAME", (1, i), (-1, i), "Helvetica-Bold")]
                if kind == "close":
                    style += [("BACKGROUND", (0, i), (-1, i), c.HexColor(TOTAL_BG)), ("FONTNAME", (1, i), (-1, i), "Helvetica-Bold"),
                              ("LINEABOVE", (1, i), (-1, i), 0.7, c.black), ("LINEBELOW", (1, i), (-1, i), 1.8, c.black)]
        w = 25 * mm if with_res else 28 * mm
        t = Table(data, colWidths=[170 * mm - w * (len(header) - 1)] + [w] * (len(header) - 1), hAlign="LEFT")
        t.setStyle(TableStyle(style))
        return [_flowable_mark(_toc="soce", _sec="soce"), t, PageBreak()]

    def cash_flow(self):
        from reportlab.platypus import PageBreak

        cf = self.dp.get("cash_flows") or {}
        if not cf.get("available"):
            return [_flowable_mark(_toc="cf", _sec="cf"), self.P(escape(cf.get("reason", "")), "body"), PageBreak()]
        n = self.notes
        # Interest income is shown in investing activities (interest received), as AFIT presents it.
        interest = -sum((_d(ln["amount"]) for row in (self.fin.get("pl") or {}).get("rows") or [] if row["heading"] == "other_income"
                         for ln in row["lines"] if re.search(r"interest", ln.get("name") or "", re.I)), ZERO)
        secs = {s["key"]: s for s in cf["sections"]}
        op = secs["operating"]
        items = {x["label"]: _d(x["amount"]) for x in op["rows"] + (op.get("after") or [])}
        rows = [{"label": "Operating activities", "kind": "head"}, {"label": "Profit before tax", "cy": items.get("Profit before tax", ZERO)}]
        adj = [(lb, items.get(lb, ZERO)) for lb in ("Depreciation", "Amortisation")] + [("Interest income", -interest)]
        adj = [(lb, v) for lb, v in adj if v]
        if adj:
            rows += [{"label": "Adjustments", "kind": "head"}] + [{"label": lb, "cy": v} for lb, v in adj]
        wc_labels = {"(Increase) / decrease in inventories": "Inventories", "(Increase) / decrease in trade and other receivables": "Trade and other receivables",
                     "(Increase) / decrease in other current assets": "Other current assets",
                     "Increase / (decrease) in trade and other payables": "Trade and other operating payables",
                     "Increase / (decrease) in other current liabilities": "Other current liabilities"}
        wc = [(wc_labels[lb], items[lb]) for lb in wc_labels if items.get(lb)]
        if wc:
            rows += [{"label": "Changes in working capital", "kind": "head"}] + [{"label": lb, "cy": v} for lb, v in wc]
        if items.get("Income tax paid"):
            rows.append({"label": "Income tax paid", "cy": items["Income tax paid"]})
        op_total = _d(op["total"]["amount"]) - interest
        rows.append({"label": "Net cash from operating activities" if op_total >= 0 else "Net cash used in operating activities", "cy": op_total, "kind": "sub"})
        rows.append({"label": "", "kind": "blank"})

        inv = secs["investing"]
        inv_items = {x["label"]: _d(x["amount"]) for x in inv["rows"]}
        inv_rows = [("Refundable deposits paid", inv_items.get("Deposits paid", ZERO), n.get("other_non_current_assets", "")),
                    ("Purchase of property, plant and equipment", inv_items.get("Purchase of property, plant and equipment (net of disposals)", ZERO), n.get("ppe", "")),
                    ("Purchase of intangible assets", inv_items.get("Purchase of intangible assets (net)", ZERO), n.get("intangibles", "")),
                    ("(Increase) / decrease in investments", inv_items.get("(Increase) / decrease in investments", ZERO), n.get("investments", "")),
                    ("Interest received", interest, "")]
        inv_total = _d(inv["total"]["amount"]) + interest
        rows += [{"label": "Investing activities", "kind": "head"}] + [{"label": lb, "cy": v, "note": no} for lb, v, no in inv_rows if v]
        rows += [{"label": "Net cash used in investing activities" if inv_total < 0 else "Net cash from investing activities", "cy": inv_total, "kind": "sub"},
                 {"label": "", "kind": "blank"}]

        fi = secs["financing"]
        fi_items = {x["label"]: _d(x["amount"]) for x in fi["rows"]}
        adv = fi_items.get("Net movement in shareholder's current account", ZERO)
        fi_rows = [(self.L["issue_cf"], fi_items.get("Proceeds from the issue of shares", ZERO), n.get("share_capital", "")),
                   ("Net movement in borrowings", fi_items.get("Net movement in borrowings", ZERO), ""),
                   (self.L["advances"][0 if adv >= 0 else 1], adv, n.get("shareholder_current_account", "")),
                   (self.L["drawings_cf"], fi_items.get("Dividends paid", ZERO), "")]
        fi_total = _d(fi["total"]["amount"])
        rows += [{"label": "Financing activities", "kind": "head"}] + [{"label": lb, "cy": v, "note": no} for lb, v, no in fi_rows if v]
        rows += [{"label": "Net cash used in financing activities" if fi_total < 0 else "Net cash from financing activities", "cy": fi_total, "kind": "sub"},
                 {"label": "", "kind": "blank"}]
        net = _d(cf["net_change"])
        word = "increase" if net >= 0 else "decrease"
        rows += [{"label": f"Net {word} in cash and cash equivalents", "cy": net, "kind": "sub"}, {"label": "", "kind": "blank"},
                 {"label": "Movement in cash and cash equivalents", "kind": "head"}, {"label": "At start of year", "cy": cf["opening_cash"]},
                 {"label": word.capitalize(), "cy": net}, {"label": "At end of year", "cy": cf["closing_cash"], "kind": "grand", "note": n.get("cash", "")}]
        # The comparatives (27 Nov 2026): last year's cash flow statement as printed (read with last year's financial
        # statements), each figure on the line it matches. Working them out again would need the balances at the start
        # of the prior year, which the trial balance doesn't hold.
        # Without them only this year's column is shown (AFIT, 9 Dec 2026).
        prior = [x for x in ((self.data.get("prior_cash_flow") or {}).get("lines") or []) if x.get("amount") not in (None, "")]
        out = [_flowable_mark(_toc="cf", _sec="cf")]
        if self.has_comp and prior:
            out.append(self.statement_table(cash_flow_comparatives(rows, prior, self.fin), self._period(), pad=3.4))
        else:
            has, self.has_comp = self.has_comp, False
            try:
                out.append(self.statement_table(rows, self._period(), pad=3.4))
            finally:
                self.has_comp = has
        return out + [PageBreak()]

    def policies(self):
        from reportlab.platypus import KeepTogether, PageBreak

        e, data = self.e, self.data
        pol = next((x["policies"] for x in self.dp.get("notes") or [] if x["key"] == "policies"), [])
        out = [_flowable_mark(_toc="policies", _sec="policies"), self.note_head(1, "Corporate information")]
        reg = f" ({e['nic_or_reg']})" if e.get("nic_or_reg") and self.entity != "individual" else ""
        what = {"company": "is a private limited liability company incorporated under the Companies Act No. 7 of 2007 and domiciled in Sri Lanka. "
                           "Its registered office and principal place of business are at",
                "partnership": "is a partnership carrying on business in Sri Lanka. Its principal place of business is at",
                "individual": "is a sole proprietorship carrying on business in Sri Lanka. Its principal place of business is at"}[self.entity]
        out.append(self.P(escape(f"{self.legal or '[Name]'}{reg} {what} {e.get('address') or '[address]'}. "
                                 f"Its principal activity is {(e.get('activity') or '[principal activity]').rstrip('.')}."), "ind"))
        if self.entity == "company":
            people = [("Directors", data.get("directors") or "[Directors' names]"),
                      ("", "The Board is responsible for preparing and presenting the financial statements."),
                      ("Company secretary", data.get("company_secretary") or "[Company secretary name]")]
        elif self.entity == "partnership":
            people = [("Partners", data.get("directors") or "[Partners' names]"),
                      ("", "The partners are responsible for preparing and presenting the financial statements.")]
        else:
            people = [("Proprietor", data.get("directors") or e.get("client_name") or "[Proprietor's name]"),
                      ("", "The proprietor is responsible for preparing and presenting the financial statements.")]
        if self.audited:
            people.append(("Auditor", FIRM["auditor"]))
        for title, text in people:
            if title:
                out.append(self.P(escape(title), "sub"))
            out.append(self.P(escape(text), "ind" if not title else "ind"))
        num = 2
        for p in pol:
            if p["key"] == "judgements":
                label = f"{num - 1}.1"
            else:
                label = str(num)
                num += 1
            out.append(KeepTogether([self.note_head(label, p["title"]), self.P(escape(p["text"]), "ind")]))
        return out + [_flowable_mark(_toc="policies_end"), PageBreak()]

    def notes_pages(self):
        from reportlab.platypus import KeepTogether

        fin, n, draft = self.fin, self.notes, self.draft
        texts = self.data.get("note_text") or {}
        out = [_flowable_mark(_toc="notes", _sec="notes")]
        rows_by_heading = {row["heading"]: row for row in (fin.get("pl") or {}).get("rows") or []}
        labels = {"revenue": "Revenue", "cost_of_sales": "Cost of sales", "other_income": "Other income", "admin_expenses": "Administrative expenses",
                  "distribution_expenses": "Distribution expenses", "finance_costs": "Finance and other expenses",
                  "ppe": "Property, plant and equipment", "intangibles": "Intangible assets", "investments": "Investments",
                  "other_non_current_assets": "Other non-current assets", "inventories": "Inventories", "trade_receivables": "Trade and other receivables",
                  "other_current_assets": "Other current assets", "cash": "Cash and cash equivalents", "borrowings_non_current": "Non-current borrowings",
                  "trade_payables": "Trade and other payables", "borrowings_current": "Short-term borrowings",
                  "other_current_liabilities": "Other current liabilities"}

        def acc(lines, sign):
            return [(ln["name"], sign * _d(ln["amount"]), sign * _d(ln["comparative"]) if ln.get("comparative") is not None else None) for ln in lines]

        answers = self.data.get("disclosures") or {}

        def text(key, default):
            """The accountant's own wording; else the questionnaire's answer - the client's details for a yes, the
            standard nil wording for a no (AFIT, 28 Nov 2026); else the standard wording."""
            t = texts.get(key)
            if t:
                return escape(t)
            a = answers.get(key) or {}
            if a.get("answer") == "yes" and a.get("details"):
                return escape(a["details"])
            return escape(default)

        for h, no in n.items():
            block = None
            if h in rows_by_heading:
                row = rows_by_heading[h]
                lines = acc(row["lines"], -1 if row["kind"] == "income" else 1)
                if h == "revenue":
                    lines = self.revenue_by_nature(row["lines"], lines)
                block = [self.note_head(no, labels[h]), self.note_table(lines, (row["amount"], row["comparative"]))]
                if texts.get(h):
                    block.append(self.P(escape(texts[h]), "nt"))
            elif h == "pbt":
                block = self.pbt_note(no)
            elif h == "tax":
                block = self.tax_note(no)
            elif h == "ppe":
                v = fin["bs"]["ppe"]
                table = self.ppe_schedule_note() or self.ppe_note(v) or [self.note_table(acc(v["lines"], 1), (v["amount"], v["comparative"]))]
                from reportlab.platypus import KeepTogether

                block = [KeepTogether([self.note_head(no, labels[h]), table[0]])] + table[1:]  # the title stays with the first table
            elif h in labels:
                bs = fin["bs"]
                v = bs[h]
                sign = -1 if v["kind"] in ("equity", "liability") else 1
                lines = acc(v["lines"], sign)
                total = (_d(v["amount"]), _d(v["comparative"]) if self.has_comp else None)
                if h == "trade_payables":  # with the income tax payable, as the statement of financial position shows it
                    tp = bs.get("tax_payable") or {}
                    tax_lines = acc(tp.get("lines") or [], -1)
                    if len(tax_lines) == 1:
                        tax_lines = [("Current income tax payable", tax_lines[0][1], tax_lines[0][2])]
                    lines += tax_lines
                    total = (total[0] + _d(tp.get("amount")), (total[1] + _d(tp.get("comparative"))) if self.has_comp else None)
                block = [self.note_head(no, labels[h]), self.note_table(lines, total)]
                if h == "cash":
                    block += self.cash_equivalents_table()
            elif h == "commitments":
                block = [self.note_head(no, "Commitments"),
                         self.P(text(h, f"The {self.L['noun']} had no material capital or other contractual commitments at the reporting date."), "nt")]
            elif h == "contingencies":
                block = [self.note_head(no, "Contingent liabilities"),
                         self.P(text(h, f"The {self.L['noun']} had no material contingent liabilities at the reporting date."), "nt")]
            elif h == "events":
                block = [self.note_head(no, "Events after the reporting period"),
                         self.P(text(h, "No subsequent events requiring adjustment or material disclosure were identified up to the date the "
                                        f"{ {'company': 'Board', 'partnership': 'partners', 'individual': 'proprietor'}[self.entity]} "
                                        "authorised the financial statements for issue."), "nt")]
            elif h == "related":
                block = self.related_note(no, text)
            elif h == "risk":
                block = [self.note_head(no, "Financial risk management"),
                         self.P(text(h, "Credit exposure mainly arises from bank deposits and trade receivables. Management monitors ageing and "
                                        "counterparty quality. Liquidity exposure arises chiefly from payables and amounts due to " f"{self.L['owners']}. Management "
                                        "monitors short-term cash forecasts. Financial liabilities have contractual maturities within one year. The Company "
                                        "has no material foreign currency or variable-rate borrowing exposure.").replace("The Company", f"The {self.L['noun']}"), "nt")]
            if block:
                foot = (self.data.get("note_footnotes") or {}).get(h)
                if foot:  # the accountant's footnote to the note (AFIT, 29 Nov 2026)
                    block.append(self.P(escape(foot).replace("\n", "<br/>"), "fn"))
                out.append(KeepTogether(block))
        return out + [_flowable_mark(_toc="notes_end")]

    def revenue_by_nature(self, accounts: list[dict], lines: list[tuple]) -> list[tuple]:
        """Revenue by its nature (AFIT, 28 Nov 2026): each revenue account under the description last year's statements
        gave it (e.g. "Sale of goods", "Rendering of services"), accounts of one nature added together; an account
        last year's statements don't describe keeps its own name."""
        nature = self.data.get("revenue_nature") or {}
        if not nature:
            return lines
        out: dict[str, list] = {}
        for ln, (name, cy, py) in zip(accounts, lines):
            label = nature.get(str(ln.get("code"))) or name
            row = out.setdefault(label, [ZERO, None])
            row[0] += cy
            if py is not None:
                row[1] = (row[1] or ZERO) + py
        return [(label, cy, py) for label, (cy, py) in out.items()]

    def cash_equivalents_table(self) -> list:
        """The cash note's second part (AFIT, 28 Nov 2026): cash and cash equivalents as the statement of cash flows has
        them - cash and bank balances less bank overdrafts (which are in short-term borrowings) - so the note agrees with
        the cash flow statement's closing balance."""
        from reportlab.platypus import Spacer

        cf = self.dp.get("cash_flows") or {}
        parts = cf.get("cash_components")
        if not cf.get("available") or not parts:
            return []
        hc = self.has_comp
        od_note = self.notes.get("borrowings_current")
        rows = [("Cash and bank balances", _d(parts["cash"]), _d(parts["cash_comparative"]) if hc else None),
                (f"Bank overdrafts (Note {od_note})" if od_note and (parts["overdraft"] or parts["overdraft_comparative"]) else "Bank overdrafts",
                 -_d(parts["overdraft"]), -_d(parts["overdraft_comparative"]) if hc else None)]
        total = (_d(cf["closing_cash"]), _d(cf["opening_cash"]) if hc else None)
        return [Spacer(1, 6), self.P("For the purpose of the statement of cash flows, the year end cash and cash equivalents comprise the following:", "nt"),
                self.note_table(rows, total)]

    def tax_note(self, no):
        from reportlab.platypus import Spacer

        row = next((x for x in (self.fin.get("pl") or {}).get("rows") or [] if x["heading"] == "income_tax_expense"), None)
        lines = row["lines"] if row else []
        dfr = [ln for ln in lines if re.search(r"deferred", ln.get("name") or "", re.I)]
        cur_lines = [ln for ln in lines if ln not in dfr]

        def tot(ls, which):
            return sum((_d(ln.get(which)) for ln in ls), ZERO)

        body = [("Current tax expense", tot(cur_lines, "amount"), tot(cur_lines, "comparative") if self.has_comp else None),
                ("Deferred tax expense", tot(dfr, "amount"), tot(dfr, "comparative") if self.has_comp else None)]
        block = [self.note_head(no, "Income tax"), self.note_table(body, (tot(lines, "amount"), tot(lines, "comparative") if self.has_comp else None))]
        rec = self._tax_rec()
        if rec:
            if self.has_comp:  # with last year's figures (28 Nov 2026)
                prior = (self.data.get("prior_tax_rec") or {}).get("lines") or []
                comp = (self.fin.get("pl") or {}).get("comparative") or {}
                computed = {"pbt": _d(comp["pbt"]) if comp.get("pbt") is not None else None, "rate": rec.get("rate"),
                            "current": tot(cur_lines, "comparative"), "deferred": tot(dfr, "comparative")}
                rec_rows = tax_rec_comparatives(rec["rows"], prior, computed)
                cols = self.years()
            else:
                rec_rows = [(x["label"], _d(x["amount"]), None, {"subtotal": "sub", "total": "total"}.get(x.get("kind") or "")) for x in rec["rows"]]
                cols = [self.cy]
            kinds = {i: k for i, (_, _, _, k) in enumerate(rec_rows) if k}
            block += [Spacer(1, 6), self.P("Reconciliation to accounting profit", "sub"),
                      self.note_table([(lb, cy, py) for lb, cy, py, _ in rec_rows], header=True, cols=cols, kinds=kinds, keep_nil=True)]
        text = (self.data.get("note_text") or {}).get("tax") or \
            "Current tax is based on the taxable income worked out under the Inland Revenue Act No. 24 of 2017."
        return block + [Spacer(1, 4), self.P(escape(text), "nt")]

    def related_note(self, no, text):
        """Related party disclosures in the firm's recommended format (AFIT, 29 Nov 2026): transactions with the
        directors, outstanding balances, key management compensation - then the stated capital."""
        rp = next((x for x in self.dp.get("notes") or [] if x.get("key") == "related"), None)
        if rp and rp.get("sections"):
            from reportlab.platypus import Spacer

            out = [self.note_head(no, "Related party disclosures")]
            for i, sec in enumerate(rp["sections"], start=1):
                if i > 1:
                    out.append(Spacer(1, 7))
                out.append(self.P(escape(f"{no}.{i} {sec['title']}"), "sub"))
                if sec.get("key") == "transactions" and rp.get("text"):
                    out.append(self.P(escape(rp["text"]), "nt"))
                elif sec.get("text"):
                    out.append(self.P(escape(sec["text"]), "nt"))
                out.append(self.note_table([(x["label"], _d(x["amount"]) if x["amount"] is not None else None,
                                             _d(x["comparative"]) if x["comparative"] is not None else None) for x in sec["rows"]]))
            return out
        amt, hc = self._bs, self.has_comp
        rows = []
        if self._has("shareholder_current_account"):
            rows.append((self.L["owner_balance"], amt("shareholder_current_account"), amt("shareholder_current_account", "comparative") if hc else None))
        kmp = [ln for row in (self.fin.get("pl") or {}).get("rows") or [] if row["kind"] == "expense" for ln in row["lines"]
               if DIRECTOR.search(ln.get("name") or "")]
        if kmp:
            rows.append(("Key management compensation", sum((_d(ln["amount"]) for ln in kmp), ZERO),
                         sum((_d(ln.get("comparative")) for ln in kmp), ZERO) if hc else None))
        return [self.note_head(no, "Related party disclosures")] + ([self.note_table(rows)] if rows else []) + \
            [self.P(text("related", self.L["related_text"]), "nt")]

    def ppe_fixed(self, classes: list[tuple[str, dict]], opening_at: str):
        """The PPE note in its fixed format (AFIT, 9 Dec 2026; skills/ppe-note in local-tax-ai): one column per asset class
        and the total; at last year's end (cost, accumulated depreciation, net book amount), the year's movement (opening
        net book value, additions, disposals when there were any, depreciation charge, closing net book amount) and at this
        year's end. classes: (label, {open_cost, open_acc, add, disp_cost, disp_acc, charge, close_cost, close_acc}) with
        the accumulated depreciation as positive amounts. Every row is shown, Nil or not; the net book amounts shaded."""
        from reportlab.platypus import Spacer

        # Every category the PPE section shows (AFIT, 9 Dec 2026), the total after them; more than seven columns are set
        # out in several tables of up to six categories, the total in the last.
        totals = ("Total", {k: sum((_d(x[1].get(k)) for x in classes), ZERO) for k in ("open_cost", "open_acc", "add", "disp_cost", "disp_acc",
                                                                                      "charge", "close_cost", "close_acc")})
        cols = classes + ([totals] if len(classes) > 1 else [])
        chunks = [cols] if len(cols) <= 7 else [cols[i:i + 6] for i in range(0, len(cols), 6)]
        with_disposals = any(_d(x["disp_cost"]) - _d(x["disp_acc"]) for _, x in classes)
        out = []
        for chunk in chunks:
            out += ([Spacer(1, 10)] if out else []) + [self._ppe_table(chunk, opening_at, with_disposals)]
        return out  # flowables: the tables

    def _ppe_table(self, cols: list[tuple[str, dict]], opening_at: str, with_disposals: bool):
        from reportlab.platypus import Table, TableStyle

        c, mm = self.colors, self.mm

        def vals(fn):
            return [r(_d(fn({k: _d(v) for k, v in x.items()}))) for _, x in cols]

        rows, kinds = [], {}

        def add(label, values=None, kind="line"):
            kinds[len(rows)] = kind
            rows.append(["", self.P(f"<b>{escape(label)}</b>" if kind in ("head", "net") else escape(label), "cell")] + (values or [""] * len(cols)))

        add(f"At {opening_at}", kind="head")
        add("Cost", vals(lambda x: x["open_cost"]))
        add("Accumulated depreciation", vals(lambda x: -x["open_acc"]))
        add("Net book amount", vals(lambda x: x["open_cost"] - x["open_acc"]), "net")
        add(f"Year ended {self.ye_text}", kind="head")
        add("Opening net book value", vals(lambda x: x["open_cost"] - x["open_acc"]))
        add("Additions", vals(lambda x: x["add"]))
        if with_disposals:
            add("Disposals", vals(lambda x: -(x["disp_cost"] - x["disp_acc"])))
        add("Depreciation charge", vals(lambda x: -x["charge"]))
        add("Closing net book amount", vals(lambda x: x["close_cost"] - x["close_acc"]), "net")
        add(f"At {self.ye_text}", kind="head")
        add("Cost", vals(lambda x: x["close_cost"]))
        add("Accumulated depreciation", vals(lambda x: -x["close_acc"]))
        add("Net book amount", vals(lambda x: x["close_cost"] - x["close_acc"]), "net")
        # two-line class headings, broken before the last word: "Land &" over "buildings" (as the format has them)
        two = lambda s: "<br/>".join(escape(x) for x in s.rsplit(" ", 1)) if len(s) > 9 and " " in s else escape(s)  # noqa: E731
        header = ["", ""] + [self.P(two(n), "cellhc") for n, _ in cols]
        size = 8.5 if len(cols) <= 6 else 7.5
        # the net book amounts shaded grey, as every other highlight in the financial statements (AFIT, 9 Dec 2026)
        style = [("FONTSIZE", (0, 0), (-1, -1), size), ("ALIGN", (2, 0), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                 ("TOPPADDING", (0, 0), (-1, -1), 1.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6), ("BOTTOMPADDING", (0, 0), (-1, 0), 8),
                 ("LINEBELOW", (2, 0), (-1, 0), 0.7, c.black)]
        for i, kind in kinds.items():
            if kind == "head":
                style += [("TOPPADDING", (0, i + 1), (-1, i + 1), 10), ("BOTTOMPADDING", (0, i + 1), (-1, i + 1), 5)]
            if kind == "net":
                style += [("FONTNAME", (2, i + 1), (-1, i + 1), "Helvetica-Bold"), ("BACKGROUND", (1, i + 1), (-1, i + 1), c.HexColor(GREY)),
                          ("TOPPADDING", (0, i + 1), (-1, i + 1), 3), ("BOTTOMPADDING", (0, i + 1), (-1, i + 1), 3)]
        width = min(25.0, 118.0 / len(cols))
        t = Table([header] + rows, colWidths=[4 * mm, (166 - width * len(cols)) * mm] + [width * mm] * len(cols), hAlign="LEFT")
        t.setStyle(TableStyle(style))
        return t

    def ppe_schedule_note(self):
        """The PPE note from the depreciation schedule (AFIT, 24 Nov 2026), by category, in the fixed format (9 Dec 2026).
        The categories and figures are the PPE section's, as the screen shows them (AFIT, 9 Dec 2026), approved or not;
        once approved, its closing balances are checked against the trial balance."""
        from reportlab.platypus import KeepTogether

        sched = self.ppe.get("schedule") or {}
        cats = sched.get("categories") or []
        if not sched.get("available") or not cats:
            return None
        start = date.fromisoformat(sched["start"]) - timedelta(days=1)
        classes = [(x["label"], {"open_cost": x["cost"]["opening"], "open_acc": x["accumulated"]["opening"], "add": x["cost"]["additions"],
                                 "disp_cost": x["cost"]["disposals"], "disp_acc": x["accumulated"]["disposals"], "charge": x["accumulated"]["charge"],
                                 "close_cost": x["cost"]["closing"], "close_acc": x["accumulated"]["closing"]}) for x in cats]
        tables = self.ppe_fixed(classes, _long(start))
        rates = "; ".join(f"{x['label']} {_d(x['rate']) * 100:g}% {'reducing balance' if x['method'] == 'reducing_balance' else 'straight-line'}"
                          for x in cats if _d(x["rate"]))
        return tables[:-1] + [KeepTogether([tables[-1], self.P(escape(f"Depreciation is charged monthly at: {rates}. " + (sched.get("convention") or "")), "nt")])]

    def ppe_note(self, v):
        """The PPE note from the PPE accounts (cost accounts and their accumulated depreciation accounts), by class, in the
        fixed format (9 Dec 2026); without last year's balances the year's movement carries the whole balance (nil
        opening balances). None when the accounts can't be paired into classes."""
        classes: dict[str, dict] = {}
        # The classes are the asset categories (AFIT, 28 Nov 2026): last year's, once last year's statements are read,
        # each account in the category and role the PPE section gives it; by the account's name only without them.
        cats = {a["code"]: a for a in self.ppe.get("accounts") or [] if a.get("category")}
        labels = {p["key"]: p["label"] for p in self.ppe.get("policy") or []}
        for ln in v["lines"]:
            name = ln["name"]
            a = cats.get(str(ln.get("code")))
            if a:
                dep, key = a.get("role") == "accumulated", labels.get(a["category"], a["category"])
            else:
                dep = bool(re.search(r"accum|acc\.|depreciation|provision for dep", name, re.I))
                key = re.sub(r"(?i)\b(accumulated|acc\.?|provision for|depreciation|at cost|cost|on|of|-|–|\(|\))\b", " ", name)
                key = " ".join(re.sub(r"[^A-Za-z& ]", " ", key).split()).capitalize() or "Other"
            k = classes.setdefault(key, {"cost": ZERO, "dep": ZERO, "cost_p": ZERO, "dep_p": ZERO})
            k["dep" if dep else "cost"] += _d(ln["amount"])
            if self.has_comp:
                k["dep_p" if dep else "cost_p"] += _d(ln.get("comparative"))
        if not classes:
            return None
        out = []
        for name, k in classes.items():
            acc, acc_p = -k["dep"], -k["dep_p"]  # accumulated depreciation as a positive amount
            moved = k["cost"] - k["cost_p"]
            out.append((name, {"open_cost": k["cost_p"], "open_acc": acc_p, "add": max(moved, ZERO), "disp_cost": max(-moved, ZERO),
                               "disp_acc": ZERO, "charge": acc - acc_p, "close_cost": k["cost"], "close_acc": acc}))
        prior_end = self.ye.replace(year=self.ye.year - 1, day=min(self.ye.day, 28) if self.ye.month == 2 else self.ye.day) if self.ye else None
        return self.ppe_fixed(out, _long(prior_end) if prior_end else "the start of the year")

    # --- the income statement on its own: AFIT's sole proprietor format --------------------------------------------
    def proprietor(self):
        from reportlab.platypus import Table, TableStyle

        c, mm = self.colors, self.mm
        pl = self.fin.get("pl") or {}
        rows_by = {row["heading"]: row for row in pl.get("rows") or []}
        years = self.years()
        hc = len(years) > 1
        data = [["", self._period()] + [""] * (len(years) - 1), [""] + years]
        last = len(years)
        style = [("FONTNAME", (0, 0), (-1, 1), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                 ("SPAN", (1, 0), (last, 0)), ("ALIGN", (1, 0), (last, 0), "CENTER"), ("LINEBELOW", (1, 0), (last, 0), 0.7, c.black),
                 ("BACKGROUND", (1, 1), (1, -1), c.HexColor(GREY)), ("TOPPADDING", (0, 0), (-1, -1), 2.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.6),
                 ("ALIGN", (1, 1), (-1, 1), "CENTER"), ("BOTTOMPADDING", (0, 1), (-1, 1), 12)]

        def add(label, cy=None, py=None, kind="line"):
            if kind == "line" and _all_nil([cy, py]):
                return  # Nil in every column (AFIT, 29 Nov 2026)
            i = len(data)
            if kind == "head":
                style.append(("TOPPADDING", (0, i), (-1, i), 12))
            cells = [r(cy)] + ([r(py)] if hc else []) if kind != "head" else [""] * len(years)
            big = kind in ("big", "net")
            if big:
                label_p = self.P(f"<font size=10><b>{escape(label)}</b></font>", "cell")
            else:
                label_p = self.P("&nbsp;" * 6 + escape(label) if kind == "line" else f"<b>{escape(label)}</b>", "cell")
            data.append([label_p] + cells)
            if kind in ("total", "big", "net"):
                style.extend([("FONTNAME", (1, i), (-1, i), "Helvetica-Bold"), ("LINEABOVE", (1, i), (-1, i), 0.7, c.black)])
            if big:
                style.extend([("FONTSIZE", (1, i), (-1, i), 9.5), ("TOPPADDING", (0, i), (-1, i), 7), ("BOTTOMPADDING", (0, i), (-1, i), 7)])
            if kind == "net":
                style.append(("LINEBELOW", (1, i), (-1, i), 2.2, c.black))

        def section(head, keys, sign, total_label, total_sign):
            lines = [ln for k in keys for ln in (rows_by.get(k) or {}).get("lines") or []]
            if not lines:
                return ZERO, ZERO
            add(head, kind="head")
            for ln in lines:
                add(ln["name"], sign * _d(ln["amount"]), sign * _d(ln.get("comparative")) if hc else None)
            cy = sum((sign * _d(ln["amount"]) for ln in lines), ZERO)
            py = sum((sign * _d(ln.get("comparative")) for ln in lines), ZERO)
            if total_label and (len(lines) > 1 or total_sign < 0):
                add(total_label, total_sign * cy, total_sign * py if hc else None, "total")
            return cy, py

        rev = section("Revenue", ["revenue"], -1, "Total revenue", 1)
        cos = section("Direct expenses", ["cost_of_sales"], 1, "Total direct expenses", -1)
        add("Gross profit / (loss)", rev[0] - cos[0], (rev[1] - cos[1]) if hc else None, "big")
        oth = section("Other income", ["other_income"], -1, "Total other income", 1)
        opx = section("Operating expenses", ["admin_expenses", "distribution_expenses", "finance_costs"], 1, "Total operating expenses", -1)
        net_cy, net_py = rev[0] - cos[0] + oth[0] - opx[0], rev[1] - cos[1] + oth[1] - opx[1]
        tax = section("Income tax", ["income_tax_expense"], 1, "", -1)
        if tax != (ZERO, ZERO):
            net_cy, net_py = net_cy - tax[0], net_py - tax[1]
        add("Net profit / (loss) for the year", net_cy, net_py if hc else None, "net")
        t = Table(data, colWidths=[108 * mm] + [31 * mm] * len(years), hAlign="LEFT")
        t.setStyle(TableStyle(style))
        return [self.P(escape(self.legal), "pname"), self.P("Income Statement", "ptitle"), self.P("Amounts in Sri Lankan rupees (LKR)", "psmall"),
                self.P("", "psmall"), t]

    # --- the document ------------------------------------------------------------------------------------------------
    def story(self):
        if not self.full:
            return self.proprietor()
        out = self.cover() + self.contents()
        if self.with_report:
            out += self.auditor()
        return out + self.income_statement() + self.financial_position() + self.changes_in_equity() + self.cash_flow() + self.policies() + \
            self.notes_pages()

    def section_at(self, page: int) -> tuple[str, int]:
        best = ("", 0)
        for key, start in self.layout.items():
            if start <= page and start >= best[1]:
                best = (key, start)
        return best

    def draw_page(self, canvas, doc):
        mm = self.mm
        canvas.saveState()
        p = doc.page
        if self.dummy:
            canvas.setFont("Helvetica-Bold", 8)
            canvas.setFillColorRGB(0.75, 0.1, 0.1)
            canvas.drawCentredString(105 * mm, 290 * mm, "ILLUSTRATIVE - DUMMY DATA MADE UP FROM A STORY; NOT A CLIENT'S ACCOUNTS")
            canvas.setFillColorRGB(0, 0, 0)
        if not self.full:
            canvas.restoreState()
            return
        sec, start = self.section_at(p)
        if sec == "auditor":
            self.letterhead(canvas, p, cont=p > start)
        elif sec in TITLES:
            canvas.setFont("Helvetica", 8.5)
            canvas.drawRightString(192 * mm, 280 * mm, f"Page {p - OFFSET}")
            canvas.setFont("Helvetica-Bold", 10.5)
            canvas.drawString(20 * mm, 271 * mm, self.name)
            canvas.setFont("Helvetica-Bold", 11)
            # "(contd)" on every page after a statement's or section's first, as the auditor's report does (AFIT, 9 Dec 2026)
            canvas.drawString(20 * mm, 263 * mm, TITLES[sec] + (" (contd)" if p > start else ""))
            if sec != "policies":
                canvas.setFont("Helvetica-Bold", 7.5)
                canvas.drawString(20 * mm, 256 * mm, "(all amounts in Sri Lanka Rupees)")
            if sec in STATEMENTS:
                canvas.setFont("Helvetica", 7.5)
                a, b = self.shown("policies", ""), self.shown("notes_end", "")
                canvas.drawString(20 * mm, 24 * mm, f"The accounting policies and notes on pages {a} to {b} form an integral part of these financial statements.")
                if self.with_report:
                    x, y = self.shown("auditor", ""), self.shown("auditor_end", "")
                    who = "Report of the auditors" if self.report.get("kind") == "audit" else "Compilation report"
                    canvas.drawString(20 * mm, 20.5 * mm, f"{who} on page {x}" if x == y else f"{who} on pages {x} and {y}")
        canvas.restoreState()

    def letterhead(self, canvas, p, cont):
        mm = self.mm
        if LOGO.exists():
            canvas.drawImage(str(LOGO), 20 * mm, 262 * mm, width=38 * mm, height=16 * mm, preserveAspectRatio=True, anchor="sw", mask="auto")
        else:  # the firm's wordmark
            canvas.setFont("Helvetica-Bold", 17)
            canvas.drawString(26 * mm, 268 * mm, "AFIT")
            canvas.setFont("Helvetica", 7.5)
            canvas.drawString(31 * mm, 264.5 * mm, "connects")
        canvas.setFont("Times-Bold", 9.5)
        if self.report.get("kind") == "audit":
            canvas.drawString(20 * mm, 255 * mm, "INDEPENDENT AUDITOR’S REPORT" + (" (CONTD)" if cont else ""))
        elif cont:
            canvas.drawString(20 * mm, 255 * mm, "COMPILATION REPORT (CONTD)")
        canvas.setLineWidth(0.7)
        canvas.line(20 * mm, 31 * mm, 192 * mm, 31 * mm)
        canvas.setFont("Times-Bold", 7)
        canvas.drawString(20 * mm, 28 * mm, FIRM["name"])
        canvas.setFont("Times-Roman", 7)
        for i, line in enumerate(FIRM["lines"]):
            canvas.drawString(20 * mm, (25 - 2.8 * i) * mm, line)
        canvas.setFont("Helvetica", 8.5)
        canvas.drawRightString(192 * mm, (25 - 2.8 * 3) * mm, f"Page {p - OFFSET}")

    def build(self) -> bytes:
        from reportlab.lib.pagesizes import A4
        from reportlab.platypus import SimpleDocTemplate

        report, mm = self, self.mm

        class Doc(SimpleDocTemplate):
            def afterFlowable(self, flowable):
                key = getattr(flowable, "_toc", None)
                if key:
                    report.pages[key] = self.page
                sec = getattr(flowable, "_sec", None)
                if sec and sec not in report.starts:
                    report.starts[sec] = self.page

        top, bottom = (50 * mm, 34 * mm) if self.full else (22 * mm, 18 * mm)
        buf = io.BytesIO()
        for _ in range(2):  # the first pass finds each part's page for the contents, the headers and the footers
            self.starts = {}
            buf = io.BytesIO()
            Doc(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=18 * mm, topMargin=top, bottomMargin=bottom,
                title=f"{self.legal} - {'Financial statements' if self.full else 'Income statement'}", author="TASKO Local Tax workflow").build(
                self.story(), onFirstPage=self.draw_page, onLaterPages=self.draw_page)
            self.layout = dict(self.starts)
        return buf.getvalue()


def render(st: dict) -> bytes:
    """The financial statements as a PDF in AFIT's house format (the full set, or the income statement on its own)."""
    return _Report(st).build()


# The notes' titles as the document shows them, for the footnote boxes on the screen (AFIT, 29 Nov 2026).
SPECIAL_TITLES = {"pbt": "Profit before tax", "tax": "Income tax", "commitments": "Commitments", "contingencies": "Contingent liabilities",
                  "events": "Events after the reporting period", "related": "Related party disclosures", "risk": "Financial risk management"}


def document_notes(st: dict) -> list[dict]:
    """The numbered notes of the financial statements: [{key, no, title}], each a place for the accountant's footnote."""
    from .engine import fs as FS

    if (st.get("financials") or {}).get("kind") != "company" or not st.get("statements"):
        return []
    try:
        rep = _Report(st)
    except Exception:  # noqa: BLE001 - the screen works without the boxes
        return []
    if not rep.full:
        return []
    seen, out = set(), []
    for key, no in sorted(rep.notes.items(), key=lambda kv: kv[1]):
        if no in seen:  # the directors' balance shares the related party note's number
            continue
        seen.add(no)
        out.append({"key": key, "no": no, "title": SPECIAL_TITLES.get(key) or FS.HEADINGS.get(key, ("", key))[1]})
    return out
