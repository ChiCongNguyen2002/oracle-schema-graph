# Luồng đăng nhập hằng ngày

1. `chep_sang_oracle.py` gom từ Hadoop, ghi đè `TB_TMP_DANG_NHAP`.
2. `goi_procedure.py` gọi `PKG_DANG_NHAP.cap_nhat`, ghi vào `TB_DANG_NHAP`.
3. Báo cáo quay lại và KPI tuần đọc `TB_DANG_NHAP`.

Chưa biết: cái gì gọi bước 1 và 2 mỗi ngày. Oracle không có job nào cho hai bước này.
