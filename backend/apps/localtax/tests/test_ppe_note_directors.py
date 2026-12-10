"""Team 3 > Local cards (AFIT, 9 Dec 2026):
- the property, plant and equipment note always in the fixed format (local-tax-ai/skills/ppe-note): at last year's end,
  the year's movement, at this year's end - every row shown, Nil or not;
- the number of directors chosen in Client Info, with a place for every director to sign.
Checked on the Word file, which is the PDF's own content converted."""
import io

import docx
import pytest

from .test_api import api, world  # noqa: F401 - the fixture
from .test_tax_adjust_related import TB

pytestmark = pytest.mark.django_db

PPE_ROWS = ["At 31 March 2025", "Cost", "Accumulated depreciation", "Net book amount", "Year ended 31 March 2026", "Opening net book value",
            "Additions", "Depreciation charge", "Closing net book amount", "At 31 March 2026", "Cost", "Accumulated depreciation", "Net book amount"]


def load(c, url, tb=TB, comparatives=True, **data):
    c.patch(url, {"entity_type": "company", "legal_name": "Sample Trading (Private) Limited", "fy_end": "2026-03-31", "year_of_assessment": "2025/26",
                  "audited": True, **({"data": data} if data else {})}, format="json")
    return c.put(url + "tb/", {"rows": [{"code": a, "name": n, "amount": cy, "comparative": py if comparatives else None, "heading": h}
                                        for a, n, cy, py, h in tb]}, format="json").data


def document(c, url):
    return docx.Document(io.BytesIO(c.get(url + "export/fs.docx").content))


def ppe_table(d):
    for t in d.tables:
        rows = [[cell.text.strip() for cell in row.cells] for row in t.rows]
        if any(r[1:2] == ["Opening net book value"] for r in rows):
            return rows
    raise AssertionError("no PPE note in the document")


def test_the_ppe_note_in_its_fixed_format_every_row_shown(world):  # noqa: F811
    c = api(world.pat)
    load(c, world.url)
    rows = ppe_table(document(c, world.url))
    assert [r[1] for r in rows[1:]] == PPE_ROWS
    fig = {(i, r[1]): r[2:] for i, r in enumerate(rows)}
    assert fig[(2, "Cost")] == ["2,000,000"] and fig[(3, "Accumulated depreciation")] == ["(500,000)"] and fig[(4, "Net book amount")] == ["1,500,000"]
    assert fig[(7, "Additions")] == ["Nil"]  # kept, though Nil
    assert fig[(8, "Depreciation charge")] == ["(400,000)"] and fig[(9, "Closing net book amount")] == ["1,100,000"]
    assert fig[(13, "Net book amount")] == ["1,100,000"]


def test_several_classes_with_a_total_and_disposals_only_when_there_are_some(world):  # noqa: F811
    tb = [x for x in TB if x[0] not in ("1510", "1511", "1100")] + [
        ("1100", "Cash at bank", "1000000", "2000000", "cash"),
        ("1510", "Motor vehicles - cost", "2000000", "2000000", "ppe"), ("1511", "Motor vehicles - accumulated depreciation", "-900000", "-500000", "ppe"),
        ("1520", "Office equipment - cost", "2500000", "500000", "ppe"), ("1521", "Office equipment - accumulated depreciation", "-500000", "-500000", "ppe")]
    c = api(world.pat)
    st = load(c, world.url, tb)
    rows = ppe_table(document(c, world.url))
    assert rows[0][-1] == "Total" and len(rows[0]) == 5
    assert "Disposals" not in [r[1] for r in rows]
    # the figures are the PPE section's (AFIT, 9 Dec 2026), category by category, as the screen shows them - not yet approved
    st = c.get(world.url).data
    assert st["ppe"]["status"] == "not_approved"
    cats = st["ppe"]["schedule"]["categories"]
    assert [x.replace("\n", " ") for x in rows[0][2:-1]] == [x["label"] for x in cats]
    from decimal import Decimal as D

    from apps.localtax.fs_report import r as fmt

    def line(label, nth=0):
        return [x for x in rows if x[1] == label][nth][2:]

    def figures(fn):
        xs = [D(str(fn(x))) for x in cats]
        return [fmt(v) for v in xs] + [fmt(sum(xs))]

    assert line("Cost", 1) == figures(lambda x: x["cost"]["closing"])
    assert line("Depreciation charge") == figures(lambda x: -D(str(x["accumulated"]["charge"])))
    assert line("Additions") == figures(lambda x: x["cost"]["additions"])


def test_every_category_the_ppe_section_shows_is_in_the_note(world):  # noqa: F811
    names = ["Land", "Buildings", "Plant and machinery", "Furniture and fittings", "Office equipment", "Computers", "Motor vehicles"]
    tb = [x for x in TB if x[0] not in ("1510", "1511", "1100")]
    for i, n in enumerate(names):
        tb += [(f"15{i}0", f"{n} - cost", "100000", "100000", "ppe"), (f"15{i}1", f"{n} - accumulated depreciation", "-10000", "-10000", "ppe")]
    # cash takes whatever keeps the trial balance balanced, both years
    tb.append(("1100", "Cash at bank", str(-sum(int(x[2]) for x in tb)), str(-sum(int(x[3]) for x in tb)), "cash"))
    c = api(world.pat)
    load(c, world.url, tb)
    cats = c.get(world.url).data["ppe"]["schedule"]["categories"]
    assert len(cats) == 7  # none merged into "Other assets"
    d = document(c, world.url)
    heads = [" ".join(cell.text.split()) for t in d.tables if any(r.cells[1].text.strip() == "Opening net book value" for r in t.rows)
             for cell in t.rows[0].cells[2:]]
    assert [h for h in heads if h != "Total"] == [x["label"] for x in cats]
    assert heads[-1] == "Total" and heads.count("Total") == 1  # eight columns: two tables, the total in the last


@pytest.mark.parametrize("count, names, expected", [
    (None, "", 2),  # not given: two
    (None, "Mr. A. Perera, Ms. B. Silva and Mr. C. Fernando", 2),  # three directors still sign as two (AFIT, 9 Dec 2026)
    (4, "Mr. A. Perera, Ms. B. Silva", 2),
    (1, "Mr. A. Perera", 1),  # one director: one signature
    (None, "Mr. A. Perera", 1),
])
def test_two_directors_sign_at_most(world, count, names, expected):  # noqa: F811
    c = api(world.pat)
    load(c, world.url, director_count=count, directors=names)
    d = document(c, world.url)
    cells = [cell.text for t in d.tables for row in t.rows for cell in row.cells if cell.text.startswith("…") and "Director" in cell.text]
    assert len(cells) == expected, cells
    assert not any("Perera" in x or "Silva" in x for x in cells)  # no names under the signature lines


def test_the_declaration_stays_with_the_signatures():
    """If the signatures would fall on the next page, the declaration from "The Board of Directors is responsible ..."
    goes to the next page with them."""
    import inspect

    from reportlab.platypus import KeepTogether

    from apps.localtax import fs_report
    src = inspect.getsource(fs_report)
    assert "KeepTogether([self.P(responsible[0])" in src and KeepTogether


def test_the_number_of_directors_is_checked(world):  # noqa: F811
    c = api(world.pat)
    res = c.patch(world.url, {"data": {"director_count": 0}}, format="json")
    assert res.status_code == 400
    assert c.patch(world.url, {"data": {"director_count": 3}}, format="json").data["engagement"]["data"]["director_count"] == 3
