--------------------------------------------------------
--  DDL for Table CHAM_CONG
--------------------------------------------------------

  CREATE TABLE "HR"."CHAM_CONG" 
   (	"MA_NV" NUMBER(10,0), 
	"NGAY" DATE, 
	"SO_GIO" NUMBER(4,1)
   ) ;
--------------------------------------------------------
--  DDL for Index PK_CHAM_CONG
--------------------------------------------------------

  CREATE UNIQUE INDEX "HR"."PK_CHAM_CONG" ON "HR"."CHAM_CONG" ("MA_NV", "NGAY") 
  ;
--  Constraints for Table CHAM_CONG

  ALTER TABLE "HR"."CHAM_CONG" MODIFY ("MA_NV" NOT NULL ENABLE);
  ALTER TABLE "HR"."CHAM_CONG" MODIFY ("NGAY" NOT NULL ENABLE);
  ALTER TABLE "HR"."CHAM_CONG" ADD CONSTRAINT "PK_CHAM_CONG" PRIMARY KEY ("MA_NV", "NGAY")
  USING INDEX  ENABLE;
