--------------------------------------------------------
--  File created - bộ mẫu, không phải dữ liệu thật
--------------------------------------------------------
  CREATE TABLE "STG"."DON_HANG" ("MA_DON" NUMBER(12,0), "MA_KH" NUMBER(10,0), "MA_CN" VARCHAR2(10 BYTE), "NGAY_DAT" DATE, "LOAI_TIEN" VARCHAR2(3 BYTE), "PHI_SHIP" NUMBER(18,2), "TRANG_THAI" VARCHAR2(20 BYTE), CONSTRAINT "PK_STG_DON" PRIMARY KEY ("MA_DON"));
  CREATE TABLE "STG"."CHI_TIET_DON" ("MA_DON" NUMBER(12,0), "DONG" NUMBER(4,0), "MA_SP" VARCHAR2(20 BYTE), "SO_LUONG" NUMBER(10,0), "DON_GIA" NUMBER(18,2), "GIAM_GIA" NUMBER(18,2), CONSTRAINT "PK_STG_CT" PRIMARY KEY ("MA_DON", "DONG"));
  CREATE TABLE "STG"."KHACH_HANG" ("MA_KH" NUMBER(10,0), "HO_TEN" VARCHAR2(200 BYTE), "TINH" VARCHAR2(50 BYTE), "HANG_THE" VARCHAR2(10 BYTE), "NGAY_SUA" DATE, CONSTRAINT "PK_STG_KH" PRIMARY KEY ("MA_KH"));
  CREATE TABLE "STG"."HOAN_TRA" ("MA_HOAN" NUMBER(12,0), "MA_DON" NUMBER(12,0), "SO_TIEN" NUMBER(18,2), "NGAY_HOAN" DATE, CONSTRAINT "PK_STG_HT" PRIMARY KEY ("MA_HOAN"));
  CREATE TABLE "DWH"."DIM_KHACH_HANG" ("SK_KH" NUMBER(12,0), "MA_KH" NUMBER(10,0), "HO_TEN" VARCHAR2(200 BYTE), "TINH" VARCHAR2(50 BYTE), "HANG_THE" VARCHAR2(10 BYTE), "TU_NGAY" DATE, "DEN_NGAY" DATE, "HIEN_TAI" CHAR(1 BYTE), CONSTRAINT "PK_DIM_KH" PRIMARY KEY ("SK_KH"));
  CREATE TABLE "DWH"."DIM_CHI_NHANH" ("MA_CN" VARCHAR2(10 BYTE), "TEN_CN" VARCHAR2(100 BYTE), "MA_CN_CHA" VARCHAR2(10 BYTE), "VUNG" VARCHAR2(20 BYTE), CONSTRAINT "PK_DIM_CN" PRIMARY KEY ("MA_CN"));
  CREATE TABLE "DWH"."TY_GIA" ("NGAY" DATE, "LOAI_TIEN" VARCHAR2(3 BYTE), "TY_GIA" NUMBER(18,6), CONSTRAINT "PK_TY_GIA" PRIMARY KEY ("NGAY", "LOAI_TIEN"));
  CREATE GLOBAL TEMPORARY TABLE "DWH"."TMP_BAN_HANG" ("MA_DON" NUMBER(12,0), "SK_KH" NUMBER(12,0), "MA_CN" VARCHAR2(10 BYTE), "NGAY" DATE, "DOANH_THU" NUMBER(18,2), "HOAN_TRA" NUMBER(18,2), "SO_MAT_HANG" NUMBER(6,0));
  CREATE TABLE "DWH"."FCT_BAN_HANG" ("MA_DON" NUMBER(12,0), "SK_KH" NUMBER(12,0), "MA_CN" VARCHAR2(10 BYTE), "NGAY" DATE, "DOANH_THU" NUMBER(18,2), "HOAN_TRA" NUMBER(18,2), "SO_MAT_HANG" NUMBER(6,0), "NGAY_NAP" DATE, CONSTRAINT "PK_FCT_BH" PRIMARY KEY ("MA_DON"));
  CREATE TABLE "DWH"."NHAT_KY_CHAY" ("ID" NUMBER(12,0), "TEN_JOB" VARCHAR2(100 BYTE), "TRANG_THAI" VARCHAR2(20 BYTE), "NOI_DUNG" VARCHAR2(4000 BYTE), "LUC" DATE);
  CREATE TABLE "DWH"."LICH_SU_DOANH_THU" ("MA_DON" NUMBER(12,0), "CU" NUMBER(18,2), "MOI" NUMBER(18,2), "LUC" DATE);
  CREATE TABLE "RPT"."BC_THANG" ("THANG" DATE, "MA_CN" VARCHAR2(10 BYTE), "DOANH_THU" NUMBER(18,2), "SO_KHACH" NUMBER(10,0), "LUY_KE" NUMBER(18,2), "XEP_LOAI" VARCHAR2(10 BYTE), CONSTRAINT "PK_BC_THANG" PRIMARY KEY ("THANG", "MA_CN"));
  CREATE TABLE "RPT"."CHI_TIEU" ("THANG" DATE, "MA_CN" VARCHAR2(10 BYTE), "CHI_TIEU" NUMBER(18,2), CONSTRAINT "PK_CHI_TIEU" PRIMARY KEY ("THANG", "MA_CN"));
