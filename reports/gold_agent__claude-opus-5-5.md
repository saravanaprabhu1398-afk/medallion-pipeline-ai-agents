# Gold design agent output

| model | role | grain | rows | checks | business question |
|---|---|---|---|---|---|
| fct_tickets | fact | ticket_id | 10240 | pass | Provides one clean, PII-free row per real ticket. It is the base fact that the director, site managers, vendor management and finance all slice by building, category, priority, assignee and date. Every data-quality flag stays on the row so users can see which rows support duration, SLA and cost questions. |
| agg_sla_compliance_monthly | aggregate | created_month, building, category, priority, assignee_type | 8973 | pass | Supports the facilities director's monthly SLA review. It shows which buildings, categories, priorities and crew types missed SLA, by how much, and how many tickets could not be measured, so misses can be explained to the COO. |
| agg_assignee_performance_yearly | aggregate | created_year, assigned_to, assignee_type, category | 162 | pass | Supports vendor management's yearly contract renewal. It compares each vendor and in-house crew within the same category on speed, SLA, escalations and cost, with the sample size published next to every metric. |
| agg_maintenance_cost_yearly | aggregate | created_year, building, category | 342 | pass | Supports finance's budget for next year. It shows maintenance spend by building and category, split into vendor and in-house spend, with cost coverage published so finance can judge how far the recorded totals understate real spend. |
| fct_open_safety_risk_tickets | fact | ticket_id | 3108 | pass | Gives site managers a ranked list of open tickets that are safety hazards or critical right now, by building and floor. It shows age and whether the SLA is already blown, so managers can decide what to dispatch first. |

## Star schema recommendation

Fact: **fct_tickets**

- dim_building: building (conformed with: fct_open_safety_risk_tickets, agg_sla_compliance_monthly, agg_maintenance_cost_yearly)
- dim_category: category, issue_type (conformed with: fct_open_safety_risk_tickets, agg_sla_compliance_monthly, agg_assignee_performance_yearly, agg_maintenance_cost_yearly)
- dim_assignee: assigned_to, assignee_type (conformed with: fct_open_safety_risk_tickets, agg_assignee_performance_yearly, agg_sla_compliance_monthly (assignee_type only))
- dim_priority: priority, priority_rank (conformed with: fct_open_safety_risk_tickets, agg_sla_compliance_monthly)
- dim_date: created_date, created_month, created_year (conformed with: agg_sla_compliance_monthly (created_month), agg_assignee_performance_yearly and agg_maintenance_cost_yearly (created_year))
- dim_status: status, is_closed (conformed with: fct_open_safety_risk_tickets)

fct_tickets is the single ticket-grain fact, and the other models are rollups or filtered views of it. The shared conformed keys are building, category (category_std), assigned_to/assignee_type, priority and the created date hierarchy, so SLA, cost and vendor reports reconcile when sliced the same way. Dimensions are thin because silver has no site attributes (type, region, floor area); site type should be added to dim_building from a maintained reference list, not parsed from names. Degenerate attributes stay on the fact rather than in dimensions: floor_no, asset_id, root_cause and the DQ flags. Aggregates publish counts and denominators so rates can be recomputed at any rollup; never average the pct columns.

## SQL

### fct_tickets
_Caveats: Only about a third of tickets have a usable duration: 1,866 have resolved_at before created_at and about 48% are unresolved. Cost is missing for 37% and invalid for 192 rows, sla_met is known for only about 14%, and 632 tickets have a source category that disagrees with the description, so category_std is partly LLM-derived (see category_source and enrichment_confidence). The model assumes ticket_id is unique after removing confirmed duplicates; this was not verified and should be confirmed with a uniqueness test._

```sql
SELECT t.ticket_id, t.created_at, CAST(t.created_at AS DATE) AS created_date, CAST(date_trunc('month', t.created_at) AS DATE) AS created_month, year(t.created_at) AS created_year, t.resolved_at, CASE WHEN t.dq_resolved_before_created THEN NULL ELSE t.resolution_hours END AS resolution_hours, (t.resolution_hours IS NOT NULL AND NOT t.dq_resolved_before_created) AS is_duration_usable, t.building, t.floor_no, t.asset_id, t.category_std AS category, t.category_source, t.category_from_field, t.dq_category_conflict, t.dq_category_swapped, t.issue_type, t.is_safety_hazard, t.inherent_severity, t.enrichment_confidence, COALESCE(t.priority, 'Unknown') AS priority, t.priority_rank, t.status, t.is_closed, (t.status = 'Escalated') AS is_escalated_now, t.assigned_to, t.assignee_type, t.sla_hours, t.sla_met, (t.sla_met IS NOT NULL) AS is_sla_measurable, CASE WHEN t.dq_cost_invalid THEN NULL ELSE t.cost_usd END AS cost_usd, (t.cost_usd IS NOT NULL AND NOT t.dq_cost_invalid) AS is_cost_known, t.root_cause, t.duplicate_of_ticket_id, t.dq_resolved_before_created, t.dq_status_date_conflict, t.dq_cost_invalid FROM silver.tickets t WHERE NOT t.is_confirmed_duplicate
```

