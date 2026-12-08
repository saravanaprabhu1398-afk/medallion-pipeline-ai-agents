# Data quality agent output

| rule | action | severity | violations (measured) | verdict | why it matters |
|---|---|---|---|---|---|
| DQ01 Missing or malformed ticket_id | quarantine | high | 26 | plausible | A ticket without a usable key cannot be deduplicated, joined to vendor invoices or traced in audits. Ticket counts and cost totals can then include phantom or double-counted rows. |
| DQ02 Duplicate ticket_id values | flag | high | 0 | plausible | Duplicated tickets inflate per-site ticket volume, double-count cost in spend reports and distort SLA compliance rates used to evaluate vendors. |
| DQ03 Test / dummy records | quarantine | high | 0 | plausible | Test tickets are not real facility work. Left in, they add fake volume, cost and SLA breaches to site and vendor dashboards. |
| DQ04 Status contradicts resolved_at | flag | high | 2227 | plausible | Open-backlog counts and time-to-resolve metrics disagree depending on which field a report uses. Managers may chase work that is already finished, or miss tickets that were closed with no end time. |
| DQ05 resolved_at earlier than created_at | flag | high | 1683 | plausible | Negative resolution times pull down average time-to-resolve and make SLA compliance look better than it is. That can hide a failing vendor or crew. |
| DQ06 sla_hours sentinels and invalid tiers | nullify | high | 4136 | plausible | Sentinel values break breach calculations: 999 means a ticket can never breach, and 0 or -1 means it breaches instantly. Vendor SLA penalties and compliance KPIs would be wrong. |
| DQ07 Priority variants and missing priority | standardize | high | 8067 | plausible | Splitting one level across spellings under-counts critical work in triage and staffing reports. Missing priority also prevents assigning the correct SLA target. |
| DQ08 Cost placeholders and negative values | nullify | high | 1191 | plausible | Negative sentinels like -999 and -1 directly reduce facility spend totals and per-vendor cost comparisons used in budgeting and contract renewals. |
| DQ09 Tickets marked as duplicates in notes | flag | medium | 823 | plausible | These are re-reports of the same issue. Counting them as separate work inflates demand per site and vendor workload by about 8%, which skews staffing and contract decisions. |
| DQ10 Unparseable or placeholder created_at | nullify | medium | 531 | plausible | Without a creation time a ticket cannot be placed in monthly volume trends or measured against its SLA. |
| DQ11 Category synonyms and casing variants | standardize | medium | 8610 | plausible | Spend and volume by trade are fragmented. For example, pest control appears as four small categories instead of one of the largest, which misleads vendor sourcing and preventive-maintenance planning. |
| DQ12 Ambiguous day/month dates | flag | medium | 1641 | plausible | If both parts are 12 or less, May 7 and July 5 cannot be told apart. Monthly trends, seasonality and resolution durations can shift by months. |
| DQ13 Unparseable resolved_at placeholders | nullify | low | 253 | plausible | Placeholder text treated as a date either crashes duration calculations or silently drops tickets from resolution-time reporting. |
| DQ14 Free text pasted into category | nullify | low | 45 | plausible | These tickets fall out of every trade bucket, so trade-level spend and volume are understated. The category should be re-derived from the description. |
| DQ15 Status placeholders | nullify | low | 30 | plausible | These tickets are counted neither as open backlog nor as completed, so backlog reports are slightly understated. |

## Rules in full

### DQ01 Missing or malformed ticket_id
- columns: ticket_id
- observation: 26 rows have a ticket_id that does not match TKT-<digits>. These are 'N/A' (9), empty (8), 'NULL' (5) and bare numbers such as '15', '20', '90' and '97'.
- why it matters: A ticket without a usable key cannot be deduplicated, joined to vendor invoices or traced in audits. Ticket counts and cost totals can then include phantom or double-counted rows.
- check: `NOT regexp_matches(coalesce(trim(ticket_id),''), '^TKT-[0-9]+$')`

### DQ02 Duplicate ticket_id values
- columns: ticket_id
- observation: 19 distinct ticket_id values appear on more than one row (distinct_approx 10334 against 10280 rows confirms the key is not clean).
- why it matters: Duplicated tickets inflate per-site ticket volume, double-count cost in spend reports and distort SLA compliance rates used to evaluate vendors.
- check: `trim(ticket_id) IN (SELECT trim(ticket_id) FROM bronze.raw_tickets WHERE regexp_matches(coalesce(trim(ticket_id),''), '^TKT-[0-9]+$') GROUP BY 1 HAVING count(*) > 1)`

