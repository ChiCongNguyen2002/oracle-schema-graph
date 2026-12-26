PROCEDURE PR_KHACH_QUAY_LAI IS
BEGIN
  DELETE FROM tb_khach_quay_lai WHERE thang = TRUNC(SYSDATE, 'MM');

  INSERT INTO tb_khach_quay_lai (thang, so_khach, so_quay_lai, ti_le)
  SELECT TRUNC(a.ngay, 'MM'), COUNT(DISTINCT a.ma_khach), COUNT(DISTINCT b.ma_khach),
         ROUND(COUNT(DISTINCT b.ma_khach) / COUNT(DISTINCT a.ma_khach) * 100, 2)
  FROM tb_dang_nhap a
  LEFT JOIN tb_dang_nhap b ON b.ma_khach = a.ma_khach AND b.muc = 'thang' AND b.ngay = ADD_MONTHS(a.ngay, 1)
  WHERE a.muc = 'thang'
  GROUP BY TRUNC(a.ngay, 'MM');
  COMMIT;
END;
