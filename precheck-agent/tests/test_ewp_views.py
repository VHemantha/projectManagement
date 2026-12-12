"""The electronic workpapers as web views (AFIT, 12 Dec 2026): each workpaper laid out as its sheet, its empty rows open
for a person to fill, the sheet's own sums and variances as formulas the screen works out - and what is entered goes into
the workbook's input cells, never a formula."""
import base64
import re
from decimal import Decimal

import pytest

from precheck_agent.ewp import catalogue as C
from precheck_agent.ewp import xlsm
from precheck_agent.ewp.run import apply_request, views_request

from .test_ewp import run, tmc  # noqa: F401 - the fixture

def evaluate(expr, sheet, values, formulas, gst=1, depth=0):
    """The screen's formula language, in Python: cell references (Sheet!A1), SUM(A1:A9), IF, ROUND, ABS, LEFT, OR."""
    assert depth < 40, expr

    def cell(s, c):
        key = f"{s}!{c}"
        if key in formulas:
            return evaluate(formulas[key], s, values, formulas, gst, depth + 1)
        v = values.get(key)
        if v in (None, ""):
            return 0
        try:
            return float(v)
        except (TypeError, ValueError):
            return v

    token = re.compile(r"(?:'?([A-Za-z0-9 .]+)'?!)?\b([A-Z]{1,2})(\d+)(?::([A-Z]{1,2})(\d+))?\b")

    def sub(m):
        if m.group(2) in ("IF", "OR") and not m.group(3):
            return m.group(0)
        s = m.group(1) or sheet
        if not m.group(4):
            return f"_c({s!r},{m.group(2) + m.group(3)!r})"
        c0, r0, c1, r1 = m.group(2), int(m.group(3)), m.group(4), int(m.group(5))
        cols = [chr(x) for x in range(ord(c0), ord(c1) + 1)]
        return "[" + ",".join(f"_c({s!r},{c + str(r)!r})" for c in cols for r in range(r0, r1 + 1)) + "]"

    py = token.sub(sub, expr)
    py = py.replace("<>", "!=").replace("=", "==").replace("!==", "!=").replace("<==", "<=").replace(">==", ">=")
    env = {"_c": cell, "SUM": lambda xs: sum(x for x in xs if isinstance(x, (int, float))), "ROUND": lambda x, n: round(x, int(n)), "ABS": abs,
           "IF": lambda c, a, b: a if c else b, "OR": lambda *xs: any(xs), "LEFT": lambda s, n: str(s)[: int(n)], "gst": gst}
    return eval(py, env)  # noqa: S307 - a test of our own formulas


def values_of(g):
    return {f"{f['sheet']}!{f['cell']}": f["value"] for f in g["fields"]}


def all_formulas(views):
    return {f"{v['sheet']}!{c}": e for v in views for c, e in v["formulas"].items()}


def test_every_workpaper_has_its_view_laid_out_as_its_sheet(tmc):  # noqa: F811
    g = run(tmc)["gst"]
    views = {v["key"]: v for v in g["views"]}
    assert set(views) == {"B1", "F1.1", "M1", "Q1", "Q3a", "S2", "T2", "V1", "V2", "V5", "D1"}
    assert {v["group"] for v in g["views"]} <= {"Summary", "Assets", "Liabilities", "Equity", "Income", "Expenses", "Journals"}
    fields = {(f["sheet"], f["cell"]): f for f in g["fields"]}
    template = C.TEMPLATE.read_bytes()
    for v in g["views"]:
        formula_cells = xlsm.formula_cells(template, "F1.1" if v["sheet"].startswith("F1.") else v["sheet"])
        for b in v["blocks"]:
            cells = [r["cell"] for r in b.get("rows", []) if b["type"] == "lines"]
            if b["type"] == "table":
                cells += [f"{c['col']}{r['r']}" for r in b["rows"] for c in b["columns"] if c["input"] and not (r["label"] and c is b["columns"][0])]
            for cell in cells:
                if cell in v["formulas"] or cell in v.get("locked", {}):
                    assert cell in formula_cells or cell in v["formulas"], (v["key"], cell)
                    continue
                # every input the view shows is a field the person can fill - never one of the template's formulas
                assert (v["sheet"], cell) in fields, (v["key"], cell)
                assert cell not in formula_cells or fields[(v["sheet"], cell)]["editable"] is False, (v["key"], cell)
    # the empty rows of a table are open to a person: M1's creditors, T2's further interest lines
    slot = fields[("M1", "B27")]
    assert slot["status"] == "empty" and slot["editable"] and slot["value"] is None
    assert fields[("T2", "G20")]["status"] == "empty"
    # the template's own descriptions on Q3a are shown as it writes them, and stay locked
    assert views["Q3a"]["locked"]["D24"] == "Terminal tax payment 2025 tax year" and ("Q3a", "D25") not in fields