### agg_sla_compliance_monthly
_Caveats: sla_met is known for only about 14% of tickets. 40% have no SLA target, 1,866 have unusable dates, and open tickets are not yet scored, so sla_met_pct describes a small, resolved-only subset and likely overstates compliance. Months are the creation month, recent months will shift as tickets close, and rates should be recomputed from the counts rather than averaged across rows._

```sql
SELECT CAST(date_trunc('month', created_at) AS DATE) AS created_month, building, category_std AS category, COALESCE(priority, 'Unknown') AS priority, assignee_type, COUNT(*) AS tickets, COUNT(*) FILTER (WHERE sla_hours IS NOT NULL) AS sla_target_tickets, COUNT(*) FILTER (WHERE sla_met IS NOT NULL) AS sla_measurable_tickets, COUNT(*) FILTER (WHERE sla_met) AS sla_met_tickets, COUNT(*) FILTER (WHERE sla_met = false) AS sla_missed_tickets, ROUND(100.0 * COUNT(*) FILTER (WHERE sla_met) / NULLIF(COUNT(*) FILTER (WHERE sla_met IS NOT NULL), 0), 1) AS sla_met_pct, COUNT(*) FILTER (WHERE sla_hours IS NOT NULL AND sla_met IS NULL AND NOT is_closed) AS sla_target_still_open_tickets, COUNT(*) FILTER (WHERE sla_hours IS NOT NULL AND sla_met IS NULL AND dq_resolved_before_created) AS sla_target_bad_dates_tickets, ROUND(AVG(resolution_hours - sla_hours) FILTER (WHERE sla_met = false AND NOT dq_resolved_before_created), 1) AS avg_overrun_hours_on_misses, COUNT(*) FILTER (WHERE sla_met = false AND status = 'Escalated') AS sla_missed_escalated_tickets FROM silver.tickets WHERE NOT is_confirmed_duplicate GROUP BY 1, 2, 3, 4, 5
```

### agg_assignee_performance_yearly
_Caveats: Escalation is the current status only, not escalation history, so tickets that were escalated and later closed are not counted. 'Vendor Tech (unnamed)' and 'Unassigned' cannot be attributed to a contract, and speed, SLA and cost each rest on a different, partial subset, so compare the denominators before ranking vendors._

```sql
SELECT year(created_at) AS created_year, assigned_to, assignee_type, category_std AS category, COUNT(*) AS tickets, COUNT(*) FILTER (WHERE status = 'Escalated') AS escalated_tickets, ROUND(100.0 * COUNT(*) FILTER (WHERE status = 'Escalated') / COUNT(*), 1) AS escalated_pct, COUNT(*) FILTER (WHERE is_closed) AS closed_tickets, ROUND(100.0 * COUNT(*) FILTER (WHERE is_closed) / COUNT(*), 1) AS closed_pct, COUNT(*) FILTER (WHERE resolution_hours IS NOT NULL AND NOT dq_resolved_before_created) AS duration_measurable_tickets, ROUND(MEDIAN(resolution_hours) FILTER (WHERE resolution_hours IS NOT NULL AND NOT dq_resolved_before_created), 1) AS median_resolution_hours, ROUND(quantile_cont(resolution_hours, 0.9) FILTER (WHERE resolution_hours IS NOT NULL AND NOT dq_resolved_before_created), 1) AS p90_resolution_hours, COUNT(*) FILTER (WHERE sla_met IS NOT NULL) AS sla_measurable_tickets, COUNT(*) FILTER (WHERE sla_met) AS sla_met_tickets, ROUND(100.0 * COUNT(*) FILTER (WHERE sla_met) / NULLIF(COUNT(*) FILTER (WHERE sla_met IS NOT NULL), 0), 1) AS sla_met_pct, COUNT(*) FILTER (WHERE cost_usd IS NOT NULL AND NOT dq_cost_invalid) AS cost_known_tickets, SUM(cost_usd) FILTER (WHERE cost_usd IS NOT NULL AND NOT dq_cost_invalid) AS total_cost_usd, ROUND(AVG(cost_usd) FILTER (WHERE cost_usd IS NOT NULL AND NOT dq_cost_invalid), 2) AS avg_cost_per_costed_ticket_usd FROM silver.tickets WHERE NOT is_confirmed_duplicate GROUP BY 1, 2, 3, 4
```

