-- Silver, step 2: join the semantic enrichment (one row per description template) onto
-- the deterministic base, and derive the fields that depend on it.
CREATE OR REPLACE TABLE silver.tickets AS
SELECT
    b.*,
    -- R15: the operator's category wins when it maps to the taxonomy; otherwise
    -- ("Other", "Misc", blank, swapped) the category comes from the description.
    coalesce(b.category_from_field, e.category_std)              AS category_std,
    CASE WHEN b.category_from_field IS NOT NULL THEN 'source_field'
         WHEN e.category_std IS NOT NULL THEN 'description:' || e.source END AS category_source,
    e.category_std                                               AS category_from_description,
    coalesce(b.category_from_field <> e.category_std, false)     AS dq_category_conflict,
    e.issue_type,
    e.is_safety_hazard,
    e.severity                                                   AS inherent_severity,
    e.source                                                     AS enrichment_source,
    e.confidence                                                 AS enrichment_confidence,
    -- R13: a "Duplicate of ticket #N" note is only trusted when ticket N exists and
    -- describes the same issue. Unconfirmed claims are kept but not excluded.
    coalesce(d.description_template = b.description_template, false) AS is_confirmed_duplicate,
    CASE WHEN b.is_closed AND b.resolution_hours IS NOT NULL AND b.sla_hours IS NOT NULL
         THEN b.resolution_hours <= b.sla_hours END              AS sla_met,
    $run_id                                                      AS _silver_run_id,
    current_timestamp::TIMESTAMP                                 AS _silver_built_at
FROM silver.tickets_base b
LEFT JOIN silver.description_enrichment e USING (description_template)
LEFT JOIN silver.tickets_base d ON d.ticket_id = b.duplicate_of_ticket_id;
