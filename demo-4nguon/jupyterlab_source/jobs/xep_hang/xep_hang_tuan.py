"""Xếp hạng từng tuần theo số khách vào app. Tính bằng pandas, tên bảng đích nằm trong config."""
import json

import numpy as np
import pandas as pd

from ket_noi import engine, ghi_bang

with open("bang.json") as f:
    cfg = json.load(f)

tuan = pd.read_sql("SELECT tuan, so_khach_vao, so_lan_vao, co_hop_dong FROM banhang.tb_kpi_tuan", engine)

# Bỏ tuần chưa có ai vào, rồi tính mỗi khách vào mấy lần
tuan = tuan[tuan["so_khach_vao"] > 0]
tuan["lan_moi_khach"] = tuan["so_lan_vao"] / tuan["so_khach_vao"]
tuan["hang"] = np.where(tuan["lan_moi_khach"] >= 5, "cao", "thuong")

theo_hang = tuan.groupby("hang").agg(so_tuan=("tuan", "nunique"), tong_khach=("so_khach_vao", "sum")).reset_index()
ghi_bang(theo_hang, cfg["dich"]["xep_hang"])
