-- Gold 1. SLA compliance by month x category x priority.
-- Question: are we meeting our response commitments, and where are we not?
-- Only tickets with a valid SLA tier, a valid duration and a closed status are
-- "measurable"; the denominator is published so nobody over-reads a thin percentage.
CREATE OR REPLACE TABLE gold.sla_compliance_monthly AS
SELECT
    created_month,
    category,
    priority,
    count(*)                                              AS tickets,
    count(*) FILTER (WHERE is_closed)                     AS closed_tickets,
    count(*) FILTER (WHERE NOT is_closed OR is_closed IS NULL) AS open_tickets,
    count(sla_met)                                        AS sla_measurable_tickets,
    count(*) FILTER (WHERE sla_met)                       AS sla_met_tickets,
    round(100.0 * count(*) FILTER (WHERE sla_met) / nullif(count(sla_met), 0), 1) AS sla_met_pct,
    round(median(resolution_hours), 1)                    AS median_resolution_hours,
    round(quantile_cont(resolution_hours, 0.9), 1)        AS p90_resolution_hours,
    count(*) FILTER (WHERE is_safety_hazard)              AS safety_hazard_tickets,
    max(_gold_built_at)                                   AS _gold_built_at
FROM gold.fct_tickets
WHERE created_month IS NOT NULL
GROUP BY ALL;
