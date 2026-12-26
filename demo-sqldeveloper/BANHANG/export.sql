--------------------------------------------------------
--  File created - Thursday-December-24-2026   
--------------------------------------------------------
--------------------------------------------------------
--  DDL for Sequence SEQ_DON_HANG
--------------------------------------------------------

   CREATE SEQUENCE  "BAN_HANG"."SEQ_DON_HANG"  MINVALUE 1 INCREMENT BY 1 START WITH 1 CACHE 20 ;
--------------------------------------------------------
--  DDL for Table KHACH_HANG
--------------------------------------------------------

  CREATE TABLE "KHACH"."KHACH_HANG" 
   (	"MA_KH" NUMBER(10,0), 
	"HO_TEN" VARCHAR2(100 BYTE), 
	"EMAIL" VARCHAR2(100 BYTE), 
	"MA_VUNG" NUMBER(10,0)
   ) ;

   COMMENT ON COLUMN "KHACH"."KHACH_HANG"."MA_KH" IS 'Mã khách hàng';

   COMMENT ON COLUMN "KHACH"."KHACH_HANG"."HO_TEN" IS 'Họ tên';

   COMMENT ON COLUMN "KHACH"."KHACH_HANG"."MA_VUNG" IS 'Vùng của khách';
--------------------------------------------------------
--  DDL for Index PK_KHACH_HANG
--------------------------------------------------------

  CREATE UNIQUE INDEX "KHACH"."PK_KHACH_HANG" ON "KHACH"."KHACH_HANG" ("MA_KH") 
  ;
--  Constraints for Table KHACH_HANG

  ALTER TABLE "KHACH"."KHACH_HANG" MODIFY ("MA_KH" NOT NULL ENABLE);
  ALTER TABLE "KHACH"."KHACH_HANG" ADD CONSTRAINT "PK_KHACH_HANG" PRIMARY KEY ("MA_KH")
  USING INDEX  ENABLE;
--------------------------------------------------------
--  DDL for Table VUNG
--------------------------------------------------------

  CREATE TABLE "KHACH"."VUNG" 
   (	"MA_VUNG" NUMBER(10,0), 
	"TEN_VUNG" VARCHAR2(100 BYTE)
   ) ;
--------------------------------------------------------
--  DDL for Index PK_VUNG
--------------------------------------------------------

  CREATE UNIQUE INDEX "KHACH"."PK_VUNG" ON "KHACH"."VUNG" ("MA_VUNG") 
  ;
--  Constraints for Table VUNG

  ALTER TABLE "KHACH"."VUNG" MODIFY ("MA_VUNG" NOT NULL ENABLE);
  ALTER TABLE "KHACH"."VUNG" ADD CONSTRAINT "PK_VUNG" PRIMARY KEY ("MA_VUNG")
  USING INDEX  ENABLE;
--------------------------------------------------------
--  DDL for Table DON_HANG
--------------------------------------------------------

  CREATE TABLE "BAN_HANG"."DON_HANG" 
   (	"MA_DON" NUMBER(10,0), 
	"MA_KH" NUMBER(10,0), 
	"MA_NV" NUMBER(10,0), 
	"NGAY_DAT" DATE DEFAULT SYSDATE, 
	"TRANG_THAI" VARCHAR2(20 BYTE)
   ) ;

   COMMENT ON COLUMN "BAN_HANG"."DON_HANG"."MA_DON" IS 'Mã đơn';

   COMMENT ON COLUMN "BAN_HANG"."DON_HANG"."MA_NV" IS 'Nhân viên bán, nằm ở database NHANSU';
--------------------------------------------------------
--  DDL for Index PK_DON_HANG
--------------------------------------------------------

  CREATE UNIQUE INDEX "BAN_HANG"."PK_DON_HANG" ON "BAN_HANG"."DON_HANG" ("MA_DON") 
  ;
--  Constraints for Table DON_HANG

  ALTER TABLE "BAN_HANG"."DON_HANG" MODIFY ("MA_DON" NOT NULL ENABLE);
  ALTER TABLE "BAN_HANG"."DON_HANG" ADD CONSTRAINT "PK_DON_HANG" PRIMARY KEY ("MA_DON")
  USING INDEX  ENABLE;
--------------------------------------------------------
--  DDL for Table CHI_TIET_DON
--------------------------------------------------------

  CREATE TABLE "BAN_HANG"."CHI_TIET_DON" 
   (	"MA_DON" NUMBER(10,0), 
	"DONG" NUMBER(10,0), 
	"MA_SP" NUMBER(10,0), 
	"SO_LUONG" NUMBER(10,0), 
	"DON_GIA" NUMBER(12,2)
   ) ;
