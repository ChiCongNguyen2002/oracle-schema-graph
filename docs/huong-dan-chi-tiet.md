# Hướng dẫn chi tiết

Tài liệu tra cứu, cần phần nào đọc phần đó. Mới dùng lần đầu thì xem [README](../README.md) trước.

- [Xếp file của nhiều database](#xếp-file-của-nhiều-database)
- [Không dùng được Database Export](#không-dùng-được-database-export)
- [Màn hình Các lớp](#màn-hình-các-lớp)
- [Màn hình Quan hệ bảng](#màn-hình-quan-hệ-bảng)
- [Các loại liên kết và cách duyệt](#các-loại-liên-kết-và-cách-duyệt)
- [dbt](#dbt)
- [Tạo file để chia sẻ hoặc cho AI đọc](#tạo-file-để-chia-sẻ-hoặc-cho-ai-đọc)
- [Các lệnh](#các-lệnh)
- [Giới hạn](#giới-hạn)
- [Cấu trúc source](#cấu-trúc-source)

Lệnh trong tài liệu viết theo Windows. Trên Mac và Linux, thay `py` bằng `python3`.

## Xếp file của nhiều database

```
data/
├── BANHANG/export.sql          xuất ra một file
├── KHO/TABLES/...              hoặc tách nhiều file
│   └── PROCEDURES/...
└── NHANSU/export.sql
```

- Xuất một file hay nhiều file đều đọc được. File SQL cũ hay dùng cũng bỏ vào được, tool lấy thêm liên kết từ các lệnh join trong đó.
- Hai connection cho cùng kết quả ở `SELECT * FROM global_name;` thường là một database. Hãy để chung một thư mục.
- Chỉ lấy một môi trường, ví dụ PROD. Lấy cả DEV và UAT thì mọi bảng sẽ bị lặp.

**Tool nối các database thế nào**

- Lệnh join qua db link (`bang@LINK`), kể cả qua synonym: nối được. Nếu tên link không giống tên thư mục, tool chọn database duy nhất có bảng đó và ghi vào phần lưu ý.
- Còn lại là đoán theo tên và kiểu cột, hoặc do bạn thêm vào `decisions.csv` ([xem cách duyệt](#các-loại-liên-kết-và-cách-duyệt)).

## Không dùng được Database Export

Xuất CSV bằng query thay thế:

1. Chạy `py -m oragraph queries TEN_SCHEMA`. Tool tạo các file SQL trong thư mục `queries/`.
2. Mở từng file trong SQL Developer, bấm `Ctrl+Enter`.
3. Bấm chuột phải vào kết quả, chọn **Export**: dạng `csv`, có Header, `UTF-8`.
4. Lưu vào thư mục của database đó với tên như sau:

| Query | Lưu thành | |
|---|---|---|
| `01` | `columns.csv` | Bắt buộc |
| `02` | `keys.csv` | |
| `03` | `views.csv` | Cần Oracle 12c trở lên. View dài hơn 4000 ký tự bị cắt |
| `04` | `source.csv` | |

## Màn hình Các lớp

Mở lên đầu tiên khi có view, procedure, function, package, trigger hoặc model dbt.

![Một procedure bung thành từng bước](procedure.jpg)

- Bấm một view hay procedure thì nó mở ra tại chỗ, hiện các bước theo thứ tự chạy. Các ô khác vẫn còn.
- Mỗi lệnh là một bước: thêm, sửa, xoá, `MERGE`, cursor, vòng lặp, tính biến, gọi chương trình khác. Bước nằm trong `IF`, vòng lặp hay `EXCEPTION` thì ghi rõ chạy khi nào.
- Bấm một bước để xem lấy từ đâu, ghép thế nào, giữ dòng nào, tính cột gì. SQL tự cuộn tới và tô màu đoạn đó.
- Bảng do code ghi có trang riêng: bước nào ghi, ai đọc, từng cột đến từ đâu.
- Số dòng tính theo từng view hoặc package body, không theo cả file export.
- Cửa sổ hẹp hơn 1080 điểm ảnh thì SQL nằm dưới phần giải thích.
- Câu tiếng Việt được dịch máy móc từ SQL. Dạng nào không chắc thì để nguyên SQL.

**Hai cảnh báo hay gặp.** Cả hai là chỗ nên xem lại, chưa chắc là lỗi:

| Cảnh báo | Nghĩa |
|---|---|
| Có thể cộng lặp | `SUM` lấy số từ một bảng mà lệnh join đã nhân dòng. Tool dựa vào khoá chính |
| Có thể nhân dòng | Bên được join tách dòng theo một cột mà điều kiện join không khoá |

## Màn hình Quan hệ bảng

![Sơ đồ khoá và liên kết giữa các bảng](quan-he-bang.jpg)

- Tick bảng ở khung trái rồi bấm **Visualize**. Mở lên có sẵn 30 bảng nhiều liên kết nhất, tick thêm được tới 200.
- Bấm một bảng để xem cột, liên kết và câu SQL join mẫu ở khung phải.
- Bấm một procedure, package, trigger hoặc view để xem code, bảng nó đọc và ghi, nơi gọi nó. Bấm **Xem từng bước** để bung nó ra ở màn hình Các lớp.
- **Trace column**: gõ tên cột để thấy mọi bảng có cột đó.
- Bảng nhiều cột thì hiện cột khoá trước, bấm **+ n cột nữa** để mở hết.
- Vùng màu gom các bảng nối nhiều với nhau. Tool tự gom, không phải nhóm nghiệp vụ thật.

## Các loại liên kết và cách duyệt

| Loại | Nghĩa | Tin được |
|---|---|---|
| `fk` | Khoá ngoại khai báo trong Oracle | Chắc chắn |
| `confirmed` | Người đã xác nhận | Chắc chắn |
| `sql` | Thấy trong lệnh join có sẵn | Cao |
| `flow` | Model dbt lấy cột từ bảng đó | Cao |
| `guess` | **Đoán** theo tên cột | Phải kiểm |

Để xác nhận hoặc bỏ các liên kết đoán:

1. Chạy `py -m oragraph build data`, mở `out/review.csv`.
2. Điền `yes` hoặc `no` vào cột `DECISION`. Thiếu liên kết nào thì thêm một dòng `yes`, cột `COLUMNS` ghi `COT_CON=COT_CHA`.
3. Lưu dạng CSV UTF-8 thành `data/decisions.csv` rồi mở lại sơ đồ. Lần sau giữ các dòng cũ và thêm dòng mới vào.

## dbt

Import thư mục có file model, ví dụ `data/CUAHANG/*.sql`, hoặc chọn cả thư mục dự án dbt.

- Mỗi model là một bảng, cột lấy từ câu `SELECT` cuối. Mỗi CTE là một bước.
- Bảng nguồn không có file thì chỉ hiện các cột được dùng.
- Với `{% if %}...{% else %}`, tool chỉ đọc nhánh đầu. Macro không được chạy, nên cột do macro sinh ra có thể thiếu.
- Gặp `COUNT(*)` thì tool lần theo số dòng.
- Trên 15 file thì không vẽ chung một hình. Chọn một file, sơ đồ hiện file đó cùng các file ngay trước và sau.
- Tool chưa tự nối bảng dbt với bảng Oracle cùng tên. Cần thì thêm vào `decisions.csv`.

**Viết lời giải thích cho người mới.** Đặt file `ten_model.guide.json` cạnh `ten_model.sql`. Trong đó ghi tên ngắn, mục đích, lời giải thích từng bước, có thể kèm ví dụ số liệu giả. Mẫu nằm ở [demo-dbt/CUAHANG](../demo-dbt/CUAHANG).

![Lời giải thích viết tay kèm ví dụ trước và sau](tung-buoc.jpg)

Lời kể không khớp các bước trong SQL thì tool bỏ qua và báo ở phần lưu ý. Nếu file có `sql_sha256`, tool cảnh báo khi SQL đã đổi sau lúc viết.

## Tạo file để chia sẻ hoặc cho AI đọc

```
py -m oragraph build data --open
```

Thư mục `out/` gồm:

| File | Dùng để |
|---|---|
| `graph.html` | Xem sơ đồ quan hệ bảng, gửi được cho người khác. Không nạp thêm file được |
| `review.csv` | Duyệt liên kết |
| `AGENTS.md`, `INDEX.md`, `OBJECTS.md`, `RELATIONSHIPS.md`, `tables/` | Cho AI như Copilot CLI đọc |
| `schema.json` | Cho lệnh `show` và `path` |

`out/` có tên bảng, tên cột và liên kết. Code của view và procedure không được chép vào, nên phần Các lớp chỉ có trong lệnh `ui`.

Dùng Copilot CLI thì mở terminal trong `out/` rồi chạy. AI trên cloud sẽ nhận nội dung nó đọc, nên hỏi công ty trước. Đọc kỹ từng lệnh trước khi cho chạy, không bật chế độ tự cho phép tất cả.

## Các lệnh

| Lệnh | Làm gì |
|---|---|
| `ui` hoặc `ui data` | Mở giao diện. Thêm `--port 8000` để chọn cổng, `--no-open` để không tự mở trình duyệt |
| `build data` | Tạo thư mục `out/`. Thêm `--open` để mở luôn |
| `queries SCHEMA...` | Tạo file SQL đã điền tên schema |
| `lookup THU_MUC...` | Tra cứu qua Oracle, dbt, Python và Hadoop. Xem [hướng dẫn tra cứu](tra-cuu.md) |
| `explain BANG` hoặc `BANG.COT` | Câu trả lời ngắn bằng chữ, dùng cho AI |
| `show ORDERS` | In các bảng nối với `ORDERS`. Thêm `--depth 2`, `--no-guess`, `--format mermaid` hoặc `json` |
| `path SHIPMENTS CUSTOMERS` | Tìm cách join giữa hai bảng |

Mọi lệnh viết sau `py -m oragraph`. `show` và `path` đọc thư mục `out/`, nên chạy `build` trước. Dùng thư mục khác thì thêm `-o`.

Mở bằng `ui data` thì xuất lại file xong chỉ cần tải lại trang.

## Giới hạn

- Chỉ thấy những bảng mà tài khoản Oracle được xem.
- Không thấy được SQL ghép lúc chạy với chuỗi nối từ biến, và code đã mã hoá (`wrapped`). Chuỗi viết đủ trong code thì vẫn đọc được.
- Lệnh có cú pháp lạ bị bỏ qua, trang ghi rõ số dòng. Các lệnh khác vẫn đọc.
- Không lần giá trị đi qua tham số của procedure.
- View xuất từ SQL Developer chỉ có tên cột, không có kiểu.
- Nút Import nhận tối đa 500 MB. Lớn hơn thì dùng `ui data`.

## Cấu trúc source

| File trong `oragraph/` | Việc |
|---|---|
| `cli.py` | Các lệnh |
| `queries.py`, `sql/` | Query cho SQL Developer |
| `ddl.py` | Đọc file `.sql` của SQL Developer |
| `dbt.py` | Đọc model dbt, và phần đọc `SELECT` dùng chung |
| `plsql.py` | Tách code PL/SQL thành từng lệnh |
| `oracle.py` | Bung view và procedure Oracle thành các bước |
| `guide.py` | Đọc lời giải thích viết tay |
| `loader.py` | Đọc CSV và gom file của một database |
| `sqljoins.py` | Tìm lệnh join trong SQL và code |
| `infer.py` | Đoán liên kết theo tên |
| `builder.py`, `models.py` | Gộp tất cả thành một mô hình |
| `graph.py` | Tìm bảng lân cận và đường join |
| `render.py` | Tạo thư mục kết quả |
| `viewer.html` | Giao diện |
| `scan.py`, `catalog.py` | Quét nhanh nhiều thư mục: chương trình nào đọc, ghi, gọi cái gì |
| `lookup.py` | Trang tra cứu |
| `picture.py` | Gộp Oracle, dbt, Python và file SQL thành một hình |
| `explain.py` | Câu trả lời bằng chữ |
| `server.py` | Trang trên máy cho lệnh `ui` |
| `jupyter.py` | Tuỳ chọn: xuất CSV từ notebook, dùng kết nối Oracle do bạn tự đưa vào |

Chạy test: `py -m unittest`.
