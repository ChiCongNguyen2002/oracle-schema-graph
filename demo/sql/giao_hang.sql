-- join bằng khoá kép, và nhân viên với quản lý
SELECT s.shipment_id, i.qty
FROM shipments s
JOIN order_items i ON i.order_id = s.order_id AND i.line_no = s.line_no;

SELECT emp_no FROM employees CONNECT BY PRIOR emp_no = manager_no;
