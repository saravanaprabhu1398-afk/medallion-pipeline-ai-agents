# Gold design agent output

| model | role | grain | rows | checks | business question |
|---|---|---|---|---|---|
| sla_compliance | fact | ticket_id | 10240 | pass | The facilities director reviews monthly whether the company is meeting its service level agreements (SLAs) and must explain any misses to the COO. |
| site_activity | aggregate | building, category_std | 170 | pass | Site managers want to know which buildings and systems generate the most work, as well as current open safety risks. |
| vendor_performance | fact | assigned_to | 7 | pass | Vendor management renews contracts yearly and compares vendors and in-house crews on speed, SLA compliance, escalations, and cost. |
| maintenance_costs | aggregate | building, category_std | 170 | pass | Finance wants maintenance costs by building and category for next year's budget. |

## Star schema recommendation

Fact: **sla_compliance**

- site_activity: building, category_std (conformed with: maintenance_costs)
- vendor_performance: assigned_to (conformed with: )

The 'site_activity' dimension is shared between the site activity and maintenance costs models.

## SQL

### sla_compliance
_Caveats: 86.1% of tickets lack a usable SLA status (null or conflicting values)._

```sql
SELECT ticket_id, created_at, resolved_at, sla_hours, sla_met FROM silver.tickets WHERE is_confirmed_duplicate = false
```

### site_activity
_Caveats: Some tickets lack a usable SLA status (86.1% null or conflicting values)._

```sql
SELECT building, category_std, COUNT(ticket_id) AS ticket_count, SUM(CASE WHEN is_safety_hazard THEN 1 ELSE 0 END) AS safety_risk_count FROM silver.tickets WHERE is_confirmed_duplicate = false GROUP BY building, category_std
```

### vendor_performance
_Caveats: 48.1% of tickets lack a resolution time and 37.1% have no cost._

```sql
SELECT assigned_to, COUNT(ticket_id) AS ticket_count, SUM(CASE WHEN sla_met THEN 1 ELSE 0 END) / COUNT(ticket_id) * 100.0 AS sla_met_pct, AVG(resolution_hours) AS avg_resolution_time, SUM(cost_usd) AS total_cost FROM silver.tickets WHERE is_confirmed_duplicate = false AND assigned_to != 'Unassigned' GROUP BY assigned_to
```

### maintenance_costs
_Caveats: 37.1% of tickets have no cost._

```sql
SELECT building, category_std, SUM(cost_usd) AS total_cost FROM silver.tickets WHERE is_confirmed_duplicate = false AND cost_usd IS NOT NULL GROUP BY building, category_std
```
