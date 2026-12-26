-- Không bắt buộc. Xuất kết quả ra file: views.csv
-- Cần Oracle 12c trở lên. Chỉ lấy 4000 ký tự đầu của mỗi view.
SELECT owner, view_name, text_length, text_vc AS text
FROM all_views
WHERE owner IN ('TEN_SCHEMA')
ORDER BY owner, view_name;
