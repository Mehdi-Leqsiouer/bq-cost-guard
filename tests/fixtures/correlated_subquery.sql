SELECT a.id, (SELECT MAX(b.v) FROM `proj.ds.b` AS b WHERE b.k = a.k) AS m FROM `proj.ds.a` AS a
