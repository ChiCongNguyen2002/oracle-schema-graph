--------------------------------------------------------
--  DDL for Function TONG_GIO
--------------------------------------------------------

set define off;

  CREATE OR REPLACE EDITIONABLE FUNCTION "HR"."TONG_GIO" (p_nv NUMBER) RETURN NUMBER AS
  v NUMBER;
BEGIN
  SELECT SUM(c.so_gio) INTO v
  FROM cham_cong c JOIN nhan_vien n ON n.ma_nv = c.ma_nv
  WHERE n.ma_nv = p_nv;
  RETURN v;
END;

/
