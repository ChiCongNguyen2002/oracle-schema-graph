PROCEDURE PR_SUA_TAY_ADHOC(p_ngay DATE) IS
BEGIN
  UPDATE tb_dang_nhap SET so_lan_vao = 1 WHERE ngay = p_ngay AND so_lan_vao IS NULL;
  COMMIT;
END;
