-- Silver, step 1: typed, standardised, deduplicated tickets (deterministic rules only).
-- Every rule has an ID (R01...) that matches the cleaning-rules table in the README.
-- {building_pattern} is filled in by pipeline/silver.py from silver.ref_building.

-- R02: tokens that mean "no value" in this source.
CREATE OR REPLACE MACRO clean_text(x) AS
    CASE WHEN lower(trim(x)) IN ('', 'n/a', 'na', 'null', 'none', 'tbd', '???', 'unknown',
                                 'error', '-', '.', 'asap', 'not a date', 'never', 'pending')
         THEN NULL ELSE regexp_replace(trim(x), '\s+', ' ', 'g') END;

-- R03: one parser for the 8 timestamp formats seen in the data. Slash and dash dates are
-- US month-first: the first part is never > 12, while the second part is > 12 in 1,863
-- rows. Results outside a plausible window are treated as unparseable.
CREATE OR REPLACE MACRO parse_ts(x) AS (
    SELECT CASE WHEN ts BETWEEN TIMESTAMP '2015-01-01'
                            AND current_timestamp::TIMESTAMP + INTERVAL 1 DAY THEN ts END
    FROM (SELECT CASE
        WHEN regexp_full_match(trim(x), '[0-9]{{10}}') THEN to_timestamp(trim(x)::BIGINT)::TIMESTAMP
        ELSE try_strptime(trim(x), ['%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d',
                                    '%m/%d/%Y %I:%M %p', '%m/%d/%Y', '%m-%d-%Y %H:%M:%S',
                                    '%d-%b-%Y %H:%M'])
        END AS ts));

-- R07: free-text normalisation key. Same issue, different building, room number or asset
-- id -> same key, so ~10k descriptions collapse to 87 templates for classification.
CREATE OR REPLACE MACRO description_template(x) AS
    nullif(trim(regexp_replace(regexp_replace(regexp_replace(regexp_replace(
        lower(clean_text(x)),
        '{building_pattern}', '<bldg>', 'g'),
        '[0-9]+', '#', 'g'),
        '\b[a-z]-#', '<asset>', 'g'),
        '\s+', ' ', 'g')), '');

-- R01 + R10: rows that are not real tickets go to quarantine with a reason (never deleted).
CREATE OR REPLACE TABLE silver.tickets_quarantine AS
SELECT b.*,
       CASE WHEN NOT regexp_full_match(trim(b.ticket_id), 'TKT-[0-9]+') THEN 'R01 invalid ticket_id'
            ELSE 'R10 test/junk record' END AS reject_reason
FROM bronze.raw_tickets b
WHERE NOT regexp_full_match(trim(b.ticket_id), 'TKT-[0-9]+')
   OR EXISTS (SELECT 1 FROM silver.ref_junk_markers j
              WHERE (j.column_name = 'submitted_by' AND j.raw_value = lower(trim(b.submitted_by)))
                 OR (j.column_name = 'description'  AND j.raw_value = lower(trim(b.description)))
                 OR (j.column_name = 'category'     AND j.raw_value = lower(trim(b.category)))
                 OR (j.column_name = 'building'     AND j.raw_value = lower(trim(b.building))));