### agg_maintenance_cost_yearly
_Caveats: 37% of tickets have no cost and 192 have invalid amounts, so recorded_cost_usd is a floor. extrapolated_total_cost_usd assumes uncosted tickets cost the same on average as costed ones, which may be false if a null cost means zero (for example in-house labour). Cost-coverage numbers here come from row-level null counts in silver, not from the source system._

```sql
SELECT year(created_at) AS created_year, building, category_std AS category, COUNT(*) AS tickets, COUNT(*) FILTER (WHERE cost_usd IS NOT NULL AND NOT dq_cost_invalid) AS cost_known_tickets, COUNT(*) FILTER (WHERE dq_cost_invalid) AS cost_invalid_tickets, COUNT(*) FILTER (WHERE cost_usd IS NULL AND NOT dq_cost_invalid) AS cost_missing_tickets, ROUND(100.0 * COUNT(*) FILTER (WHERE cost_usd IS NOT NULL AND NOT dq_cost_invalid) / COUNT(*), 1) AS cost_coverage_pct, SUM(cost_usd) FILTER (WHERE cost_usd IS NOT NULL AND NOT dq_cost_invalid) AS recorded_cost_usd, SUM(cost_usd) FILTER (WHERE cost_usd IS NOT NULL AND NOT dq_cost_invalid AND assignee_type = 'vendor') AS recorded_vendor_cost_usd, SUM(cost_usd) FILTER (WHERE cost_usd IS NOT NULL AND NOT dq_cost_invalid AND assignee_type = 'in-house') AS recorded_inhouse_cost_usd, ROUND(AVG(cost_usd) FILTER (WHERE cost_usd IS NOT NULL AND NOT dq_cost_invalid), 2) AS avg_cost_per_costed_ticket_usd, ROUND(MEDIAN(cost_usd) FILTER (WHERE cost_usd IS NOT NULL AND NOT dq_cost_invalid), 2) AS median_cost_per_costed_ticket_usd, ROUND(AVG(cost_usd) FILTER (WHERE cost_usd IS NOT NULL AND NOT dq_cost_invalid) * COUNT(*), 2) AS extrapolated_total_cost_usd FROM silver.tickets WHERE NOT is_confirmed_duplicate GROUP BY 1, 2, 3
```

### fct_open_safety_risk_tickets
_Caveats: 'Now' is the latest created_at in the export, not the wall clock, so ages are only as fresh as the export. 2,227 tickets have status and resolved_at in conflict, so some listed tickets may already be fixed (see possibly_already_resolved). The safety and severity flags are rule- and LLM-derived and are missing for 1.1% of tickets._

```sql
WITH snap AS (SELECT MAX(created_at) AS as_of FROM silver.tickets) SELECT t.ticket_id, s.as_of AS snapshot_as_of, t.created_at, t.building, t.floor_no, t.asset_id, t.category_std AS category, t.issue_type, t.is_safety_hazard, t.inherent_severity, COALESCE(t.priority, 'Unknown') AS priority, t.status, t.assigned_to, t.assignee_type, t.sla_hours, t.created_at + to_hours(t.sla_hours) AS sla_due_at, ROUND((epoch(s.as_of) - epoch(t.created_at)) / 3600.0, 1) AS age_hours, CASE WHEN t.sla_hours IS NULL THEN NULL ELSE s.as_of > t.created_at + to_hours(t.sla_hours) END AS is_past_sla, t.dq_status_date_conflict AS possibly_already_resolved, t.enrichment_confidence, ROW_NUMBER() OVER (ORDER BY COALESCE(t.is_safety_hazard, false) DESC, CASE t.inherent_severity WHEN 'critical' THEN 1 WHEN 'high' THEN 2 WHEN 'medium' THEN 3 WHEN 'low' THEN 4 ELSE 5 END, COALESCE(t.priority_rank, 5), t.created_at, t.ticket_id) AS risk_rank FROM silver.tickets t CROSS JOIN snap s WHERE NOT t.is_confirmed_duplicate AND NOT t.is_closed AND (COALESCE(t.is_safety_hazard, false) OR t.inherent_severity = 'critical' OR t.priority = 'Critical')
```
