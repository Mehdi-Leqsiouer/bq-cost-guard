-- top_terms is partitioned on refresh_date: without a filter on it, every partition is scanned (BQ014).
SELECT term FROM `bigquery-public-data.google_trends.top_terms` WHERE rank = 1
