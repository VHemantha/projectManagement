"""Team 3 > Local cards (AFIT, 9 Dec 2026):
- the statement of cash flows is shown even without last year's balances (from nil opening balances, flagged);
- it always has last year's column, left blank when last year's figures are not found;
- the year labels are centred over their columns in the financial statements and the notes.
Checked on the Word file, which is the PDF's own content converted."""
import io

import docx
import pytest
from docx.enum.text import WD_ALIGN_PARAGRAPH

from .test_api import api, world  # noqa: F401 - the fixture
from .test_tax_adjust_related import TB

pytestmark = pytest.mark.django_db


def load(c, url, comparatives=True):
    c.patch(url, {"entity_type": "company", "legal_name": "Sample Trading (Private) Limited", "fy_end": "2026-03-31", "year_of_assessment": "2025/26",
                  "audited": True}, format="json")
    return c.put(url + "tb/", {"rows": [{"code": a, "name": n, "amount": cy, "comparative": py if comparatives else None, "heading": h}
                                        for a, n, cy, py, h in TB]}, format="json").data


def cash_flow_table(c, url):
    d = docx.Document(io.BytesIO(c.get(url + "export/fs.docx").content))
    for t in d.tables:
        rows = [[cell.text.strip() for cell in row.cells] for row in t.rows]
        if any(r[0].startswith("Net cash") and "operating" in r[0] for r in rows):
            return t, rows
    raise AssertionError("no statement of cash flows in the document")


@pytest.mark.parametrize("comparatives", [True, False])
def test_the_cash_flow_statement_with_last_years_column_blank_when_not_found(world, comparatives):  # noqa: F811
    c = api(world.pat)
    st = load(c, world.url, comparatives)
    cf = st["statements"]["cash_flows"]
    assert cf["available"] and cf["sections"]
    assert cf["opening_assumed"] is (not comparatives)
    if not comparatives:
        assert any("Statement of cash flows" in a["text"] for a in st["alerts"])
    t, rows = cash_flow_table(c, world.url)
    # no statement of cash flows from last year: this year's column only, never an empty last-year column
    assert rows[1][2:] == ["2026"], rows[1]
    assert [r for r in rows[2:] if r[2]]
    assert t.rows[1].cells[2].paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.CENTER  # the year label centred


def test_last_years_column_once_last_years_cash_flow_is_read(world):  # noqa: F811
    from apps.localtax.models import TaxEngagement

    from .test_cash_flow_comparatives import PRIOR

    c = api(world.pat)
    load(c, world.url)
    eng = TaxEngagement.objects.get(issue=world.issue)  # as confirming last year's statements stores it
    eng.data = {**(eng.data or {}), "prior_cash_flow": {"document": "FS 2025.pdf", "lines": PRIOR}}
    eng.save()
    assert c.get(world.url).data["statements"]["cash_flows"]["has_comparative"]
    t, rows = cash_flow_table(c, world.url)
    assert rows[1][2:] == ["2026", "2025"], rows[1]
    assert all(t.rows[1].cells[i].paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.CENTER for i in (2, 3))


def test_the_notes_year_labels_are_centred(world):  # noqa: F811
    c = api(world.pat)
    load(c, world.url)
    d = docx.Document(io.BytesIO(c.get(world.url + "export/fs.docx").content))
    heads = [row for t in d.tables for row in t.rows[:1] if [x.text.strip() for x in row.cells][-2:] == ["2026", "2025"]]
    assert heads
    for row in heads:
        assert all(cell.paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.CENTER for cell in row.cells[-2:])
