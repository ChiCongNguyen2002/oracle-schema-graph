{{ config(materialized='incremental') }}
-- Đếm số lần vào app của từng khách theo ngày, tuần, tháng
WITH ghep_ma AS (
    SELECT COALESCE(c.ma_khach, v.ma_khach) AS ma_khach, v.ngay, v.luc_vao
    FROM {{ ref('stg_app__luot_vao') }} v
    LEFT JOIN {{ ref('stg_app__cap_nhat_khach') }} c ON c.ma_may = v.ma_may AND c.ngay = v.ngay
),
chia_muc AS (
    SELECT ma_khach, ngay, 'ngay' AS muc, luc_vao FROM ghep_ma
    UNION ALL
    SELECT ma_khach, TRUNC(ngay, 'WEEK') AS ngay, 'tuan' AS muc, luc_vao FROM ghep_ma
    UNION ALL
    SELECT ma_khach, TRUNC(ngay, 'MONTH') AS ngay, 'thang' AS muc, luc_vao FROM ghep_ma
)
SELECT ma_khach, ngay, muc, COUNT(*) AS so_lan_vao, MIN(luc_vao) AS vao_dau
FROM chia_muc
GROUP BY ma_khach, ngay, muc
