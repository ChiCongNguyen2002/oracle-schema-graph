-- Bảng dùng chung của đội core: số lần vào app của từng khách mỗi ngày
SELECT ma_khach, ngay_nap AS ngay, COUNT(*) AS so_lan_vao
FROM {{ source('app', 'luot_vao') }}
WHERE ngay_nap >= date_sub(current_date(), 5)
GROUP BY ma_khach, ngay_nap
