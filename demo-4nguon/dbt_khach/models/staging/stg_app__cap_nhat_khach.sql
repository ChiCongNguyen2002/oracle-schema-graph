SELECT ma_may, ma_khach, to_date(luc) AS ngay
FROM {{ source('app', 'cap_nhat_khach') }}
WHERE ma_khach IS NOT NULL
