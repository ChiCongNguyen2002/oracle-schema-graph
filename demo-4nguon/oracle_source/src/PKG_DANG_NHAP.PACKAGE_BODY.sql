PACKAGE BODY PKG_DANG_NHAP AS

  PROCEDURE ghi_log(p_viec VARCHAR2) IS
  BEGIN
    INSERT INTO tb_nhat_ky (viec, luc) VALUES (p_viec, SYSDATE);
  END ghi_log;

  -- Gắn thêm hợp đồng, ưu đãi, thông báo vào từng lượt đăng nhập
  PROCEDURE ghep_thong_tin(p_tu DATE, p_den DATE) IS
  BEGIN
    EXECUTE IMMEDIATE 'TRUNCATE TABLE banhang.tb_tmp_ghep';

    INSERT INTO tb_tmp_ghep (ma_khach, ngay, muc, so_lan_vao, phut_dung, co_hop_dong, so_uu_dai, thong_bao_cuoi)
    WITH hop_dong AS (
      SELECT h.ma_khach, COUNT(*) so_hd
      FROM tb_hop_dong h
      WHERE h.trang_thai = 'DANG_CHAY'
      GROUP BY h.ma_khach
    ), uu_dai AS (
      SELECT u.ma_khach, COUNT(u.ma_uu_dai) so_uu_dai
      FROM tb_uu_dai u
      WHERE u.han_dung >= p_tu
      GROUP BY u.ma_khach
    )
    SELECT d.ma_khach, d.ngay, d.muc, d.so_lan_vao, d.phut_dung,
           CASE WHEN h.so_hd > 0 THEN 1 ELSE 0 END,
           NVL(u.so_uu_dai, 0),
           (SELECT MAX(t.luc_gui) FROM tb_thong_bao t WHERE t.ma_khach = d.ma_khach AND t.luc_gui < d.ngay + 1)
    FROM tb_tmp_dang_nhap d
    LEFT JOIN hop_dong h ON h.ma_khach = d.ma_khach
    LEFT JOIN uu_dai u ON u.ma_khach = d.ma_khach
    WHERE d.ngay >= p_tu AND d.ngay < p_den;
  END ghep_thong_tin;

  PROCEDURE ghi_bang_chinh(p_tu DATE, p_den DATE) IS
  BEGIN
    DELETE FROM tb_dang_nhap WHERE ngay >= p_tu AND ngay < p_den;

    MERGE INTO tb_dang_nhap c
    USING tb_tmp_ghep g
    ON (c.ma_khach = g.ma_khach AND c.ngay = g.ngay AND c.muc = g.muc)
    WHEN MATCHED THEN UPDATE SET
      c.so_lan_vao = g.so_lan_vao,
      c.phut_dung = g.phut_dung,
      c.co_hop_dong = g.co_hop_dong,
      c.so_uu_dai = g.so_uu_dai,
      c.ngay_ghi = SYSDATE
    WHEN NOT MATCHED THEN INSERT (ma_khach, ngay, muc, so_lan_vao, phut_dung, co_hop_dong, so_uu_dai, thong_bao_cuoi, ngay_ghi)
      VALUES (g.ma_khach, g.ngay, g.muc, g.so_lan_vao, g.phut_dung, g.co_hop_dong, g.so_uu_dai, g.thong_bao_cuoi, SYSDATE);
    COMMIT;
  END ghi_bang_chinh;

  PROCEDURE cap_nhat(p_tu DATE, p_den DATE) IS
  BEGIN
    ghep_thong_tin(p_tu, p_den);
    ghi_bang_chinh(p_tu, p_den);
    ghi_log('cap_nhat');
  EXCEPTION
    WHEN OTHERS THEN
      ROLLBACK;
      ghi_log('LOI ' || SQLERRM);
      RAISE;
  END cap_nhat;

END PKG_DANG_NHAP;
