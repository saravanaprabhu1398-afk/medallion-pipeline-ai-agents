# Schema agent output

| column | type | formats / sentinels | parse rate | agrees with hand-built | status |
|---|---|---|---|---|---|
| ticket_id | VARCHAR |  | 0.9986 |  | ok |
| created_at | TIMESTAMP | %Y-%m-%dT%H:%M:%S, %Y-%m-%d %H:%M:%S, %m/%d/%Y %I:%M %p, %Y-%m-%d, %m/%d/%Y, %d-%b-%Y %H:%M, %m-%d-%Y %H:%M:%S, %d/%m/%Y %I:%M %p, %d/%m/%Y, %d-%m-%Y %H:%M:%S, sentinel 00/00/0000 | 0.9978 | 1.0 | ok |
| resolved_at | TIMESTAMP | %Y-%m-%dT%H:%M:%S, %Y-%m-%d %H:%M:%S, %m/%d/%Y %I:%M %p, %Y-%m-%d, %m/%d/%Y, %d-%b-%Y %H:%M, %m-%d-%Y %H:%M:%S, %d/%m/%Y %I:%M %p, %d/%m/%Y, %d-%m-%Y %H:%M:%S | 0.9526 | 0.9775 | ok |
| category | VARCHAR |  | 1.0 |  | ok |
| priority | VARCHAR |  | 0.9993 |  | ok |
| status | VARCHAR |  | 0.9983 |  | ok |
| building | VARCHAR |  | 1.0 |  | ok |
| description | VARCHAR |  | 1.0 |  | ok |
| submitted_by | VARCHAR |  | 1.0 |  | ok |
| assigned_to | VARCHAR |  | 1.0 |  | ok |
| resolution_notes | VARCHAR |  | 1.0 |  | ok |
| cost | DECIMAL(12,2) | sentinel -1, sentinel -999 | 0.8442 | 1.0 | ok |
| sla_hours | INTEGER | sentinel 999, sentinel -1, sentinel 0 | 0.7456 | 1.0 | ok |

## Rationale

- **ticket_id**: Values are mixed: bare numbers ('15', '20') alongside prefixed ids ('TKT-1000'). Null tokens are N/A (9), '' (8) and NULL (5). Stripping the prefix or casting to INTEGER could make different ids collide or drop values, so the column stays VARCHAR.
- **created_at**: The shapes are 'too many', but top values show ISO dates ('2025-02-23', 8) and slash dates ('05/07/2024', 6), so the resolved_at format family is reused. '00/00/0000' (8) is a placeholder. No visible part exceeds 12, so the order is not settled. Month-first is tried first because the sibling column uses a US 12-hour AM/PM format; day-first is a fallback that only fires when the first part is above 12. The 10-digit epoch branch is defensive, since shapes are hidden here.
- **resolved_at**: Shapes give the format order: ISO-T 1336, ISO space 1073, slash with AM/PM 759, ISO date 680, slash date 444, dd-Mon-yyyy 413 and dashed numeric 383. Examples ('01/01/2025', '01-01-2024') have no part above 12, so month-first is a weak choice backed by the US 12-hour clock, with a day-first fallback. Empty (4939) means not yet resolved, and '???' (16) is a null token.
- **category**: There are 111 distinct operator-chosen spellings of overlapping concepts, e.g. Pest 275, pest control 256, Pest Control 249, Exterminator 276. They are kept as trimmed VARCHAR because mapping them to a canonical taxonomy needs a reviewed lookup, not a cast. Only '' (5) is null.
- **priority**: There are 22 distinct values, mostly case and abbreviation variants: hi 591 / high 575, med 553 / medium 556 / Medium 550, critical 564 / CRITICAL 558. Only those unambiguous synonyms are folded. ASAP and urgent!!! (10) are kept as 'asap' and 'urgent' rather than guessing a level. Empty (1080) and ??? (6) become NULL.
- **status**: The column is clean, with six real states of about 1600-1800 each (In Progress 1788 ... Resolved 1614). Noise is limited to NULL (11), '' (10) and 'unknown' (6), which become NULL.
- **building**: There are 20 distinct values against 17 known sites, and the shapes show proper site names (HQ Floor 1, Remote Site Beta, Data Center 1). It is kept as trimmed VARCHAR; '' (6) is null.
- **description**: This is free text with 4651 distinct values and 117 empties. It describes facility issues with room and site references, so it is internal; the text is kept unchanged.
- **submitted_by**: These are people's names (Chris Taylor 377, jane doe 328, 'a. aaa' initials shape 894), so the column is confidential. There are 38 distinct variants of the same people; merging them needs a lookup, so values are only trimmed. '' (7) is null.
- **assigned_to**: There are 8 distinct assignees, mostly teams and vendors, but 'Joe (in-house)' (997) names a person, so the column is confidential. Empty (3122) means unassigned.
- **resolution_notes**: These are free-text notes with 886 distinct values and 1575 empties, including templated texts like 'fixed' 821 and 'done' 755. They are kept as text.
- **cost**: Null tokens are '' 2637, N/A 494, TBD 484, error 12 and NULL 6. -1 (192) and -999 (3) are placeholders. 0 (295) is kept as a plausible no-charge value. Shapes are hidden, so only a leading '$' is stripped, and anything else unparseable becomes NULL through try_cast.
- **sla_hours**: The real tiers are 4/8/24/48/72 (about 1190-1270 each). 999 (557) and -1 (shape '-9', 9) are placeholders. The '9' shape (2916) minus 8 (1238) and 4 (1194) leaves about 484 zeros, and a 0-hour SLA is treated as a placeholder. Null tokens are '' 2040, N/A 1032 and NULL 14.

## DDL

```sql
CREATE TABLE silver.tickets_typed (ticket_id VARCHAR, created_at TIMESTAMP, resolved_at TIMESTAMP, category VARCHAR, priority VARCHAR, status VARCHAR, building VARCHAR, description VARCHAR, submitted_by VARCHAR, assigned_to VARCHAR, resolution_notes VARCHAR, cost DECIMAL(12,2), sla_hours INTEGER);
```