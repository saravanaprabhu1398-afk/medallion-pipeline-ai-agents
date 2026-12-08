# Data quality agent output

| rule | action | severity | violations (measured) | verdict | why it matters |
|---|---|---|---|---|---|
| DQ01 Invalid Ticket IDs | quarantine | high | 22 | plausible | These entries do not represent real tickets, leading to incorrect counts of total tickets. |
| DQ02 Invalid Created Dates | quarantine | high | 9122 | suspect: flags 89% of rows | These entries do not represent real ticket creation times, leading to incorrect timeline analysis. |
| DQ03 Invalid Resolved Dates | quarantine | high | 9207 | suspect: flags 90% of rows | These entries do not represent real resolution times, leading to incorrect SLA compliance analysis. |
| DQ04 Resolved Before Created | quarantine | high | 56 | plausible | These entries indicate incorrect timestamps, leading to incorrect SLA compliance analysis. |
| DQ05 Closed/Resolved Without Resolved Date | quarantine | high | 2639 | plausible | These entries indicate incorrect ticket statuses, leading to incorrect SLA compliance analysis. |
| DQ06 Open Status With Resolved Date | quarantine | high | 318 | plausible | These entries indicate incorrect ticket statuses, leading to incorrect SLA compliance analysis. |
| DQ07 Invalid Priority Levels | quarantine | high | 1689 | plausible | These entries do not represent real priorities, leading to incorrect prioritization of tickets. |
| DQ08 Invalid Building Names | quarantine | high | 7716 | suspect: flags 75% of rows | These entries do not represent real buildings, leading to incorrect location analysis. |
| DQ09 Invalid Category Names | quarantine | high | 45 | plausible | These entries do not represent real categories, leading to incorrect categorization of tickets. |
| DQ10 Invalid Resolution Notes | quarantine | high | 823 | plausible | These entries do not represent real resolutions, leading to incorrect resolution analysis. |
| DQ11 Invalid SLA Hours | quarantine | high | 4136 | suspect: flags 40% of rows | These entries do not represent real SLAs, leading to incorrect SLA compliance analysis. |
| DQ12 Invalid Cost Values | quarantine | high | 9007 | suspect: flags 88% of rows | These entries do not represent real costs, leading to incorrect financial analysis. |
| DQ13 Invalid Assigned To Values | quarantine | high | 3122 | suspect: flags 30% of rows | These entries do not represent real assignees, leading to incorrect assignment analysis. |
| DQ14 Invalid Submitted By Values | quarantine | high | 7262 | suspect: flags 71% of rows | These entries do not represent real submitters, leading to incorrect submission analysis. |
| DQ15 Invalid Description Values | quarantine | high | 9871 | suspect: flags 96% of rows | These entries do not represent real descriptions, leading to incorrect ticket analysis. |

## Rules in full

### DQ01 Invalid Ticket IDs
- columns: ticket_id
- observation: There are 8 rows with invalid ticket IDs such as 'N/A', '', and 'NULL'.
- why it matters: These entries do not represent real tickets, leading to incorrect counts of total tickets.
- check: `(ticket_id = 'N/A' OR ticket_id = '' OR ticket_id = 'NULL')`

### DQ02 Invalid Created Dates
- columns: created_at
- observation: There are 7 rows with invalid dates such as '00/00/0000' and '2025-03-26'.
- why it matters: These entries do not represent real ticket creation times, leading to incorrect timeline analysis.
- check: `(created_at = '00/00/0000' OR created_at = '' OR try_strptime(created_at, '%Y-%m-%d') IS NULL)`

### DQ03 Invalid Resolved Dates
- columns: resolved_at
- observation: There are 4939 rows with invalid resolved dates such as '', '???' and various date formats.
- why it matters: These entries do not represent real resolution times, leading to incorrect SLA compliance analysis.
- check: `(resolved_at = '' OR resolved_at = '???') OR try_strptime(resolved_at, '%Y-%m-%d %H:%M:%S') IS NULL`

### DQ04 Resolved Before Created
- columns: created_at, resolved_at
- observation: There are 581 rows where resolved_at is before created_at.
- why it matters: These entries indicate incorrect timestamps, leading to incorrect SLA compliance analysis.
- check: `(try_strptime(resolved_at, '%Y-%m-%d %H:%M:%S') < try_strptime(created_at, '%Y-%m-%d'))`

