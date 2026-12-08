-- Conformed ticket fact: one row per real ticket, the base for every gold mart.
-- Confirmed duplicates are excluded so counts are not inflated.
-- submitted_by (PII) and free text stay in silver: gold is for reporting, not lookup.
CREATE OR REPLACE TABLE gold.fct_tickets AS
SELECT
    ticket_id,
    created_at,
    date_trunc('month', created_at)::DATE          AS created_month,
    resolved_at,
    coalesce(building, 'Unknown')                  AS building,
    coalesce(category_std, 'Unclassified')         AS category,
    issue_type,
    coalesce(priority, 'Unknown')                  AS priority,
    priority_rank,
    coalesce(status, 'Unknown')                    AS status,
    is_closed,
    assigned_to,
    assignee_type,
    is_safety_hazard,
    inherent_severity,
    asset_id,
    floor_no,
    cost_usd,
    sla_hours,
    resolution_hours,
    sla_met,
    dq_created_unparsed OR dq_resolved_before_created OR dq_status_date_conflict AS has_date_issue,
    _silver_run_id                                 AS _source_run_id,
    current_timestamp::TIMESTAMP                   AS _gold_built_at
FROM silver.tickets
WHERE NOT is_confirmed_duplicate;
