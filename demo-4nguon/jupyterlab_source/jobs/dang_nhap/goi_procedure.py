"""Mỗi sáng ra lệnh cho Oracle tính lại 5 ngày gần nhất."""
import os
from datetime import date, timedelta

import oracledb

den = date.today()
tu = den - timedelta(days=5)
conn = oracledb.connect(user=os.environ["ORA_USER"], password=os.environ["ORA_PWD"], dsn=os.environ["ORA_DSN"])
cur = conn.cursor()
cur.execute("begin PKG_DANG_NHAP.cap_nhat(:tu, :den); end;", tu=tu, den=den)
conn.commit()