### DQ05 Closed/Resolved Without Resolved Date
- columns: status, resolved_at
- observation: There are 100 rows where status is 'closed' or 'resolved', but resolved_at is empty.
- why it matters: These entries indicate incorrect ticket statuses, leading to incorrect SLA compliance analysis.
- check: `(lower(status) IN ('closed', 'resolved') AND (resolved_at = '' OR try_strptime(resolved_at, '%Y-%m-%d %H:%M:%S') IS NULL))`

### DQ06 Open Status With Resolved Date
- columns: status, resolved_at
- observation: There are 2127 rows where status is 'open', but resolved_at has a value.
- why it matters: These entries indicate incorrect ticket statuses, leading to incorrect SLA compliance analysis.
- check: `(lower(status) IN ('in progress', 'pending vendor', 'escalated') AND try_strptime(resolved_at, '%Y-%m-%d %H:%M:%S') IS NOT NULL)`

### DQ07 Invalid Priority Levels
- columns: priority
- observation: There are 1080 rows with invalid priority levels such as '', 'hi', and '???'.
- why it matters: These entries do not represent real priorities, leading to incorrect prioritization of tickets.
- check: `(priority = '' OR lower(priority) IN ('hi', 'asap', 'urgent!!!'))`

### DQ08 Invalid Building Names
- columns: building
- observation: There are 6 rows with invalid building names such as '', and various shapes.
- why it matters: These entries do not represent real buildings, leading to incorrect location analysis.
- check: `(building = '' OR trim(lower(building)) NOT IN ('hq floor 1', 'hq floor 2', 'remote site alpha', 'remote site beta'))`

### DQ09 Invalid Category Names
- columns: category
- observation: There are 45 rows with category names longer than 30 characters.
- why it matters: These entries do not represent real categories, leading to incorrect categorization of tickets.
- check: `(length(trim(lower(category))) > 30)`

### DQ10 Invalid Resolution Notes
- columns: resolution_notes
- observation: There are 823 rows with resolution notes claiming duplicates.
- why it matters: These entries do not represent real resolutions, leading to incorrect resolution analysis.
- check: `(lower(resolution_notes) LIKE '%duplicate%')`

### DQ11 Invalid SLA Hours
- columns: sla_hours
- observation: There are 2040 rows with invalid SLA hours such as '', 'N/A', and various shapes.
- why it matters: These entries do not represent real SLAs, leading to incorrect SLA compliance analysis.
- check: `(sla_hours = '' OR trim(lower(sla_hours)) NOT IN ('4', '8', '24', '48', '72'))`

### DQ12 Invalid Cost Values
- columns: cost
- observation: There are 2637 rows with invalid cost values such as '', 'N/A', and various shapes.
- why it matters: These entries do not represent real costs, leading to incorrect financial analysis.
- check: `(cost = '' OR trim(lower(cost)) NOT IN ('0', 'n/a', 'tbd'))`

### DQ13 Invalid Assigned To Values
- columns: assigned_to
- observation: There are 3122 rows with invalid assigned to values such as '', and various shapes.
- why it matters: These entries do not represent real assignees, leading to incorrect assignment analysis.
- check: `(assigned_to = '' OR trim(lower(assigned_to)) NOT IN ('maintenance team', 'vendor tech', 'abc mechanical', 'overnight crew', 'pestpro services', 'joe (in-house)', 'citywide electric'))`

### DQ14 Invalid Submitted By Values
- columns: submitted_by
- observation: There are 7 rows with invalid submitted by values such as '', and various shapes.
- why it matters: These entries do not represent real submitters, leading to incorrect submission analysis.
- check: `(submitted_by = '' OR trim(lower(submitted_by)) NOT IN ('chris taylor', 'emily brown', 'm. johnson', 'jane doe', 'jordan rivera', 'robert martinez', 's. williams', 'j. smith'))`

### DQ15 Invalid Description Values
- columns: description
- observation: There are 117 rows with invalid description values such as '', and various shapes.
- why it matters: These entries do not represent real descriptions, leading to incorrect ticket analysis.
- check: `(description = '' OR trim(lower(description)) NOT IN ('pipe burst', 'wifi password not working', 'cold'))`
