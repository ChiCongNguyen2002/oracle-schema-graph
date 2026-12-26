-- Không bắt buộc. Xuất kết quả ra file: source.csv
-- Đây là mã nguồn procedure/function/package. Kiểm tra không có mật khẩu trong đó.
SELECT owner, name, type, line, text
FROM all_source
WHERE owner IN ('TEN_SCHEMA')
  AND type IN ('PROCEDURE', 'FUNCTION', 'PACKAGE BODY', 'TRIGGER')
ORDER BY owner, type, name, line;
