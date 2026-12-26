-- Xuất kết quả ra file: columns.csv
-- Thay TEN_SCHEMA bằng tên schema thật, viết hoa. Nhiều schema: IN ('A', 'B')
SELECT c.owner, c.table_name, o.object_type, c.column_id, c.column_name,
       c.data_type, c.nullable, m.comments
FROM all_tab_columns c
JOIN all_objects o
  ON o.owner = c.owner AND o.object_name = c.table_name
 AND o.object_type IN ('TABLE', 'VIEW', 'MATERIALIZED VIEW')
LEFT JOIN all_col_comments m
  ON m.owner = c.owner AND m.table_name = c.table_name AND m.column_name = c.column_name
WHERE c.owner IN ('TEN_SCHEMA')
  AND c.table_name NOT LIKE 'BIN$%'
ORDER BY c.owner, c.table_name, c.column_id;