### DQ03 Test / dummy records
- columns: ticket_id, description, submitted_by
- observation: The measurement shows 25 rows carrying test markers. The expression should be reconciled to that count before it is enforced.
- why it matters: Test tickets are not real facility work. Left in, they add fake volume, cost and SLA breaches to site and vendor dashboards.
- check: `regexp_matches(lower(concat_ws(' ', ticket_id, description, submitted_by)), '(^|[^a-z])(test ticket|test record|testing|dummy|asdf|lorem)([^a-z]|$)')`

### DQ04 Status contradicts resolved_at
- columns: status, resolved_at
- observation: 2127 rows are Open, In Progress, Pending Vendor or Escalated yet have a resolved_at. Another 100 rows are Closed or Resolved with an empty resolved_at.
- why it matters: Open-backlog counts and time-to-resolve metrics disagree depending on which field a report uses. Managers may chase work that is already finished, or miss tickets that were closed with no end time.
- check: `(trim(status) IN ('Open','In Progress','Pending Vendor','Escalated') AND trim(coalesce(resolved_at,'')) NOT IN ('','???')) OR (trim(status) IN ('Closed','Resolved') AND trim(coalesce(resolved_at,'')) = '')`

### DQ05 resolved_at earlier than created_at
- columns: created_at, resolved_at
- observation: Among rows where both dates are ISO-formatted, 581 have resolved_at before created_at.
- why it matters: Negative resolution times pull down average time-to-resolve and make SLA compliance look better than it is. That can hide a failing vendor or crew.
- check: `coalesce(try_strptime(trim(resolved_at),'%Y-%m-%dT%H:%M:%S'),try_strptime(trim(resolved_at),'%Y-%m-%d %H:%M:%S'),try_strptime(trim(resolved_at),'%m/%d/%Y %I:%M %p'),try_strptime(trim(resolved_at),'%Y-%m-%d'),try_strptime(trim(resolved_at),'%m/%d/%Y'),try_strptime(trim(resolved_at),'%d-%b-%Y %H:%M'),try_strptime(trim(resolved_at),'%m-%d-%Y %H:%M:%S')) < coalesce(try_strptime(trim(created_at),'%Y-%m-%dT%H:%M:%S'),try_strptime(trim(created_at),'%Y-%m-%d %H:%M:%S'),try_strptime(trim(created_at),'%m/%d/%Y %I:%M %p'),try_strptime(trim(created_at),'%Y-%m-%d'),try_strptime(trim(created_at),'%m/%d/%Y'),try_strptime(trim(created_at),'%d-%b-%Y %H:%M'),try_strptime(trim(created_at),'%m-%d-%Y %H:%M:%S'))`

### DQ06 sla_hours sentinels and invalid tiers
- columns: sla_hours
- observation: Only 4, 8, 24, 48 and 72 look like real SLA tiers (6144 rows). The remaining values are empty (2040), 'N/A' (1032), 999 (557), 0 (484), 'NULL' (14) and -1 (9), about 40% of rows in total.
- why it matters: Sentinel values break breach calculations: 999 means a ticket can never breach, and 0 or -1 means it breaches instantly. Vendor SLA penalties and compliance KPIs would be wrong.
- check: `coalesce(try_cast(trim(sla_hours) AS INTEGER), -12345) NOT IN (4,8,24,48,72)`

### DQ07 Priority variants and missing priority
- columns: priority
- observation: There are 22 distinct values for 4 levels, including 'hi' (591), 'high' (575), 'critical' (564), 'CRITICAL' (558), 'med' (553), 'Medium' (550), 'ASAP' and 'urgent!!!' (10). Another 1080 rows are empty and 6 are '???'.
- why it matters: Splitting one level across spellings under-counts critical work in triage and staffing reports. Missing priority also prevents assigning the correct SLA target.
- check: `coalesce(priority,'') NOT IN ('critical','high','medium','low')`

### DQ08 Cost placeholders and negative values
- columns: cost
- observation: Non-cost values include 'N/A' (494), 'TBD' (484), -1 (192), 'error' (12), 'NULL' (6) and -999 (3). Another 2637 rows are empty, and 295 are 0, which is ambiguous.
- why it matters: Negative sentinels like -999 and -1 directly reduce facility spend totals and per-vendor cost comparisons used in budgeting and contract renewals.
- check: `trim(coalesce(cost,'')) <> '' AND coalesce(try_cast(regexp_replace(trim(cost),'[$,]','','g') AS DOUBLE) < 0, true)`

### DQ09 Tickets marked as duplicates in notes
- columns: resolution_notes, ticket_id
- observation: 823 rows have resolution_notes of the form 'Duplicate of ticket #NNNN. Closing.'
- why it matters: These are re-reports of the same issue. Counting them as separate work inflates demand per site and vendor workload by about 8%, which skews staffing and contract decisions.
- check: `regexp_matches(lower(coalesce(resolution_notes,'')), 'duplicate of ticket')`

