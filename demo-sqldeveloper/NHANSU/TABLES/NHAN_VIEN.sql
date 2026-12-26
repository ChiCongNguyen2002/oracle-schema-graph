--------------------------------------------------------
--  DDL for Table NHAN_VIEN
--------------------------------------------------------

  CREATE TABLE "HR"."NHAN_VIEN" 
   (	"MA_NV" NUMBER(10,0), 
	"TEN_NV" VARCHAR2(100 BYTE), 
	"MA_PHONG" NUMBER(10,0), 
	"QUAN_LY" NUMBER(10,0)
   ) ;

   COMMENT ON COLUMN "HR"."NHAN_VIEN"."QUAN_LY" IS 'Mã nhân viên của quản lý';
--------------------------------------------------------
--  DDL for Index PK_NHAN_VIEN
--------------------------------------------------------

  CREATE UNIQUE INDEX "HR"."PK_NHAN_VIEN" ON "HR"."NHAN_VIEN" ("MA_NV") 
  ;
--  Constraints for Table NHAN_VIEN

  ALTER TABLE "HR"."NHAN_VIEN" MODIFY ("MA_NV" NOT NULL ENABLE);
  ALTER TABLE "HR"."NHAN_VIEN" ADD CONSTRAINT "PK_NHAN_VIEN" PRIMARY KEY ("MA_NV")
  USING INDEX  ENABLE;
