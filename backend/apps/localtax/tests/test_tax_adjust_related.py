"""Team 3 > Local cards (AFIT, 29 Nov 2026):
- the tax computation adds back depreciation, amortisation, the provision for doubtful debts and the gratuity
  expense from the books, and deducts the gratuity paid (from the gratuity provision's movement, or entered);
- the capital allowance schedule is kept on its own, linked to the computation by its totals, and downloadable;
- the related party note in the recommended format: transactions with directors, outstanding balances, key
  management personnel compensation."""
import io
from decimal import Decimal as D

import docx
import pytest

from .test_api import api, world  # noqa: F401 - the fixture

pytestmark = pytest.mark.django_db

TB = [  # code, name, this year, last year, heading
    ("1100", "Cash at bank", "3000000", "2000000", "cash"),
    ("1510", "Motor vehicles - cost", "2000000", "2000000", "ppe"),
    ("1511", "Motor vehicles - accumulated depreciation", "-900000", "-500000", "ppe"),
    ("1200", "Trade receivables", "800000", "600000", "trade_receivables"),
    ("1210", "Provision for doubtful debts", "-80000", "-50000", "trade_receivables"),
    ("2300", "Provision for gratuity", "-350000", "-300000", "other_current_liabilities"),
    ("2400", "Amount due to directors", "-2500000", "-1300000", "shareholder_current_account"),
    ("3000", "Stated capital", "-1000000", "-1000000", "share_capital"),
    ("3100", "Retained earnings", "-1470000", "-1600000", "retained_earnings"),
    ("4000", "Sales", "-9000000", "-8000000", "revenue"),
    ("6010", "Directors' remuneration", "1200000", "960000", "admin_expenses"),
    ("6020", "Salaries", "4000000", "3500000", "admin_expenses"),
    ("6030", "Depreciation", "400000", "400000", "admin_expenses"),
    ("6035", "Amortisation of software", "20000", "0", "admin_expenses"),
    ("6040", "Provision for doubtful debts", "30000", "20000", "admin_expenses"),
    ("6050", "Gratuity expense", "130000", "90000", "admin_expenses"),
    ("1300", "Software", "1000", "21000", "intangibles"),  # makes the lines balance with the expenses above
    ("6060", "Rent", "1719000", "1609000", "admin_expenses"),
]


def load(c, url, **data):
    c.patch(url, {"entity_type": "company", "legal_name": "Sample Trading (Private) Limited", "fy_end": "2026-03-31", "year_of_assessment": "2025/26",
                  "audited": True, **({"data": data} if data else {})}, format="json")
    return c.put(url + "tb/", {"rows": [{"code": a, "name": n, "amount": cy, "comparative": py, "heading": h} for a, n, cy, py, h in TB]},
                 format="json").data


def lines(st):
    return {ln["key"]: ln for ln in st["computation"]["lines"]}


def test_depreciation_amortisation_doubtful_debts_and_gratuity_from_the_books(world):  # noqa: F811
    c = api(world.pat)
    st = load(c, world.url)
    ln = lines(st)
    assert ln["add_auto_depreciation"]["amount"] == D("400000.00") and "6030 Depreciation" in ln["add_auto_depreciation"]["source"]
    assert "accumulated" not in ln["add_auto_depreciation"]["source"].lower()
    assert ln["add_auto_amortisation"]["amount"] == D("20000.00")
    assert ln["add_auto_doubtful_debts"]["amount"] == D("30000.00")
    assert ln["add_auto_gratuity_expense"]["amount"] == D("130000.00")
    # the gratuity paid: 300,000 brought forward + 130,000 expense - 350,000 carried forward
    assert ln["ded_auto_gratuity_paid"]["amount"] == D("-80000.00")
    found = {f["key"]: f for f in st["computation"]["standard_adjustments"]}
    assert found["gratuity_paid"]["how"] == "300,000.00 + 130,000.00 - 350,000.00"
    comp = st["computation"]
    assert comp["total_add_backs"] == D("580000.00") and comp["total_deductions"] >= D("80000.00")
    # the accountant switches one off and gives the gratuity paid
    st = c.patch(world.url, {"data": {"computation": {"auto_off": ["doubtful_debts"], "gratuity_paid": "95000"}}}, format="json").data
    ln = lines(st)
    assert "add_auto_doubtful_debts" not in ln and ln["ded_auto_gratuity_paid"]["amount"] == D("-95000.00")
    assert {f["key"]: f["on"] for f in st["computation"]["standard_adjustments"]}["doubtful_debts"] is False


