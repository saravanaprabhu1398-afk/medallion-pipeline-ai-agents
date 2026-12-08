-- Gold 3. Building x category hotspots, with open safety risk and repeat assets.
-- Question: where should facilities spend next (capex, preventive maintenance), and
-- which open tickets are safety risks right now?
CREATE OR REPLACE TABLE gold.building_hotspots AS
WITH asset_repeats AS (
    SELECT building, asset_id, count(*) AS n
    FROM gold.fct_tickets WHERE asset_id IS NOT NULL GROUP BY ALL
)
SELECT
    f.building,
    f.category,
    count(*)                                                       AS tickets,
    count(*) FILTER (WHERE NOT f.is_closed)                        AS open_tickets,
    count(*) FILTER (WHERE f.is_safety_hazard)                     AS safety_hazard_tickets,
    count(*) FILTER (WHERE f.is_safety_hazard AND NOT f.is_closed) AS open_safety_hazards,
    count(*) FILTER (WHERE f.priority = 'Critical' AND NOT f.is_closed) AS open_critical,
    count(*) FILTER (WHERE a.n >= 2)                               AS repeat_asset_tickets,
    round(sum(f.cost_usd), 2)                                      AS total_cost_usd,
    round(100.0 * count(*) / sum(count(*)) OVER (PARTITION BY f.building), 1) AS pct_of_building_tickets,
    max(f._gold_built_at)                                          AS _gold_built_at
FROM gold.fct_tickets f
LEFT JOIN asset_repeats a USING (building, asset_id)
GROUP BY f.building, f.category;
