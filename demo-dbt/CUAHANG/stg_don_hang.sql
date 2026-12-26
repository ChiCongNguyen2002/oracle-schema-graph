-- Dữ liệu mẫu, không phải code thật
SELECT
    ma_don,
    ma_khach,
    CAST(ngay_dat AS date) AS ngay_dat,
    so_tien,
    UPPER(trang_thai) AS trang_thai
FROM {{ source('ban_hang', 'don_hang') }}
WHERE ma_don IS NOT NULL
