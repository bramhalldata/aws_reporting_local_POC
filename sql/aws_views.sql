-- =============================================================================
-- aws_views.sql
--
-- SQL blocks for AWS / Athena execution mode.
--
-- These queries run against Athena and use Presto/Trino-compatible syntax.
-- They must NOT use DuckDB-specific syntax (TIMESTAMPTZ, GENERATE_SERIES, etc.)
--
-- For local/DuckDB SQL, see: sql/local_views.sql
--
-- PARAMETERIZATION
-- The publisher substitutes {report_ts} (an ISO-8601 UTC string) before
-- execution so that all metric windows are anchored to a single fixed point
-- in time.  Do NOT use now() or current_timestamp in these queries.
--
-- NAMED BLOCKS
-- The publisher parses named blocks delimited by:
--   -- [block_name]
--   ... SQL ...
--   -- [end]
--
-- PORT STATUS:
--   sent_to_udm    — FULLY PORTED (queries playbooks_reporting.sent_to_udm_daily)
--   dlq_operations — FULLY PORTED (queries playbooks_reporting.ccd_failures_daily)
--   pipeline_health — FULLY PORTED (queries playbooks_reporting.ccd_failures_daily)
-- =============================================================================


-- =============================================================================
-- dlq_operations blocks
-- Source table: playbooks_reporting.ccd_failures_daily
-- Assumes event_ts is stored as ISO-8601 string, e.g. 2026-04-15T12:34:56Z
-- =============================================================================

-- [failures_last_24h]
WITH base AS (
    SELECT
        from_iso8601_timestamp(event_ts) AS event_ts,
        site,
        failure_type,
        document_id
    FROM playbooks_reporting.ccd_failures_daily
)
SELECT COUNT(*) AS failures_last_24h
FROM base
WHERE event_ts >= date_add('hour', -24, from_iso8601_timestamp('{report_ts}'))
  AND event_ts <= from_iso8601_timestamp('{report_ts}')
-- [end]

-- [failures_last_7d]
WITH base AS (
    SELECT
        from_iso8601_timestamp(event_ts) AS event_ts,
        site,
        failure_type,
        document_id
    FROM playbooks_reporting.ccd_failures_daily
)
SELECT COUNT(*) AS failures_last_7d
FROM base
WHERE event_ts >= date_add('day', -7, from_iso8601_timestamp('{report_ts}'))
  AND event_ts <= from_iso8601_timestamp('{report_ts}')
-- [end]

-- [top_sites_by_failures]
WITH base AS (
    SELECT
        from_iso8601_timestamp(event_ts) AS event_ts,
        site,
        failure_type,
        document_id
    FROM playbooks_reporting.ccd_failures_daily
)
SELECT
    site,
    COUNT(*) AS failures
FROM base
WHERE event_ts >= date_add('day', -7, from_iso8601_timestamp('{report_ts}'))
  AND event_ts <= from_iso8601_timestamp('{report_ts}')
GROUP BY site
ORDER BY failures DESC
LIMIT 10
-- [end]

-- [trend_30d]
WITH date_series AS (
    SELECT date
    FROM UNNEST(
        sequence(
            CAST(date_add('day', -29, CAST(from_iso8601_timestamp('{report_ts}') AS date)) AS date),
            CAST(from_iso8601_timestamp('{report_ts}') AS date),
            INTERVAL '1' DAY
        )
    ) AS t(date)
),
base AS (
    SELECT
        from_iso8601_timestamp(event_ts) AS event_ts,
        site,
        failure_type,
        document_id
    FROM playbooks_reporting.ccd_failures_daily
),
daily_counts AS (
    SELECT
        CAST(event_ts AS date) AS date,
        COUNT(*) AS failures
    FROM base
    WHERE event_ts >= date_add('day', -30, from_iso8601_timestamp('{report_ts}'))
      AND event_ts <= from_iso8601_timestamp('{report_ts}')
    GROUP BY CAST(event_ts AS date)
)
SELECT
    ds.date,
    COALESCE(dc.failures, 0) AS failures
FROM date_series ds
LEFT JOIN daily_counts dc ON ds.date = dc.date
ORDER BY ds.date ASC
-- [end]

-- [top_sites_30d]
WITH base AS (
    SELECT
        from_iso8601_timestamp(event_ts) AS event_ts,
        site,
        failure_type,
        document_id
    FROM playbooks_reporting.ccd_failures_daily
)
SELECT
    site,
    COUNT(*) AS failures
FROM base
WHERE event_ts >= date_add('day', -30, from_iso8601_timestamp('{report_ts}'))
  AND event_ts <= from_iso8601_timestamp('{report_ts}')
GROUP BY site
ORDER BY failures DESC
LIMIT 10
-- [end]

-- [exceptions_7d]
WITH base AS (
    SELECT
        from_iso8601_timestamp(event_ts) AS event_ts,
        site,
        failure_type,
        document_id
    FROM playbooks_reporting.ccd_failures_daily
)
SELECT
    failure_type,
    COUNT(*) AS count
FROM base
WHERE event_ts >= date_add('day', -7, from_iso8601_timestamp('{report_ts}'))
  AND event_ts <= from_iso8601_timestamp('{report_ts}')
GROUP BY failure_type
ORDER BY count DESC
-- [end]

-- =============================================================================
-- pipeline_health blocks
-- Source table: playbooks_reporting.ccd_failures_daily
-- Assumes event_ts is stored as ISO-8601 string, e.g. 2026-04-15T12:34:56Z
-- =============================================================================