CREATE OR REPLACE TABLE silver.tickets_base AS
WITH valid AS (
    SELECT b.* FROM bronze.raw_tickets b
    ANTI JOIN silver.tickets_quarantine q USING (_source_file, _source_line)
),
latest AS (
    -- R11 dedup: one row per ticket_id; the most recently ingested version wins
    -- (an incremental file re-sending a ticket is an update, not a new ticket).
    SELECT * FROM valid
    QUALIFY row_number() OVER (PARTITION BY trim(ticket_id)
                               ORDER BY _ingested_at DESC, _source_line DESC) = 1
),
swapped AS (
    -- R06: in some rows category and description were swapped at source (the description
    -- shows up, truncated to 60 chars, in `category`). Detect: the description is a known
    -- category label and the category is not.
    SELECT l.*,
           coalesce((cd.raw_value IS NOT NULL OR ud.raw_value IS NOT NULL)
                    AND cc.raw_value IS NULL AND uc.raw_value IS NULL
                    AND clean_text(l.category) IS NOT NULL, false) AS is_swapped
    FROM latest l
    LEFT JOIN silver.ref_category_map cc ON cc.raw_value = lower(trim(l.category))
    LEFT JOIN silver.ref_uninformative_categories uc ON uc.raw_value = lower(trim(l.category))
    LEFT JOIN silver.ref_category_map cd ON cd.raw_value = lower(trim(l.description))
    LEFT JOIN silver.ref_uninformative_categories ud ON ud.raw_value = lower(trim(l.description))
),
typed AS (
    SELECT
        trim(s.ticket_id)                                         AS ticket_id,
        parse_ts(s.created_at)                                    AS created_at,
        parse_ts(s.resolved_at)                                   AS resolved_at,
        clean_text(s.resolved_at) IS NOT NULL                     AS has_resolved_raw,
        clean_text(CASE WHEN s.is_swapped THEN s.description ELSE s.category END) AS category_raw,
        clean_text(CASE WHEN s.is_swapped THEN s.category ELSE s.description END) AS description,
        s.is_swapped                                              AS dq_category_swapped,
        pm.priority_std                                           AS priority,      -- R04
        pm.priority_rank,
        sm.status_std                                             AS status,        -- R04
        sm.is_closed,
        bld.building                                              AS building,      -- R05
        coalesce(pe.person_std, clean_text(s.submitted_by))     AS submitted_by,  -- R08
        coalesce(am.assignee_std, 'Unassigned')                   AS assigned_to,   -- R08
        coalesce(am.assignee_type, 'unassigned')                  AS assignee_type,
        clean_text(s.resolution_notes)                            AS resolution_notes,
        -- R09: money. Strip $ and commas; text tokens and negative sentinels (-1) -> NULL.
        try_cast(regexp_replace(trim(s.cost), '[$,]', '', 'g') AS DECIMAL(12,2)) AS cost_parsed,
        clean_text(s.cost) IS NOT NULL                            AS has_cost_raw,
        -- R09: SLA. Only the contract tiers 4/8/24/48/72 h are real; 0, -1 and 999 are sentinels.
        CASE WHEN try_cast(trim(s.sla_hours) AS INTEGER) IN (4, 8, 24, 48, 72)
             THEN try_cast(trim(s.sla_hours) AS INTEGER) END      AS sla_hours,
        s._row_hash AS _bronze_row_hash, s._source_file, s._source_line, s._ingested_at
    FROM swapped s
    LEFT JOIN silver.ref_priority_map pm ON pm.raw_value = lower(trim(s.priority))
    LEFT JOIN silver.ref_status_map   sm ON sm.raw_value = lower(trim(s.status))
    LEFT JOIN silver.ref_person_map   pe ON pe.raw_value = lower(trim(s.submitted_by))
    LEFT JOIN silver.ref_assignee_map am ON am.raw_value = lower(trim(s.assigned_to))
    LEFT JOIN silver.ref_building    bld ON bld.building = trim(s.building)
)
SELECT
    t.* EXCLUDE (cost_parsed, has_cost_raw, has_resolved_raw),
    CASE WHEN t.cost_parsed >= 0 THEN t.cost_parsed END           AS cost_usd,
    t.has_cost_raw AND NOT coalesce(t.cost_parsed >= 0, false)    AS dq_cost_invalid,
    cm.category_std                                               AS category_from_field,  -- R06
    description_template(t.description)                          AS description_template,
    -- R12: structured entities pulled from free text with regex (deterministic and free).
    -- The building name is removed first so "HQ Floor 2" is not read as a floor number.
    coalesce(
        nullif(regexp_extract(regexp_replace(t.description, '{building_pattern}', '', 'gi'),
                              '(?i)\bfloors? ([0-9]+)', 1), ''),
        nullif(regexp_extract(regexp_replace(t.description, '{building_pattern}', '', 'gi'),
                              '(?i)\b([0-9]+)(?:st|nd|rd|th)? floor', 1), ''))::INTEGER AS floor_no,
    nullif(regexp_extract(t.description, '(?i)\b(?:room|desk|spot|cubicle) ([0-9]+)', 1), '') AS room_or_desk,
    nullif(regexp_extract(t.description, '\b([A-Z]-[0-9]{{3}})\b', 1), '')               AS asset_id,
    -- R13: facts in the resolution notes.
    nullif('TKT-' || regexp_extract(t.resolution_notes, '(?i)duplicate of ticket #([0-9]+)', 1), 'TKT-')
                                                                  AS duplicate_of_ticket_id,
    nullif(lower(regexp_extract(t.resolution_notes, '(?i)root cause: ([^.]+)', 1)), '') AS root_cause,
    -- R03 / R14: flags, not deletions.
    t.created_at IS NULL                                          AS dq_created_unparsed,
    t.resolved_at IS NULL AND t.has_resolved_raw                  AS dq_resolved_unparsed,
    coalesce(t.resolved_at < t.created_at, false)                 AS dq_resolved_before_created,
    coalesce((t.is_closed AND t.resolved_at IS NULL)
             OR (NOT t.is_closed AND t.resolved_at IS NOT NULL), false) AS dq_status_date_conflict,
    CASE WHEN t.resolved_at >= t.created_at
         THEN round(date_diff('minute', t.created_at, t.resolved_at) / 60.0, 2) END AS resolution_hours
FROM typed t
LEFT JOIN silver.ref_category_map cm ON cm.raw_value = lower(t.category_raw);
