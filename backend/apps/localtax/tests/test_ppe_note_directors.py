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
    load(c, world.url, tb)
    rows = ppe_table(document(c, world.url))
    assert rows[0][-1] == "Total" and len(rows[0]) == 5
    assert "Disposals" not in [r[1] for r in rows]
    adds = next(r for r in rows if r[1] == "Additions")
    assert adds[2:] == ["Nil", "2,000,000", "2,000,000"]


def test_without_last_years_balances_the_movement_carries_the_balance(world):  # noqa: F811
    c = api(world.pat)
    load(c, world.url, comparatives=False)
    rows = ppe_table(document(c, world.url))
    assert [r[1] for r in rows[1:]] == PPE_ROWS
    assert rows[2][2] == "Nil" and next(r for r in rows if r[1] == "Additions")[2] == "2,000,000"


@pytest.mark.parametrize("count, names, expected", [
    (None, "", 2),  # as before: two
    (None, "Mr. A. Perera, Ms. B. Silva and Mr. C. Fernando", 3),  # the names given
    (4, "Mr. A. Perera, Ms. B. Silva", 4),  # the number chosen, names under the first two
])
def test_a_place_for_every_director_to_sign(world, count, names, expected):  # noqa: F811
    c = api(world.pat)
    load(c, world.url, director_count=count, directors=names)
    d = document(c, world.url)
    cells = [cell.text for t in d.tables for row in t.rows for cell in row.cells if cell.text.startswith("…") and "Director" in cell.text]
    assert len(cells) == expected, cells
    if names:
        assert "Ms. B. Silva" in cells[1]


def test_the_number_of_directors_is_checked(world):  # noqa: F811
    c = api(world.pat)
    res = c.patch(world.url, {"data": {"director_count": 0}}, format="json")
    assert res.status_code == 400
    assert c.patch(world.url, {"data": {"director_count": 3}}, format="json").data["engagement"]["data"]["director_count"] == 3