def test_the_views_reconcile_as_the_agent_did(tmc):  # noqa: F811
    g = run(tmc)["gst"]
    views = {v["key"]: v for v in g["views"]}
    values, formulas = values_of(g), all_formulas(g["views"])

    def recon(key, i=0):
        r = views[key]["recons"][i]
        wp = evaluate(r["workpaper"], views[key]["sheet"], values, formulas)
        gl = evaluate(r["gl"], views[key]["sheet"], values, formulas) if r["gl"] else None
        return round(wp, 2), (round(gl, 2) if gl is not None else None)

    # V5: net fees charged 3,847.62 against the ledger's 3,913.61, as the agent's check
    assert recon("V5") == (3847.62, 3913.61)
    # F1.1: statement balance +/- unprocessed items, as the agent's check; the GL from B1
    chk = next(c for c in g["checks"] if c["wp"] == "F1.1")
    wp, gl = recon("F1.1")
    assert (Decimal(str(wp)), Decimal(str(gl))) == (Decimal(chk["workpaper"]), Decimal(chk["ledger"]))
    # T2: interest received gross against the ledger (credit -)
    assert recon("T2")[1] == -15653.65 and recon("T2")[0] == round(-sum(float(values.get(f"T2!G{r}") or 0) for r in range(17, 57)), 2)
    # M1: the posted amount (payable +) makes the workpaper balance agree with the ledger
    assert recon("M1") == (543.61, 543.61)  # a debit balance in accounts payable: no creditors were listed
    # D1: the proposed journals balance
    assert evaluate("J32", "D1", values, formulas) == 0


def test_a_figure_entered_in_an_empty_row_goes_into_the_workbook(tmc):  # noqa: F811
    final = run(tmc)
    out = apply_request(final["workbook_b64"], [{"sheet": "M1", "cell": "I27", "value": 1150.0, "kind": "money"},
                                                {"sheet": "M1", "cell": "B27", "value": "Power - March invoice", "kind": "text"}])
    assert out["refused"] == []
    book = base64.b64decode(out["workbook_b64"])
    assert xlsm.read(book, "M1", ["I27", "B27", "J27"]) == {"I27": 1150.0, "B27": "Power - March invoice",
                                                           "J27": xlsm.read(base64.b64decode(final["workbook_b64"]), "M1", ["J27"])["J27"]}


def test_a_run_finished_before_the_views_gets_them(tmc):  # noqa: F811
    g = run(tmc)["gst"]
    old = {k: v for k, v in g.items() if k != "views"}
    old["fields"] = [f for f in g["fields"] if f["status"] != "empty"]
    out = views_request(old)
    assert out["error"] == "" and {v["key"] for v in out["views"]} == {v["key"] for v in g["views"]}
    assert len(out["fields"]) == len(g["fields"])


@pytest.mark.parametrize("selected", [["V5"], ["T2", "Q1"]])
def test_only_the_chosen_workpapers_get_views(tmc, selected):  # noqa: F811
    g = run(tmc, workpapers=selected)["gst"]
    assert {v["key"] for v in g["views"]} == set(selected)
