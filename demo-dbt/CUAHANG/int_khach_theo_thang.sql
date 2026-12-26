WITH don_xong AS (
    SELECT ma_khach, ma_don, so_tien, DATE_TRUNC('month', ngay_dat) AS thang
    FROM {{ ref('stg_don_hang') }}
    WHERE trang_thai = 'HOAN_TAT'
),

gom_thang AS (
    SELECT ma_khach, thang, COUNT(ma_don) AS so_don, SUM(so_tien) AS tong_tien
    FROM don_xong
    GROUP BY ma_khach, thang
),

xep_hang AS (
    SELECT
        ma_khach, thang, so_don, tong_tien,
        ROW_NUMBER() OVER (PARTITION BY thang ORDER BY tong_tien DESC) AS hang
    FROM gom_thang
)

SELECT ma_khach, thang, so_don, tong_tien, hang
FROM xep_hang
