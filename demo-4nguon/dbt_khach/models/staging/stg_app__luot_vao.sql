SELECT ma_may, ma_khach, luc_vao, to_date(luc_vao) AS ngay
FROM {{ source('app', 'luot_vao') }}
WHERE bi_chan = 0
