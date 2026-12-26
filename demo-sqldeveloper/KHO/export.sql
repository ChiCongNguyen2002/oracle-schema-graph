--------------------------------------------------------
--  File created - Thursday-December-24-2026   
--------------------------------------------------------
--------------------------------------------------------
--  DDL for Table KHO
--------------------------------------------------------

  CREATE TABLE "WMS"."KHO" 
   (	"MA_KHO" NUMBER(10,0), 
	"TEN_KHO" VARCHAR2(100 BYTE), 
	"DIA_CHI" VARCHAR2(100 BYTE)
   ) ;
--------------------------------------------------------
--  DDL for Index PK_KHO
--------------------------------------------------------

  CREATE UNIQUE INDEX "WMS"."PK_KHO" ON "WMS"."KHO" ("MA_KHO") 
  ;
--  Constraints for Table KHO

  ALTER TABLE "WMS"."KHO" MODIFY ("MA_KHO" NOT NULL ENABLE);
  ALTER TABLE "WMS"."KHO" ADD CONSTRAINT "PK_KHO" PRIMARY KEY ("MA_KHO")
  USING INDEX  ENABLE;
--------------------------------------------------------
--  DDL for Table TON_KHO
--------------------------------------------------------

  CREATE TABLE "WMS"."TON_KHO" 
   (	"MA_KHO" NUMBER(10,0), 
	"MA_SP" NUMBER(10,0), 
	"SO_LUONG" NUMBER(10,0)
   ) ;

   COMMENT ON COLUMN "WMS"."TON_KHO"."MA_SP" IS 'Mã sản phẩm bên BANHANG';
--------------------------------------------------------
--  DDL for Index PK_TON_KHO
--------------------------------------------------------

  CREATE UNIQUE INDEX "WMS"."PK_TON_KHO" ON "WMS"."TON_KHO" ("MA_KHO", "MA_SP") 
  ;
--  Constraints for Table TON_KHO

  ALTER TABLE "WMS"."TON_KHO" MODIFY ("MA_KHO" NOT NULL ENABLE);
  ALTER TABLE "WMS"."TON_KHO" MODIFY ("MA_SP" NOT NULL ENABLE);
  ALTER TABLE "WMS"."TON_KHO" ADD CONSTRAINT "PK_TON_KHO" PRIMARY KEY ("MA_KHO", "MA_SP")
  USING INDEX  ENABLE;
--------------------------------------------------------
--  DDL for Table PHIEU_XUAT
--------------------------------------------------------

  CREATE TABLE "WMS"."PHIEU_XUAT" 
   (	"MA_PHIEU" NUMBER(10,0), 
	"MA_KHO" NUMBER(10,0), 
	"DON_HANG" NUMBER(10,0), 
	"NGAY_XUAT" DATE
   ) ;
--------------------------------------------------------
--  DDL for Index PK_PHIEU_XUAT
--------------------------------------------------------

  CREATE UNIQUE INDEX "WMS"."PK_PHIEU_XUAT" ON "WMS"."PHIEU_XUAT" ("MA_PHIEU") 
  ;
--  Constraints for Table PHIEU_XUAT

  ALTER TABLE "WMS"."PHIEU_XUAT" MODIFY ("MA_PHIEU" NOT NULL ENABLE);
  ALTER TABLE "WMS"."PHIEU_XUAT" ADD CONSTRAINT "PK_PHIEU_XUAT" PRIMARY KEY ("MA_PHIEU")
  USING INDEX  ENABLE;
--  Ref Constraints for Table TON_KHO

  ALTER TABLE "WMS"."TON_KHO" ADD CONSTRAINT "FK_TON_KHO" FOREIGN KEY ("MA_KHO")
	  REFERENCES "WMS"."KHO" ("MA_KHO") ENABLE;
--  Ref Constraints for Table PHIEU_XUAT

  ALTER TABLE "WMS"."PHIEU_XUAT" ADD CONSTRAINT "FK_PX_KHO" FOREIGN KEY ("MA_KHO")
	  REFERENCES "WMS"."KHO" ("MA_KHO") ENABLE;
--------------------------------------------------------
--  DDL for Procedure XUAT_KHO
--------------------------------------------------------

set define off;

  CREATE OR REPLACE EDITIONABLE PROCEDURE "WMS"."XUAT_KHO" (p_phieu NUMBER) AS
BEGIN
  MERGE INTO ton_kho t
  USING (SELECT * FROM phieu_xuat) p
  ON (t.ma_kho = p.ma_kho)
  WHEN MATCHED THEN UPDATE SET t.so_luong = t.so_luong - 1;

  FOR r IN (
    SELECT x.ma_phieu, d.trang_thai
    FROM phieu_xuat x
    JOIN ban_hang.don_hang@banhang d ON d.ma_don = x.don_hang
    WHERE x.ma_phieu = p_phieu
  ) LOOP
    NULL;
  END LOOP;
END;

/