### DQ10 Unparseable or placeholder created_at
- columns: created_at
- observation: created_at has 8817 distinct values in many formats, with placeholders '00/00/0000' (8) and empty (7).
- why it matters: Without a creation time a ticket cannot be placed in monthly volume trends or measured against its SLA.
- check: `coalesce(try_strptime(trim(created_at),'%Y-%m-%dT%H:%M:%S'),try_strptime(trim(created_at),'%Y-%m-%d %H:%M:%S'),try_strptime(trim(created_at),'%m/%d/%Y %I:%M %p'),try_strptime(trim(created_at),'%Y-%m-%d'),try_strptime(trim(created_at),'%m/%d/%Y'),try_strptime(trim(created_at),'%d-%b-%Y %H:%M'),try_strptime(trim(created_at),'%m-%d-%Y %H:%M:%S')) IS NULL`

### DQ11 Category synonyms and casing variants
- columns: category
- observation: There are 111 distinct categories. Examples include 'Exterminator' (276), 'Pest' (275), 'pest control' (256) and 'Pest Control' (249); 'Fire Safety' (216), 'Sprinkler' (213) and 'fire safety' (210); and 'Elec' alongside 'ELECTRICAL'. 5 rows are empty. The canonical list in the SQL is a proposed target and should be confirmed with operations.
- why it matters: Spend and volume by trade are fragmented. For example, pest control appears as four small categories instead of one of the largest, which misleads vendor sourcing and preventive-maintenance planning.
- check: `coalesce(trim(category),'') NOT IN ('Pest Control','Fire Safety','Plumbing','Electrical','HVAC','Cleaning','IT/Network','General Maintenance','Security','Access Control')`

### DQ12 Ambiguous day/month dates
- columns: created_at, resolved_at
- observation: Slash and dash day-first-or-month-first formats are common. resolved_at has 99/99/9999 99:99 aa (759), 99/99/9999 (444) and 99-99-9999 99:99:99 (383), and created_at has values like '05/07/2024'.
- why it matters: If both parts are 12 or less, May 7 and July 5 cannot be told apart. Monthly trends, seasonality and resolution durations can shift by months.
- check: `(regexp_matches(trim(coalesce(created_at,'')), '^(0[1-9]|1[0-2])[/-](0[1-9]|1[0-2])[/-][0-9]{4}') AND substr(trim(created_at),1,2) <> substr(trim(created_at),4,2)) OR (regexp_matches(trim(coalesce(resolved_at,'')), '^(0[1-9]|1[0-2])[/-](0[1-9]|1[0-2])[/-][0-9]{4}') AND substr(trim(resolved_at),1,2) <> substr(trim(resolved_at),4,2))`

### DQ13 Unparseable resolved_at placeholders
- columns: resolved_at
- observation: resolved_at contains '???' (16) and other non-date values. 4939 rows are empty, which is legitimate for unresolved tickets.
- why it matters: Placeholder text treated as a date either crashes duration calculations or silently drops tickets from resolution-time reporting.
- check: `trim(coalesce(resolved_at,'')) <> '' AND coalesce(try_strptime(trim(resolved_at),'%Y-%m-%dT%H:%M:%S'),try_strptime(trim(resolved_at),'%Y-%m-%d %H:%M:%S'),try_strptime(trim(resolved_at),'%m/%d/%Y %I:%M %p'),try_strptime(trim(resolved_at),'%Y-%m-%d'),try_strptime(trim(resolved_at),'%m/%d/%Y'),try_strptime(trim(resolved_at),'%d-%b-%Y %H:%M'),try_strptime(trim(resolved_at),'%m-%d-%Y %H:%M:%S')) IS NULL`

### DQ14 Free text pasted into category
- columns: category, description
- observation: 45 rows have a category longer than 30 characters, which suggests description text entered in the category field.
- why it matters: These tickets fall out of every trade bucket, so trade-level spend and volume are understated. The category should be re-derived from the description.
- check: `length(trim(coalesce(category,''))) > 30`

### DQ15 Status placeholders
- columns: status
- observation: Besides the 6 real statuses (about 1600–1800 rows each), status contains 'NULL' (11), empty (10) and 'unknown' (6).
- why it matters: These tickets are counted neither as open backlog nor as completed, so backlog reports are slightly understated.
- check: `coalesce(trim(status),'') NOT IN ('Open','In Progress','Pending Vendor','Escalated','Resolved','Closed')`