--------------------------------------------------------
--  DDL for Index PK_CHI_TIET_DON
--------------------------------------------------------

  CREATE UNIQUE INDEX "BAN_HANG"."PK_CHI_TIET_DON" ON "BAN_HANG"."CHI_TIET_DON" ("MA_DON", "DONG") 
  ;
--  Constraints for Table CHI_TIET_DON

  ALTER TABLE "BAN_HANG"."CHI_TIET_DON" MODIFY ("MA_DON" NOT NULL ENABLE);
  ALTER TABLE "BAN_HANG"."CHI_TIET_DON" MODIFY ("DONG" NOT NULL ENABLE);
  ALTER TABLE "BAN_HANG"."CHI_TIET_DON" ADD CONSTRAINT "PK_CHI_TIET_DON" PRIMARY KEY ("MA_DON", "DONG")
  USING INDEX  ENABLE;
--------------------------------------------------------
--  DDL for Table SAN_PHAM
--------------------------------------------------------

  CREATE TABLE "BAN_HANG"."SAN_PHAM" 
   (	"MA_SP" NUMBER(10,0), 
	"TEN_SP" VARCHAR2(100 BYTE), 
	"GIA" NUMBER(12,2)
   ) ;
--------------------------------------------------------
--  DDL for Index PK_SAN_PHAM
--------------------------------------------------------

  CREATE UNIQUE INDEX "BAN_HANG"."PK_SAN_PHAM" ON "BAN_HANG"."SAN_PHAM" ("MA_SP") 
  ;
--  Constraints for Table SAN_PHAM

  ALTER TABLE "BAN_HANG"."SAN_PHAM" MODIFY ("MA_SP" NOT NULL ENABLE);
  ALTER TABLE "BAN_HANG"."SAN_PHAM" ADD CONSTRAINT "PK_SAN_PHAM" PRIMARY KEY ("MA_SP")
  USING INDEX  ENABLE;
--------------------------------------------------------
--  DDL for Table THANH_TOAN
--------------------------------------------------------

  CREATE TABLE "BAN_HANG"."THANH_TOAN" 
   (	"MA_TT" NUMBER(10,0), 
	"SO_DON" NUMBER(10,0), 
	"SO_TIEN" NUMBER(12,2), 
	"NGAY_TT" DATE
   ) ;
--------------------------------------------------------
--  DDL for Index PK_THANH_TOAN
--------------------------------------------------------

  CREATE UNIQUE INDEX "BAN_HANG"."PK_THANH_TOAN" ON "BAN_HANG"."THANH_TOAN" ("MA_TT") 
  ;
--  Constraints for Table THANH_TOAN

  ALTER TABLE "BAN_HANG"."THANH_TOAN" MODIFY ("MA_TT" NOT NULL ENABLE);
  ALTER TABLE "BAN_HANG"."THANH_TOAN" ADD CONSTRAINT "PK_THANH_TOAN" PRIMARY KEY ("MA_TT")
  USING INDEX  ENABLE;
--------------------------------------------------------
--  DDL for Table NHAT_KY
--------------------------------------------------------

  CREATE TABLE "BAN_HANG"."NHAT_KY" 
   (	"ID" NUMBER(10,0), 
	"NOI_DUNG" CLOB
   ) ;
--------------------------------------------------------
--  DDL for Index PK_NHAT_KY
--------------------------------------------------------

  CREATE UNIQUE INDEX "BAN_HANG"."PK_NHAT_KY" ON "BAN_HANG"."NHAT_KY" ("ID") 
  ;
--  Constraints for Table NHAT_KY

  ALTER TABLE "BAN_HANG"."NHAT_KY" MODIFY ("ID" NOT NULL ENABLE);
  ALTER TABLE "BAN_HANG"."NHAT_KY" ADD CONSTRAINT "PK_NHAT_KY" PRIMARY KEY ("ID")
  USING INDEX  ENABLE;
REM INSERTING into BAN_HANG.SAN_PHAM
SET DEFINE OFF;
Insert into BAN_HANG.SAN_PHAM (MA_SP,TEN_SP,GIA) values (1,'DU_LIEU_THAT; khong duoc giu',10);
--  Ref Constraints for Table KHACH_HANG

  ALTER TABLE "KHACH"."KHACH_HANG" ADD CONSTRAINT "FK_KH_VUNG" FOREIGN KEY ("MA_VUNG")
	  REFERENCES "KHACH"."VUNG" ("MA_VUNG") ENABLE;
