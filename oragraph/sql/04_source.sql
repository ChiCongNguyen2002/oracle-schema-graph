-- Xuất kết quả ra file: source.csv. Một file này chứa toàn bộ procedure, package của schema.
-- Cần để tìm proc và xem số từ đâu ra. Kiểm tra không có mật khẩu trong đó.
SELECT owner, name, type, line, text
FROM all_source
WHERE owner IN ('TEN_SCHEMA')
  AND type IN ('PROCEDURE', 'FUNCTION', 'PACKAGE BODY', 'TRIGGER')
ORDER BY owner, type, name, line;