def test_depreciation_entered_by_hand_as_well_is_flagged(world):  # noqa: F811
    c = api(world.pat)
    load(c, world.url)
    st = c.patch(world.url, {"data": {"computation": {"add_backs": [{"label": "Depreciation", "amount": "400000"}]}}}, format="json").data
    assert any("also entered by hand" in f["text"] for f in st["computation"]["flags"])


def test_the_capital_allowance_schedule_is_kept_on_its_own_and_linked_by_its_totals(world):  # noqa: F811
    c = api(world.pat)
    load(c, world.url, fixed_assets=[{"description": "Van", "asset_class": "motor_vehicles", "cost": "2000000"},
                                     {"description": "Laptop", "asset_class": "computers_software", "cost": "400000"}])
    st = c.get(world.url).data
    ln = lines(st)
    far = st["computation"]["capital_allowance_schedule"]
    assert ln["ca_schedule"]["amount"] == -far["totals"]["allowance"] and ln["ca_schedule"]["source"] == "Capital allowance schedule"
    assert not any(k.startswith("far_") for k in ln)  # no asset-by-asset lines in the computation
    for fmt in ("pdf", "xlsx"):
        r = c.get(world.url + f"export/ca.{fmt}")
        assert r.status_code == 200 and "Capital allowance schedule" in r["Content-Disposition"]


def test_the_related_party_note_in_the_recommended_format(world):  # noqa: F811
    c = api(world.pat)
    st = load(c, world.url)
    note = next(n for n in st["statements"]["notes"] if n["key"] == "related")
    assert note["title"] == "Related party disclosures"
    secs = {s["key"]: s for s in note["sections"]}
    assert [s["title"] for s in note["sections"]] == ["Transactions with directors", "Outstanding balances", "Key management personnel compensation"]
    # no advances entered: this year's from the balance's movement (net), said so
    assert [(r["label"], r["amount"]) for r in secs["transactions"]["rows"]] == [
        ("Funds advanced by directors", D("1200000.00")), ("Repayments to directors", D("0"))]
    assert "net movement" in secs["transactions"]["text"]
    assert secs["balances"]["rows"] == [{"label": "Amounts due to related parties", "amount": D("2500000.00"), "comparative": D("1300000.00")}]
    assert "unsecured, interest-free and repayable on demand" in secs["balances"]["text"]
    assert secs["kmp"]["rows"][0]["amount"] == D("1200000.00") and secs["kmp"]["rows"][0]["comparative"] == D("960000.00")
    # the gross figures entered in Client Info › Disclosures
    st = c.patch(world.url, {"data": {"related_party": {"advanced": "1850000", "repaid": "650000", "advanced_py": "1200000", "repaid_py": "400000"}}},
                 format="json").data
    secs = {s["key"]: s for s in next(n for n in st["statements"]["notes"] if n["key"] == "related")["sections"]}
    assert [(r["amount"], r["comparative"]) for r in secs["transactions"]["rows"]] == [(D("1850000.00"), D("1200000.00")), (D("650000.00"), D("400000.00"))]
    assert "net movement" not in secs["transactions"]["text"]
    # the same note in the financial statements (Word, converted from the PDF's own content)
    d = docx.Document(io.BytesIO(c.get(world.url + "export/fs.docx").content))
    text = "\n".join([p.text for p in d.paragraphs] + [cell.text for t in d.tables for row in t.rows for cell in row.cells])
    for words in ("Related party disclosures", ".1 Transactions with directors", ".2 Outstanding balances", ".3 Key management personnel compensation"):
        assert words in text, words
    assert c.get(world.url + "export/fs.pdf").content[:4] == b"%PDF"
