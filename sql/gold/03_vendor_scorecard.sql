-- Gold 2. Vendor / crew scorecard.
-- Question: which assignees close work fast, within SLA, and at what cost?
-- Feeds contract renewals and the in-house vs outsource decision.
CREATE OR REPLACE TABLE gold.vendor_scorecard AS
SELECT
    assigned_to,
    assignee_type,
    count(*)                                              AS tickets,
    round(100.0 * count(*) FILTER (WHERE is_closed) / count(*), 1) AS closed_pct,
    count(*) FILTER (WHERE status = 'Escalated')          AS escalated_tickets,
    round(100.0 * count(*) FILTER (WHERE status = 'Escalated') / count(*), 1) AS escalated_pct,
    count(sla_met)                                        AS sla_measurable_tickets,
    round(100.0 * count(*) FILTER (WHERE sla_met) / nullif(count(sla_met), 0), 1) AS sla_met_pct,
    round(median(resolution_hours), 1)                    AS median_resolution_hours,
    count(cost_usd)                                       AS tickets_with_cost,
    round(sum(cost_usd), 2)                               AS total_cost_usd,
    round(avg(cost_usd), 2)                               AS avg_cost_usd,
    count(DISTINCT category)                              AS categories_served,
    mode(category)                                        AS main_category,
    max(_gold_built_at)                                   AS _gold_built_at
FROM gold.fct_tickets
GROUP BY ALL;
