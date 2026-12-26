--------------------------------------------------------
--  DDL for Table PHONG_BAN
--------------------------------------------------------

  CREATE TABLE "HR"."PHONG_BAN" 
   (	"MA_PHONG" NUMBER(10,0), 
	"TEN_PHONG" VARCHAR2(100 BYTE)
   ) ;
--------------------------------------------------------
--  DDL for Index PK_PHONG_BAN
--------------------------------------------------------

  CREATE UNIQUE INDEX "HR"."PK_PHONG_BAN" ON "HR"."PHONG_BAN" ("MA_PHONG") 
  ;
--  Constraints for Table PHONG_BAN

  ALTER TABLE "HR"."PHONG_BAN" MODIFY ("MA_PHONG" NOT NULL ENABLE);
  ALTER TABLE "HR"."PHONG_BAN" ADD CONSTRAINT "PK_PHONG_BAN" PRIMARY KEY ("MA_PHONG")
  USING INDEX  ENABLE;