--  Ref Constraints for Table DON_HANG

  ALTER TABLE "BAN_HANG"."DON_HANG" ADD CONSTRAINT "FK_DON_KH" FOREIGN KEY ("MA_KH")
	  REFERENCES "KHACH"."KHACH_HANG" ("MA_KH") ENABLE;
--  Ref Constraints for Table CHI_TIET_DON

  ALTER TABLE "BAN_HANG"."CHI_TIET_DON" ADD CONSTRAINT "FK_CT_DON" FOREIGN KEY ("MA_DON")
	  REFERENCES "BAN_HANG"."DON_HANG" ("MA_DON") ENABLE;
--------------------------------------------------------
--  DDL for View V_DOANH_THU
--------------------------------------------------------

  CREATE OR REPLACE FORCE EDITIONABLE VIEW "BAN_HANG"."V_DOANH_THU" ("MA_DON", "HO_TEN", "TONG_TIEN") DEFAULT COLLATION "USING_NLS_COMP"  AS 
  SELECT d.ma_don, k.ho_ten, SUM(c.so_luong * c.don_gia)
FROM don_hang d
JOIN khach.khach_hang k ON k.ma_kh = d.ma_kh
JOIN chi_tiet_don c ON c.ma_don = d.ma_don
GROUP BY d.ma_don, k.ho_ten
;
--------------------------------------------------------
--  DDL for Synonym NHAN_VIEN
--------------------------------------------------------

  CREATE OR REPLACE EDITIONABLE SYNONYM "BAN_HANG"."NHAN_VIEN" FOR "HR"."NHAN_VIEN"@"NHANSU_LINK";
--------------------------------------------------------
--  DDL for Trigger TRG_DON_HANG
--------------------------------------------------------

set define off;

  CREATE OR REPLACE EDITIONABLE TRIGGER "BAN_HANG"."TRG_DON_HANG" 
AFTER UPDATE ON "BAN_HANG"."DON_HANG"
FOR EACH ROW
BEGIN
  INSERT INTO nhat_ky (id, noi_dung) VALUES (seq_don_hang.NEXTVAL, 'Doi trang thai');
END;

/
ALTER TRIGGER "BAN_HANG"."TRG_DON_HANG" ENABLE;
--------------------------------------------------------
--  DDL for Procedure DOI_SOAT
--------------------------------------------------------

set define off;

  CREATE OR REPLACE EDITIONABLE PROCEDURE "BAN_HANG"."DOI_SOAT" (p_ngay DATE) AS
BEGIN
  FOR r IN (
    SELECT d.ma_don, n.ten_nv, t.so_tien
    FROM don_hang d
    JOIN thanh_toan t ON t.so_don = d.ma_don
    LEFT JOIN nhan_vien n ON n.ma_nv = d.ma_nv
    WHERE d.ngay_dat = p_ngay
  ) LOOP
    pkg_don_hang.cap_nhat(r.ma_don, 'DA_DOI_SOAT');
  END LOOP;
END;

/
--------------------------------------------------------
--  DDL for Package PKG_DON_HANG
--------------------------------------------------------

  CREATE OR REPLACE EDITIONABLE PACKAGE "BAN_HANG"."PKG_DON_HANG" AS
  PROCEDURE cap_nhat(p_don NUMBER, p_trang_thai VARCHAR2);
  FUNCTION tong_tien(p_don NUMBER) RETURN NUMBER;
END;

/
--------------------------------------------------------
--  DDL for Package Body PKG_DON_HANG
--------------------------------------------------------

set define off;

  CREATE OR REPLACE EDITIONABLE PACKAGE BODY "BAN_HANG"."PKG_DON_HANG" AS
  PROCEDURE cap_nhat(p_don NUMBER, p_trang_thai VARCHAR2) IS
  BEGIN
    UPDATE don_hang SET trang_thai = p_trang_thai WHERE ma_don = p_don;
  END;

  FUNCTION tong_tien(p_don NUMBER) RETURN NUMBER IS
    v NUMBER;
  BEGIN
    SELECT SUM(c.so_luong * s.gia) INTO v
    FROM chi_tiet_don c, san_pham s
    WHERE c.ma_sp = s.ma_sp AND c.ma_don = p_don;
    RETURN v;
  END;
END;

/