-- [pipeline_docs_24h]
WITH base AS (
    SELECT
        from_iso8601_timestamp(event_ts) AS event_ts,
        site,
        failure_type,
        document_id
    FROM playbooks_reporting.ccd_failures_daily
)
SELECT COUNT(DISTINCT document_id) AS total_documents
FROM base
WHERE event_ts >= date_add('hour', -24, from_iso8601_timestamp('{report_ts}'))
  AND event_ts <= from_iso8601_timestamp('{report_ts}')
-- [end]


-- [pipeline_active_sites_24h]
WITH base AS (
    SELECT
        from_iso8601_timestamp(event_ts) AS event_ts,
        site,
        failure_type,
        document_id
    FROM playbooks_reporting.ccd_failures_daily
)
SELECT COUNT(DISTINCT site) AS active_sites
FROM base
WHERE event_ts >= date_add('hour', -24, from_iso8601_timestamp('{report_ts}'))
  AND event_ts <= from_iso8601_timestamp('{report_ts}')
-- [end]


-- [pipeline_latest_event]
WITH base AS (
    SELECT
        from_iso8601_timestamp(event_ts) AS event_ts,
        site,
        failure_type,
        document_id
    FROM playbooks_reporting.ccd_failures_daily
)
SELECT MAX(event_ts) AS latest_event_timestamp
FROM base
-- [end]


-- [pipeline_failures_by_type_24h]
WITH base AS (
    SELECT
        from_iso8601_timestamp(event_ts) AS event_ts,
        site,
        failure_type,
        document_id
    FROM playbooks_reporting.ccd_failures_daily
)
SELECT
    failure_type,
    COUNT(*) AS count
FROM base
WHERE event_ts >= date_add('hour', -24, from_iso8601_timestamp('{report_ts}'))
  AND event_ts <= from_iso8601_timestamp('{report_ts}')
GROUP BY failure_type
ORDER BY count DESC
-- [end]


-- =============================================================================
-- sent_to_udm blocks — AWS Athena version
-- Source table: playbooks_reporting.sent_to_udm_daily
-- Uses Athena/Presto syntax (from_iso8601_timestamp, date_add, CAST AS date).
-- Column order in sent_to_udm_summary is the authoritative contract with
-- the publisher — do not reorder.
-- 0: total_regions_active  1: total_sites_active   2: total_ccds_sent
-- 3: earliest_event_ts     4: latest_event_ts
-- 5: regions_active_30d    6: sites_active_30d
-- =============================================================================

-- [sent_to_udm_summary]
WITH base AS (
    SELECT
        CAST(sent_date AS date) AS sent_date,
        region,
        site,
        ccd_count
    FROM playbooks_reporting.sent_to_udm_daily
),
recent_30d AS (
    SELECT *
    FROM base
    WHERE sent_date >= date_add('day', -29, CAST(from_iso8601_timestamp('{report_ts}') AS date))
      AND sent_date <= CAST(from_iso8601_timestamp('{report_ts}') AS date)
)
SELECT
    COUNT(DISTINCT region) AS total_regions_active,
    COUNT(DISTINCT site) AS total_sites_active,
    COALESCE(SUM(ccd_count), 0) AS total_ccds_sent,
    MIN(sent_date) AS earliest_event_ts,
    MAX(sent_date) AS latest_event_ts,
    (SELECT COUNT(DISTINCT region) FROM recent_30d) AS regions_active_30d,
    (SELECT COUNT(DISTINCT site) FROM recent_30d) AS sites_active_30d
FROM base;
-- [end]

-- [sent_to_udm_region_summary]
WITH base AS (
    SELECT
        CAST(sent_date AS date) AS sent_date,
        region,
        site,
        ccd_count
    FROM playbooks_reporting.sent_to_udm_daily
)
SELECT
    region,
    COUNT(DISTINCT site) AS site_count,
    COALESCE(SUM(ccd_count), 0) AS ccd_count,
    MIN(sent_date) AS first_seen,
    MAX(sent_date) AS last_seen
FROM base
GROUP BY region
ORDER BY region ASC;
-- [end]

-- [sent_to_udm_trend_30d]
WITH base AS (
    SELECT
        CAST(sent_date AS date) AS sent_date,
        region,
        site,
        ccd_count
    FROM playbooks_reporting.sent_to_udm_daily
)
SELECT
    sent_date AS date,
    COALESCE(SUM(ccd_count), 0) AS ccd_count
FROM base
WHERE sent_date >= date_add('day', -29, CAST(from_iso8601_timestamp('{report_ts}') AS date))
  AND sent_date <= CAST(from_iso8601_timestamp('{report_ts}') AS date)
GROUP BY sent_date
ORDER BY sent_date ASC;
-- [end]

-- [sent_to_udm_lifetime_detail]
WITH base AS (
    SELECT
        CAST(sent_date AS date) AS sent_date,
        region,
        site,
        ccd_count
    FROM playbooks_reporting.sent_to_udm_daily
)
SELECT
    region,
    site,
    COALESCE(SUM(ccd_count), 0) AS ccd_count,
    MIN(sent_date) AS first_seen,
    MAX(sent_date) AS last_seen
FROM base
GROUP BY region, site
ORDER BY region ASC, site ASC;
-- [end]

-- [sent_to_udm_recent_detail_30d]
WITH base AS (
    SELECT
        CAST(sent_date AS date) AS sent_date,
        region,
        site,
        ccd_count
    FROM playbooks_reporting.sent_to_udm_daily
)
SELECT
    region,
    site,
    COALESCE(SUM(ccd_count), 0) AS ccd_count,
    MIN(sent_date) AS first_seen_30d,
    MAX(sent_date) AS last_seen_30d
FROM base
WHERE sent_date >= date_add('day', -29, CAST(from_iso8601_timestamp('{report_ts}') AS date))
  AND sent_date <= CAST(from_iso8601_timestamp('{report_ts}') AS date)
GROUP BY region, site
ORDER BY region ASC, site ASC;
-- [end]
