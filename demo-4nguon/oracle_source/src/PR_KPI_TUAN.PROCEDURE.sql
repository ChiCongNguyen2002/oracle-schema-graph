PROCEDURE PR_KPI_TUAN(p_tuan DATE) IS
BEGIN
  INSERT INTO tb_kpi_tuan (tuan, so_khach_vao, so_lan_vao, co_hop_dong)
  SELECT p_tuan, COUNT(DISTINCT d.ma_khach), SUM(d.so_lan_vao), SUM(d.co_hop_dong)
  FROM tb_dang_nhap d
  WHERE d.muc = 'tuan' AND d.ngay = p_tuan;
  COMMIT;
END;
