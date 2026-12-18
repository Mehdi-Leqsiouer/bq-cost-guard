SELECT id, ROW_NUMBER() OVER (ORDER BY created_at) AS rn FROM `proj.ds.events`
