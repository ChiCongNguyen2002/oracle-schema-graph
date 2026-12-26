"""Chép lượt đăng nhập và số phút dùng app từ Hadoop sang Oracle. Dữ liệu và tên bảng đều là bịa."""
import json
from pyspark.sql import SparkSession

spark = SparkSession.builder.appName("DANG_NHAP").enableHiveSupport().getOrCreate()
SO_NGAY_LUI = 5

with open("config.json") as f:
    cfg = json.load(f)


def ghi_oracle(df, bang, mode="overwrite"):
    df.write.format("jdbc").options(url=cfg["url"], dbtable=bang, user=cfg["user"], password=cfg["password"]).mode(mode).save()


# Gộp số lượt vào với số phút dùng app, chỉ lấy vài ngày gần nhất
dang_nhap = spark.sql(f"""
    SELECT d.ma_khach, d.ngay, d.muc,
           MAX(d.so_lan_vao) AS so_lan_vao,
           ROUND(SUM(t.giay_dung) / 60) AS phut_dung
    FROM khach.dang_nhap_app d
    LEFT JOIN app.thiet_bi t ON t.ma_khach = d.ma_khach AND t.ngay = d.ngay
    WHERE d.ngay >= date_sub(current_date(), {SO_NGAY_LUI})
    GROUP BY d.ma_khach, d.ngay, d.muc
""")

ghi_oracle(dang_nhap, "banhang.tb_tmp_dang_nhap")
