-- Không bắt buộc. Xuất kết quả ra file: jobs.csv
-- Lịch chạy tự động: job nào gọi procedure nào.
SELECT owner, job_name, job_action, repeat_interval, enabled
FROM all_scheduler_jobs
WHERE owner IN ('TEN_SCHEMA')
ORDER BY owner, job_name;
