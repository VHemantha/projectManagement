"""The financial statements of Team 3 > Local cards (AFIT, 29 Nov 2026):
1. the related party note no longer shows the stated capital;
2. a row Nil in every column is left out - but in the statement of changes in equity, Other comprehensive income and
   the reconciliation to accounting profit;
3. no figure is left blank: it is "Nil";
4. a footnote under any note.
Checked on the Word file, which is the PDF's own content converted."""
import io

import docx
import pytest

from .test_api import api, world  # noqa: F401 - the fixture
from .test_tax_adjust_related import load

pytestmark = pytest.mark.django_db


def fs(c, url):
    d = docx.Document(io.BytesIO(c.get(url + "export/fs.docx").content))
    paras = [p.text for p in d.paragraphs]
    rows = [[cell.text.strip() for cell in row.cells] for t in d.tables for row in t.rows]
    return paras, rows


def test_nil_rows_go_blank_figures_say_nil_and_the_stated_capital_leaves_the_related_party_note(world):  # noqa: F811
    c = api(world.pat)
    load(c, world.url)
    paras, rows = fs(c, world.url)
    labels = [r[0] or (r[1] if len(r) > 1 else "") for r in rows]
    flat = [" | ".join(r) for r in rows]
    # 2. Nil in every column: cost of sales and the income tax expense leave the income statement ...
    assert not any(r[0] == "Cost of sales" for r in rows)
    assert not any(r[0] == "Income tax expense" for r in rows)
    # ... and the investing activities (Nil) with their heading leave the cash flow statement
    assert not any(r[0] == "Investing activities" for r in rows)
    # ... but the PPE note keeps its fixed rows, Nil or not (AFIT, 9 Dec 2026): Additions stays, Disposals only when there are some
    assert any("Additions" in r for r in rows) and not any(any("Disposals" in x for x in r) for r in rows)
    # but Other comprehensive income stays, and so does the statement of changes in equity's Nil row
    assert any(r[0] == "Other comprehensive income" for r in rows)
    assert sum(1 for r in rows if r[0] == "Profit for the year" and "Nil" in r) >= 1  # the SOCE's stated capital column
    # the reconciliation keeps its Nil lines; 3. its blank prior-year figures now say Nil
    rec = next(r for r in rows if r[1:2] == ["Tax effect of disallowable expenses"] or r[0] == "Tax effect of disallowable expenses")
    assert rec[-1] == "Nil", rec
    # 1. the related party note: transactions, balances, key management - no stated capital
    assert any("Related party disclosures" in x for x in labels + flat)
    assert not any(".4 Stated capital" in p for p in paras)
    assert not any("Stated capital" in x for r in rows for x in r if "Related" in " ".join(r))
    # the statement of financial position no longer points the stated capital to the related party note
    sc = next(r for r in rows if r[0] == "Stated capital")
    assert sc[1] == "", sc


def test_a_footnote_under_a_note(world):  # noqa: F811
    c = api(world.pat)
    st = load(c, world.url)
    notes = {d["key"]: d for d in st["document_notes"]}
    assert {"revenue", "admin_expenses", "pbt", "tax", "related", "risk"} <= set(notes)
    assert len({d["no"] for d in st["document_notes"]}) == len(st["document_notes"])  # one box per numbered note
    st = c.patch(world.url, {"data": {"note_footnotes": {"admin_expenses": "Rent includes the warehouse lease.", "risk": ""}}}, format="json").data
    assert st["engagement"]["data"]["note_footnotes"] == {"admin_expenses": "Rent includes the warehouse lease."}
    paras, _ = fs(c, world.url)
    assert "Rent includes the warehouse lease." in paras
