-- Không bắt buộc. Xuất kết quả ra file: tables.csv
-- Mô tả của từng bảng, để hình ghi được tên dễ hiểu thay cho tên kỹ thuật.
SELECT owner, table_name, comments
FROM all_tab_comments
WHERE owner IN ('TEN_SCHEMA')
  AND comments IS NOT NULL
ORDER BY owner, table_name;
