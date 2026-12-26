-- Chạy đầu tiên để biết tên schema. Không cần xuất ra file.
SELECT owner, COUNT(*) AS so_bang
FROM all_tables
WHERE owner NOT IN ('SYS', 'SYSTEM', 'XDB', 'MDSYS', 'CTXSYS', 'WMSYS', 'OUTLN', 'DBSNMP')
GROUP BY owner
ORDER BY so_bang DESC;