--------------------------------------------------------
--  DDL for View V_KHACH_HIEN_TAI
--------------------------------------------------------
  CREATE OR REPLACE FORCE EDITIONABLE VIEW "DWH"."V_KHACH_HIEN_TAI" ("SK_KH", "MA_KH", "HO_TEN", "TINH", "HANG_THE") AS 
  SELECT sk_kh, ma_kh, ho_ten, NVL(tinh, 'Không rõ'), DECODE(hang_the, 'V', 'Vàng', 'B', 'Bạc', 'Thường')
  FROM dim_khach_hang
  WHERE hien_tai = 'Y' WITH READ ONLY;
--------------------------------------------------------
--  DDL for View V_CAY_CHI_NHANH
--------------------------------------------------------
  CREATE OR REPLACE FORCE EDITIONABLE VIEW "DWH"."V_CAY_CHI_NHANH" ("MA_CN", "TEN_CN", "CAP", "DUONG_DAN", "GOC") AS 
  SELECT c.ma_cn, c.ten_cn, LEVEL, SYS_CONNECT_BY_PATH(c.ten_cn, ' / '), CONNECT_BY_ROOT c.ma_cn
  FROM dim_chi_nhanh c
  START WITH c.ma_cn_cha IS NULL
  CONNECT BY NOCYCLE PRIOR c.ma_cn = c.ma_cn_cha
  ORDER SIBLINGS BY c.ten_cn;
--------------------------------------------------------
--  DDL for View V_DOANH_THU_NGAY
--------------------------------------------------------
  CREATE OR REPLACE FORCE EDITIONABLE VIEW "RPT"."V_DOANH_THU_NGAY" ("NGAY", "VUNG", "TEN_CN", "HANG_THE", "DOANH_THU", "THUAN", "SO_DON", "TY_LE_HOAN") AS 
  SELECT /*+ PARALLEL(f 4) */ f.ngay, c.vung, c.ten_cn, k.hang_the,
       SUM(f.doanh_thu) doanh_thu,
       SUM(f.doanh_thu - NVL(f.hoan_tra, 0)) AS thuan,
       COUNT(*) so_don,
       CASE WHEN SUM(f.doanh_thu) = 0 THEN 0
            ELSE ROUND(SUM(NVL(f.hoan_tra, 0)) / SUM(f.doanh_thu) * 100, 2) END ty_le_hoan
  FROM dwh.fct_ban_hang f, dwh.dim_chi_nhanh c, dwh.v_khach_hien_tai k
  WHERE f.ma_cn = c.ma_cn (+)
    AND f.sk_kh = k.sk_kh (+)
    AND f.ngay >= ADD_MONTHS(TRUNC(SYSDATE, 'MM'), -12)
  GROUP BY f.ngay, c.vung, c.ten_cn, k.hang_the;
--------------------------------------------------------
--  DDL for View V_TOP_KHACH
--------------------------------------------------------
  CREATE OR REPLACE FORCE EDITIONABLE VIEW "RPT"."V_TOP_KHACH" ("TINH", "HO_TEN", "DOANH_THU", "HANG", "SO_VOI_THANG_TRUOC") AS 
  WITH theo_thang AS (
    SELECT f.sk_kh, TRUNC(f.ngay, 'MM') thang, SUM(f.doanh_thu) doanh_thu
    FROM dwh.fct_ban_hang f
    GROUP BY f.sk_kh, TRUNC(f.ngay, 'MM')
  ), so_sanh AS (
    SELECT t.sk_kh, t.thang, t.doanh_thu,
           LAG(t.doanh_thu) OVER (PARTITION BY t.sk_kh ORDER BY t.thang) thang_truoc
    FROM theo_thang t
  )
  SELECT x.tinh, x.ho_ten, x.doanh_thu, x.hang, x.chenh_lech
  FROM (
    SELECT k.tinh, k.ho_ten, s.doanh_thu, s.doanh_thu - s.thang_truoc AS chenh_lech,
           RANK() OVER (PARTITION BY k.tinh ORDER BY s.doanh_thu DESC) hang
    FROM so_sanh s JOIN dwh.v_khach_hien_tai k ON k.sk_kh = s.sk_kh
    WHERE s.thang = TRUNC(SYSDATE, 'MM')
      AND EXISTS (SELECT 1 FROM stg.don_hang d WHERE d.ma_kh = k.ma_kh AND d.trang_thai <> 'HUY')
  ) x
  WHERE x.hang <= 10;
