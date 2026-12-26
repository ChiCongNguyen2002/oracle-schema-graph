-- Xuất kết quả ra file: keys.csv
SELECT k.owner, k.table_name, k.constraint_name, k.constraint_type, k.status,
       cc.position, cc.column_name,
       r.owner AS ref_owner, r.table_name AS ref_table, r.column_name AS ref_column
FROM all_constraints k
JOIN all_cons_columns cc
  ON cc.owner = k.owner AND cc.constraint_name = k.constraint_name
LEFT JOIN all_cons_columns r
  ON r.owner = k.r_owner AND r.constraint_name = k.r_constraint_name AND r.position = cc.position
WHERE k.owner IN ('TEN_SCHEMA')
  AND k.constraint_type IN ('P', 'U', 'R')
  AND k.table_name NOT LIKE 'BIN$%'
ORDER BY k.owner, k.table_name, k.constraint_name, cc.position;
