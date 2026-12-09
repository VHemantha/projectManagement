---
name: ppe-note
description: The fixed format of the property, plant and equipment note in a Local client's financial statements (AFIT, 9 Dec 2026) - its columns, its three blocks, and the figure each heading takes - so every PPE note reads the same and every figure is filled from the right source.
metadata:
  version: "1.0"
---

# The property, plant and equipment note

Every Local client's PPE note has this one layout. The code (backend/apps/localtax/fs_report.py, `ppe_fixed`) builds it.
Every figure comes from the books or the depreciation schedule, never from the AI. Use this skill when you:
- read last year's PPE note;
- sort PPE accounts into asset classes;
- explain the note to an accountant.

## Columns

One column per asset class, in the client's order, then **Total**. Examples are Land & buildings, Plant & machinery,
Office equipment and Motor vehicles. Use at most five classes; any smaller classes beyond the first four go into
"Other assets". With a single class there is no Total column.

## Rows, always in this order

| Block | Row | The figure | Source |
|---|---|---|---|
| **At [last year end]** (e.g. At 31 March 2024) | Cost | Cost at the start of the year | Last year's closing cost, from the schedule's opening cost or the trial balance's comparative |
| | Accumulated depreciation | In brackets | Last year's closing accumulated depreciation |
| | **Net book amount** | Cost less accumulated depreciation | Worked out |
| **Year ended [this year end]** (e.g. Year ended 31 March 2025) | Opening net book value | The net book amount above | Worked out |
| | Additions | Cost of assets bought in the year | Schedule additions, or the rise in cost |
| | Disposals | Net book value of assets sold, in brackets (shown only when there were disposals) | Schedule disposals (cost less depreciation on them), or the fall in cost |
| | Depreciation charge | The year's charge, in brackets | Schedule charge, or the rise in accumulated depreciation |
| | **Closing net book amount** | The net book amount at the year end | Worked out; it must equal the last block's net book amount |
| **At [this year end]** (e.g. At 31 March 2025) | Cost | Cost at the year end | Schedule closing cost, or the trial balance |
| | Accumulated depreciation | In brackets | Schedule closing accumulated depreciation, or the trial balance |
| | **Net book amount** | Cost less accumulated depreciation | Worked out; it agrees with the statement of financial position |

## Rules

- **Fixed rows.** Every row is shown even when its figures are Nil, unlike the other notes. Disposals is the one
  exception: it appears only when there were disposals.
- **Highlighted rows.** The three net book amount rows are bold and shaded.
- **Brackets.** Accumulated depreciation, disposals and the depreciation charge are shown in brackets.
- **Nil, never blank.** A figure that is zero reads "Nil".
- **No prior-year balances.** The "At [last year end]" figures are Nil and the year's movements carry the whole
  balance, as for a company in its first year. The accountant is told to add last year's balances.
- **Reading last year's note.** When reading last year's financial statements, take each class's closing cost and
  closing accumulated depreciation from its "At [year end]" block. Use category "ppe_note", with the description
  "<class> | cost" or "<class> | accumulated depreciation". These become this year's "At [last year end]" block.
- **Asset class names.** Use the client's categories, written as in the example (e.g. "Plant & machinery").