--------------------------------------------------------
--  DDL for View V_DOANH_THU_VUNG
--------------------------------------------------------
  CREATE OR REPLACE FORCE EDITIONABLE VIEW "RPT"."V_DOANH_THU_VUNG" ("THANG", "BAC", "TRUNG", "NAM") AS 
  SELECT * FROM (
    SELECT b.thang, c.vung, b.doanh_thu
    FROM rpt.bc_thang b JOIN dwh.dim_chi_nhanh c USING (ma_cn)
  ) PIVOT (SUM(doanh_thu) FOR vung IN ('BAC' AS bac, 'TRUNG' AS trung, 'NAM' AS nam));
--------------------------------------------------------
--  DDL for View V_PHI_SHIP
--------------------------------------------------------
  CREATE OR REPLACE FORCE EDITIONABLE VIEW "RPT"."V_PHI_SHIP" ("MA_CN", "TIEN_HANG", "PHI_SHIP") AS 
  SELECT d.ma_cn, SUM(ct.so_luong * ct.don_gia), SUM(d.phi_ship)
  FROM stg.don_hang d
  JOIN stg.chi_tiet_don ct ON ct.ma_don = d.ma_don
  GROUP BY d.ma_cn;
--------------------------------------------------------
--  DDL for Trigger TRG_SUA_DOANH_THU
--------------------------------------------------------

  CREATE OR REPLACE EDITIONABLE TRIGGER "DWH"."TRG_SUA_DOANH_THU" 
AFTER UPDATE OF doanh_thu ON "DWH"."FCT_BAN_HANG"
FOR EACH ROW
WHEN (old.doanh_thu <> new.doanh_thu)
BEGIN
  INSERT INTO lich_su_doanh_thu (ma_don, cu, moi, luc)
  VALUES (:OLD.ma_don, :OLD.doanh_thu, :NEW.doanh_thu, SYSDATE);
END;
/
ALTER TRIGGER "DWH"."TRG_SUA_DOANH_THU" ENABLE;
--------------------------------------------------------
--  DDL for Function QUY_DOI
--------------------------------------------------------

  CREATE OR REPLACE EDITIONABLE FUNCTION "DWH"."QUY_DOI" (p_tien NUMBER, p_loai_tien VARCHAR2, p_ngay DATE)
RETURN NUMBER IS
  v_ty_gia NUMBER;
BEGIN
  IF p_loai_tien = 'VND' THEN
    RETURN p_tien;
  END IF;
  SELECT t.ty_gia INTO v_ty_gia
  FROM ty_gia t
  WHERE t.loai_tien = p_loai_tien
    AND t.ngay = (SELECT MAX(ngay) FROM ty_gia WHERE loai_tien = p_loai_tien AND ngay <= p_ngay);
  RETURN ROUND(p_tien * v_ty_gia, 0);
EXCEPTION
  WHEN NO_DATA_FOUND THEN
    RETURN NULL;
END;
/
--------------------------------------------------------
--  DDL for Package PKG_NAP_DWH
--------------------------------------------------------

  CREATE OR REPLACE EDITIONABLE PACKAGE "DWH"."PKG_NAP_DWH" AS
  PROCEDURE nap_khach_hang;
  PROCEDURE nap_ban_hang(p_ngay DATE, p_nap_lai VARCHAR2 DEFAULT 'N');
  PROCEDURE nap_bao_cao_thang(p_thang DATE);
  PROCEDURE chay_tat_ca(p_ngay DATE DEFAULT TRUNC(SYSDATE) - 1);
