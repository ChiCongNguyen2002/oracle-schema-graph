WITH top_khach AS (
    SELECT ma_khach, thang, so_don, tong_tien, hang
    FROM {{ ref('int_khach_theo_thang') }}
    WHERE hang <= 10
)

SELECT
    t.thang,
    t.hang,
    k.ho_ten,
    COALESCE(k.tinh, 'Không rõ') AS tinh,
    t.so_don,
    t.tong_tien
FROM top_khach AS t
LEFT JOIN {{ source('ban_hang', 'khach_hang') }} AS k ON k.ma_khach = t.ma_khach
