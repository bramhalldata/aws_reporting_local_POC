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
--   dlq_operations — NOT YET PORTED (placeholder blocks return zero/empty)
--   pipeline_health — NOT YET PORTED (placeholder blocks return zero/empty)
-- =============================================================================


-- =============================================================================
-- dlq_operations blocks
-- NOT YET PORTED TO ATHENA
-- These placeholder blocks return zero/empty results to allow bootstrap to
-- proceed. They do not reflect real metrics. Port these blocks to query
-- the appropriate Athena table before using dlq_operations in aws mode.
-- =============================================================================

-- [failures_last_24h]
-- NOT YET PORTED TO ATHENA — placeholder returns zero
SELECT 0 AS failures_last_24h
-- [end]


-- [failures_last_7d]
-- NOT YET PORTED TO ATHENA — placeholder returns zero
SELECT 0 AS failures_last_7d
-- [end]


-- [top_sites_by_failures]
-- NOT YET PORTED TO ATHENA — placeholder returns empty result set
SELECT '' AS site, 0 AS failures WHERE 1=0
-- [end]


-- [trend_30d]
-- NOT YET PORTED TO ATHENA — placeholder returns empty result set
SELECT date '2000-01-01' AS date, 0 AS failures WHERE 1=0
-- [end]


-- [top_sites_30d]
-- NOT YET PORTED TO ATHENA — placeholder returns empty result set
SELECT '' AS site, 0 AS failures WHERE 1=0
-- [end]


-- [exceptions_7d]
-- NOT YET PORTED TO ATHENA — placeholder returns empty result set
SELECT '' AS failure_type, 0 AS count WHERE 1=0
-- [end]


-- =============================================================================
-- pipeline_health blocks
-- NOT YET PORTED TO ATHENA
-- These placeholder blocks return zero/empty results to allow bootstrap to
-- proceed. They do not reflect real metrics. Port these blocks to query
-- the appropriate Athena table before using pipeline_health in aws mode.
-- =============================================================================

-- [pipeline_docs_24h]
-- NOT YET PORTED TO ATHENA — placeholder returns zero
SELECT 0 AS total_documents
-- [end]


-- [pipeline_active_sites_24h]
-- NOT YET PORTED TO ATHENA — placeholder returns zero
SELECT 0 AS active_sites
-- [end]


-- [pipeline_latest_event]
-- NOT YET PORTED TO ATHENA — placeholder returns a fixed sentinel timestamp
SELECT '2000-01-01T00:00:00Z' AS latest_event_timestamp
-- [end]


-- [pipeline_failures_by_type_24h]
-- NOT YET PORTED TO ATHENA — placeholder returns empty result set
SELECT '' AS failure_type, 0 AS count WHERE 1=0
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