END PKG_NAP_DWH;
/
--------------------------------------------------------
--  DDL for Package Body PKG_NAP_DWH
--------------------------------------------------------

  CREATE OR REPLACE EDITIONABLE PACKAGE BODY "DWH"."PKG_NAP_DWH" AS

  c_ten_goi CONSTANT VARCHAR2(30) := 'PKG_NAP_DWH';

  PROCEDURE ghi_nhat_ky(p_job VARCHAR2, p_trang_thai VARCHAR2, p_noi_dung VARCHAR2) IS
    PRAGMA AUTONOMOUS_TRANSACTION;
  BEGIN
    INSERT INTO nhat_ky_chay VALUES (seq_nhat_ky.NEXTVAL, c_ten_goi || '.' || p_job, p_trang_thai, p_noi_dung, SYSDATE);
    COMMIT;
  END ghi_nhat_ky;

  -- Khách đổi tỉnh hoặc hạng thẻ thì đóng dòng cũ, mở dòng mới
  PROCEDURE nap_khach_hang IS
  BEGIN
    UPDATE dim_khach_hang d
    SET d.hien_tai = 'N',
        d.den_ngay = TRUNC(SYSDATE) - 1
    WHERE d.hien_tai = 'Y'
      AND EXISTS (SELECT 1 FROM stg.khach_hang s
                  WHERE s.ma_kh = d.ma_kh
                    AND (NVL(s.tinh, '#') <> NVL(d.tinh, '#') OR NVL(s.hang_the, '#') <> NVL(d.hang_the, '#')));

    INSERT INTO dim_khach_hang (sk_kh, ma_kh, ho_ten, tinh, hang_the, tu_ngay, den_ngay, hien_tai)
    SELECT seq_kh.NEXTVAL, s.ma_kh, INITCAP(TRIM(s.ho_ten)), s.tinh, s.hang_the,
           TRUNC(SYSDATE), DATE '9999-12-31', 'Y'
    FROM stg.khach_hang s
    LEFT JOIN dim_khach_hang d ON d.ma_kh = s.ma_kh AND d.hien_tai = 'Y'
    WHERE d.sk_kh IS NULL;

    ghi_nhat_ky('nap_khach_hang', 'XONG', SQL%ROWCOUNT || ' dòng mới');
  EXCEPTION
    WHEN OTHERS THEN
      ROLLBACK;
      ghi_nhat_ky('nap_khach_hang', 'LOI', SQLERRM);
      RAISE;
  END nap_khach_hang;

  PROCEDURE nap_ban_hang(p_ngay DATE, p_nap_lai VARCHAR2 DEFAULT 'N') IS
    v_so_dong NUMBER := 0;
  BEGIN
    EXECUTE IMMEDIATE 'TRUNCATE TABLE dwh.tmp_ban_hang';

    -- 1. Gom chi tiết về mỗi đơn một dòng
    INSERT INTO tmp_ban_hang (ma_don, sk_kh, ma_cn, ngay, doanh_thu, hoan_tra, so_mat_hang)
    SELECT d.ma_don, k.sk_kh, d.ma_cn, TRUNC(d.ngay_dat),
           quy_doi(SUM(ct.so_luong * ct.don_gia - NVL(ct.giam_gia, 0)), d.loai_tien, d.ngay_dat),
           0, COUNT(DISTINCT ct.ma_sp)
    FROM stg.don_hang d
    JOIN stg.chi_tiet_don ct ON ct.ma_don = d.ma_don
    LEFT JOIN dim_khach_hang k ON k.ma_kh = d.ma_kh AND k.hien_tai = 'Y'
    WHERE d.trang_thai IN ('HOAN_TAT', 'DA_GIAO')
      AND (d.ngay_dat >= p_ngay AND d.ngay_dat < p_ngay + 1 OR p_nap_lai = 'Y')
    GROUP BY d.ma_don, k.sk_kh, d.ma_cn, TRUNC(d.ngay_dat), d.loai_tien, d.ngay_dat;

    -- 2. Trừ tiền hoàn
    UPDATE tmp_ban_hang t
    SET t.hoan_tra = (SELECT NVL(SUM(h.so_tien), 0) FROM stg.hoan_tra h WHERE h.ma_don = t.ma_don)
    WHERE EXISTS (SELECT 1 FROM stg.hoan_tra h WHERE h.ma_don = t.ma_don);

    IF p_nap_lai = 'Y' THEN
      DELETE FROM fct_ban_hang WHERE ngay = TRUNC(p_ngay);
    END IF;

    -- 3. Ghi vào bảng chính
    MERGE INTO fct_ban_hang f
    USING tmp_ban_hang t
    ON (f.ma_don = t.ma_don)
    WHEN MATCHED THEN UPDATE SET
      f.doanh_thu = t.doanh_thu,
      f.hoan_tra = t.hoan_tra,
      f.so_mat_hang = t.so_mat_hang,
      f.ngay_nap = SYSDATE
      WHERE f.doanh_thu <> t.doanh_thu OR f.hoan_tra <> t.hoan_tra
    WHEN NOT MATCHED THEN INSERT (ma_don, sk_kh, ma_cn, ngay, doanh_thu, hoan_tra, so_mat_hang, ngay_nap)
      VALUES (t.ma_don, t.sk_kh, t.ma_cn, t.ngay, t.doanh_thu, t.hoan_tra, t.so_mat_hang, SYSDATE);

    v_so_dong := SQL%ROWCOUNT;
    COMMIT;
    ghi_nhat_ky('nap_ban_hang', 'XONG', v_so_dong || ' dòng');
  EXCEPTION
    WHEN OTHERS THEN
      ROLLBACK;
      ghi_nhat_ky('nap_ban_hang', 'LOI', SQLERRM);
      RAISE;
  END nap_ban_hang;

  PROCEDURE nap_bao_cao_thang(p_thang DATE) IS
    CURSOR c_chi_nhanh IS
      SELECT f.ma_cn, SUM(f.doanh_thu - f.hoan_tra) doanh_thu, COUNT(DISTINCT f.sk_kh) so_khach
      FROM fct_ban_hang f
      WHERE f.ngay >= p_thang AND f.ngay < ADD_MONTHS(p_thang, 1)
      GROUP BY f.ma_cn;
    v_chi_tieu NUMBER;
    v_luy_ke NUMBER;
    v_xep_loai VARCHAR2(10);
  BEGIN
    DELETE FROM rpt.bc_thang WHERE thang = p_thang;

    FOR r IN c_chi_nhanh LOOP
      SELECT NVL(MAX(ct.chi_tieu), 0) INTO v_chi_tieu
      FROM rpt.chi_tieu ct
      WHERE ct.thang = p_thang AND ct.ma_cn = r.ma_cn;

      SELECT NVL(SUM(b.doanh_thu), 0) INTO v_luy_ke
      FROM rpt.bc_thang b
      WHERE b.ma_cn = r.ma_cn AND b.thang >= TRUNC(p_thang, 'YYYY') AND b.thang < p_thang;

      v_luy_ke := v_luy_ke + r.doanh_thu;

      IF v_chi_tieu = 0 THEN
        v_xep_loai := 'CHUA_CO';
      ELSIF r.doanh_thu >= v_chi_tieu THEN
        v_xep_loai := 'DAT';
      ELSE
        v_xep_loai := CASE WHEN r.doanh_thu >= v_chi_tieu * 0.8 THEN 'GAN_DAT' ELSE 'CHUA_DAT' END;
      END IF;

      INSERT INTO rpt.bc_thang (thang, ma_cn, doanh_thu, so_khach, luy_ke, xep_loai)
      VALUES (p_thang, r.ma_cn, r.doanh_thu, r.so_khach, v_luy_ke, v_xep_loai);
    END LOOP;
    COMMIT;
  END nap_bao_cao_thang;

  PROCEDURE chay_tat_ca(p_ngay DATE DEFAULT TRUNC(SYSDATE) - 1) IS
  BEGIN
    nap_khach_hang;
    nap_ban_hang(p_ngay => p_ngay);
    nap_bao_cao_thang(TRUNC(p_ngay, 'MM'));
  END chay_tat_ca;

END PKG_NAP_DWH;
/
--------------------------------------------------------
--  DDL for Procedure DON_DU_LIEU
--------------------------------------------------------

  CREATE OR REPLACE EDITIONABLE PROCEDURE "DWH"."DON_DU_LIEU" (p_bang VARCHAR2, p_so_ngay NUMBER) AS
  TYPE t_ma IS TABLE OF fct_ban_hang.ma_don%TYPE;
  l_ma t_ma;
  v_sql VARCHAR2(4000);
BEGIN
  SELECT f.ma_don BULK COLLECT INTO l_ma
  FROM fct_ban_hang f
  WHERE f.ngay < SYSDATE - p_so_ngay;

  FORALL i IN 1 .. l_ma.COUNT
    DELETE FROM lich_su_doanh_thu WHERE ma_don = l_ma(i);

  v_sql := 'DELETE FROM ' || p_bang || ' WHERE luc < SYSDATE - :n';
  EXECUTE IMMEDIATE v_sql USING p_so_ngay;
  COMMIT;
END;
/
