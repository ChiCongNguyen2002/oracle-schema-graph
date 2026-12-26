<div align="center">

# Oragraph

**Hiểu một con số trong báo cáo Oracle được tính ra từ đâu, không cần đọc hàng nghìn dòng SQL.**

[![CI](https://github.com/ChiCongNguyen2002/oracle-schema-graph/actions/workflows/ci.yml/badge.svg)](https://github.com/ChiCongNguyen2002/oracle-schema-graph/actions/workflows/ci.yml)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776ab)
![Không cần thư viện](https://img.shields.io/badge/th%C6%B0%20vi%E1%BB%87n%20ngo%C3%A0i-0-2e8b57)
[![MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[Tại sao cần](#tại-sao-cần-oragraph) ·
[Chạy thử](#chạy-thử-trong-2-phút) ·
[Hướng dẫn](#làm-quen-trong-5-phút) ·
[Dùng với Oracle của bạn](#dùng-với-oracle-của-bạn) ·
[Dùng trong công ty](#dùng-trong-công-ty) ·
[Hỏi đáp](#hỏi-đáp)

![Gõ tên một cột, đường đi của nó hiện ra từ báo cáo về tới bảng nguồn](docs/demo.gif)

</div>

Oragraph đọc file SQL bạn xuất từ **Oracle SQL Developer** (hoặc model **dbt**) rồi vẽ thành sơ đồ bấm được. Sơ đồ, lời giải thích và câu SQL nằm cạnh nhau trên một màn hình.

Tool chạy trên máy bạn, **không kết nối database** và **không gửi gì ra ngoài**.

> **English:** Oragraph turns Oracle DDL/PL-SQL exports and dbt models into a step-by-step data lineage map. It runs locally, with no database connection and no dependencies. The interface and docs are in Vietnamese.

## Tại sao cần Oragraph

Sếp hỏi: *"Cột doanh thu thuần trong báo cáo này tính thế nào?"*

Bạn mở view báo cáo. View đọc từ một bảng. Bảng đó do một procedure ghi vào. Procedure lấy số từ bảng tạm, bảng tạm lại gọi thêm một function đổi tiền. Mỗi thứ nằm một nơi, và người viết ra chúng có thể đã nghỉ việc.

```mermaid
flowchart LR
  A[(don_hang)] --> T
  B[(chi_tiet_don)] --> T
  C[(hoan_tra)] --> T
  D[(ty_gia)] --> F[["function<br/>quy_doi"]] --> T
  T["bảng tạm<br/>tmp_ban_hang"] --> G["bảng<br/>fct_ban_hang"] --> V["view báo cáo<br/>v_doanh_thu_ngay"]
```

Với Oragraph, bạn gõ tên cột `thuan` rồi bấm Enter. Cả đường đi ở trên hiện ra, kèm công thức ở từng chặng.

| Bạn cần | Thường phải làm | Với Oragraph |
|---|---|---|
| Biết một cột tính từ đâu | Mở từng view, procedure rồi lần ngược bằng tay | Gõ tên cột |
| Hiểu một procedure dài | Đọc từ trên xuống, tự nhớ bảng tạm nào chứa gì | Xem từng bước, mỗi bước có lời giải thích |
| Biết sửa một bảng thì ảnh hưởng tới ai | Tìm chữ trong toàn bộ code | Bấm vào bảng, xem ai đọc và ai ghi |
| Tìm chỗ tính sai | Chờ có người báo số lệch | Tool đánh dấu chỗ có thể bị cộng lặp |

**Hợp với** data analyst, data engineer, người mới nhận bàn giao hệ thống, và người phải giải thích số liệu cho người khác.

## Chạy thử trong 2 phút

Chỉ cần **Python 3.9 trở lên**, không phải cài thêm thư viện. Chưa có thì tải ở [python.org](https://www.python.org/downloads/), lúc cài trên Windows nhớ tick **Add Python to PATH**.

**Bước 1. Tải về.** Bấm nút xanh **Code > Download ZIP** ở đầu trang rồi giải nén. Hoặc dùng Git:

```
git clone https://github.com/ChiCongNguyen2002/oracle-schema-graph.git
```

**Bước 2. Mở terminal trong thư mục vừa tải**, là thư mục có file `README.md` này. Trên Windows: mở thư mục đó, gõ `powershell` vào thanh địa chỉ rồi Enter.

**Bước 3. Chạy với dữ liệu mẫu.**

| Máy | Lệnh |
|---|---|
| Windows | `py -m oragraph ui demo-dwh` |
| Mac, Linux | `python3 -m oragraph ui demo-dwh` |

Trình duyệt tự mở ra sơ đồ. Muốn tắt thì quay lại terminal bấm `Ctrl+C`.

> Các lệnh từ đây về sau viết theo Windows. Trên Mac và Linux, thay `py` bằng `python3`.

## Làm quen trong 5 phút

Dữ liệu mẫu là một cửa hàng bịa: có đơn hàng, khách, tiền hoàn và báo cáo doanh thu. Làm theo các việc dưới đây là bạn biết dùng gần hết tool.

### 1. Nhìn toàn cảnh

![Toàn cảnh từ bảng nguồn tới báo cáo](docs/toan-canh.jpg)

Đọc sơ đồ **từ trên xuống**: trên là nơi dữ liệu vào, dưới là báo cáo.

- Ô **tím** là chương trình (procedure, function, trigger). Bảng mà nó ghi ra nằm ngay trong ô.
- Ô **xanh dương** là view.
- Dấu **!** màu cam là chỗ nên kiểm lại.

### 2. Hỏi một cột tính từ đâu

Bấm phím `/`, gõ `thuan`, bấm Enter.

![Truy cột thuan về tới bảng nguồn](docs/truy-cot.jpg)

- **Bên trái**: đường đi của cột, từ nguồn tới báo cáo.
- **Ở giữa**: công thức ở từng chặng. Cuộn xuống cuối sẽ thấy cột này bắt đầu từ bốn bảng `chi_tiet_don`, `don_hang`, `hoan_tra` và `ty_gia`.
- **Bên phải**: SQL gốc, dòng tính ra cột được tô cam.

### 3. Tìm một con số sai

Bấm **Toàn cảnh** để quay lại, bấm ô `v_phi_ship` có dấu **!**, rồi bấm bước **Kết quả**.

![Tool chỉ ra phí ship bị cộng lặp](docs/cong-lap.jpg)

View này tính tổng phí ship, nhưng lại ghép đơn hàng với chi tiết từng mặt hàng. Ví dụ một đơn có phí ship 30.000 và 3 mặt hàng:

| Đơn | Mặt hàng | Phí ship |
|---|---|---|
| 1001 | Áo | 30.000 |
| 1001 | Quần | 30.000 |
| 1001 | Mũ | 30.000 |
| | **Tổng ra** | **90.000**, đúng phải là 30.000 |

Câu SQL vẫn chạy, không báo lỗi gì, chỉ có số là sai. Oragraph nhìn vào khoá chính để nhận ra kiểu lỗi này.

### 4. Code nằm ở nhiều nơi

Dữ liệu đi qua cả Hadoop, Spark, dbt rồi mới vào Oracle? Dùng lệnh `lookup`: gõ một bảng, đường đi của nó qua cả bốn nơi hiện ra trên cùng một hình, bấm vào ô nào thì bung ô đó.

```
py -m oragraph lookup demo-4nguon
```

![Mỗi nguồn một dải màu: dữ liệu đi từ Hadoop qua dbt, JupyterLab, Oracle tới nơi đang dùng](docs/tra-cuu.jpg)

Lệnh `explain` cho cùng câu trả lời bằng vài dòng chữ, để đưa cho AI thay cho cả file code. Xem [hướng dẫn tra cứu](docs/tra-cuu.md).

### Bảng thao tác nhanh

| Muốn | Làm |
|---|---|
| Mở xem bên trong một ô | Bấm vào ô, hoặc bấm **+** |
| Thu ô lại | Bấm **−** |
| Đi từng bước | Phím `←` `→`, hoặc nút **Trước**, **Sau** |
| Tìm cột, bảng, view, procedure | Phím `/` |
| Quay lại | **Quay lại** hoặc **Toàn cảnh** |
| Xem khoá và cách join giữa các bảng | **Quan hệ bảng** ở trên cùng |

Nên mở cửa sổ rộng từ 1080 điểm ảnh để thấy đủ ba cột. Muốn thử thêm, thay `demo-dwh` bằng `demo-sqldeveloper` (ba database) hoặc `demo-dbt` (model dbt).

## Dùng với Oracle của bạn

> Làm ở công ty thì đọc mục [Dùng trong công ty](#dùng-trong-công-ty) trước.

**Bước 1. Xuất code từ SQL Developer.** Vào **Tools > Database Export**, chọn connection rồi đặt:

| Mục | Đặt | Vì sao |
|---|---|---|
| Export DDL | **Tick** | Đây là phần tool cần |
| Show Schema | **Tick** | Để biết bảng thuộc schema nào |
| Export Data | **Bỏ tick** | Tool không cần dữ liệu trong bảng |
| Loại đối tượng | Tables, Views, Constraints, Ref Constraints, Procedures, Functions, Packages, Triggers, Synonyms | Thiếu loại nào thì sơ đồ thiếu phần đó |

Tên mục có thể khác đôi chút tuỳ phiên bản. Xuất xong, mở file ra kiểm lại là không có dữ liệu hay mật khẩu.

**Bước 2. Xếp vào thư mục.** Mỗi database một thư mục con. Tên thư mục là tên hiện trên sơ đồ:

```
data/
├── BANHANG/
│   └── export.sql
└── NHANSU/
    └── export.sql
```

**Bước 3. Mở sơ đồ.**

```
py -m oragraph ui data
```

Có nhiều database thì cứ thêm thư mục con. Tool nối chúng với nhau qua db link có trong code.

**Dùng dbt?** Bỏ các file model `.sql` vào thư mục con như trên, tool tự nhận ra.

Cần chi tiết hơn thì xem [Hướng dẫn chi tiết](docs/huong-dan-chi-tiet.md): không dùng được Database Export, duyệt liên kết đoán, viết lời giải thích riêng, tạo file để chia sẻ, các lệnh khác.

## Dùng trong công ty

Phần này viết để bạn gửi cho người phụ trách bảo mật. Từng ý đều kiểm lại được trong source.

| Câu hỏi | Trả lời | Kiểm ở đâu |
|---|---|---|
| Có kết nối database không? | Không. Lệnh của tool chỉ đọc file bạn đưa vào | `oragraph/loader.py` |
| Có gửi gì ra Internet không? | Không. Không có theo dõi, không tự cập nhật | Tìm `http` trong `oragraph/`: chỉ thấy địa chỉ của chính máy bạn, tên chuẩn SVG và link giấy phép |
| Máy khác vào xem được không? | Không. Trang chỉ mở ở `127.0.0.1`, và từ chối yêu cầu đến từ website khác | `oragraph/server.py` |
| Có kéo theo thư viện lạ không? | Không có thư viện ngoài nào | `dependencies = []` trong `pyproject.toml` |
| Có chạy SQL trong file không? | Không, chỉ đọc chữ | `oragraph/plsql.py` |
| Có lưu code của công ty không? | Lệnh `ui` không lưu. File nạp bằng nút Import nằm trong thư mục tạm, đọc xong là xoá | `oragraph/server.py` |

Có một file tuỳ chọn là `oragraph/jupyter.py`, dùng kết nối Oracle do bạn tự đưa vào để xuất danh sách cột. Các lệnh của tool không gọi tới nó, không dùng thì xoá đi được.

**Trước khi dùng với code thật:**

1. Hỏi người phụ trách xem có được cài tool này và xuất cấu trúc database ra file không. Tên bảng và code cũng có thể là thông tin nội bộ.
2. Ghi lại đúng phiên bản đã được duyệt (mã commit). Khi có bản mới thì xem thay đổi rồi mới cập nhật.
3. Không đưa thư mục `data/` và `out/` lên GitHub. Hai thư mục này đã nằm trong `.gitignore`.
4. Mở file đã xuất bằng AI trên mạng thì nội dung sẽ rời khỏi máy bạn. Việc đó do bạn quyết định, Oragraph không tự làm.

Đây là dự án mới, chưa có bên thứ ba nào kiểm tra bảo mật. Giấy phép MIT cho phép dùng trong công ty, sửa lại và không mất phí, chỉ cần giữ file giấy phép đi kèm.

## Tool hoạt động thế nào

```mermaid
flowchart LR
  A["File .sql<br/>từ SQL Developer<br/>hoặc dbt"] --> B["Tách code<br/>thành từng lệnh"] --> C["Tìm lệnh nào<br/>đọc, ghi, tính gì"] --> D["Nối các lệnh<br/>thành đường đi"] --> E["Sơ đồ trên<br/>trình duyệt"]
```

Mọi thứ trên màn hình được đọc ra từ SQL theo luật cố định, không dùng AI. Cùng một file thì luôn ra cùng một kết quả. Riêng lời giải thích và ví dụ số liệu trong `demo-dbt` là do người viết, đặt trong file `.guide.json`.

## Tin được tới đâu

**Đọc được:** view, CTE, subquery, `MERGE`, `INSERT`, `UPDATE`, `DELETE`, cursor, vòng lặp, `IF`, `EXCEPTION`, package, function, trigger, synonym, db link và model dbt.

**Không đọc được:**

- SQL ghép chuỗi lúc chạy, ví dụ `'DELETE FROM ' || ten_bang`
- Code đã mã hoá (`wrapped`)
- Cột do macro dbt sinh ra
- `IF` nào sẽ đúng với dữ liệu thật, vì tool không chạy code

Với SQL ghép chuỗi, code mã hoá và lệnh có cú pháp lạ, tool ghi rõ trên trang.

**Nên nhớ:** dấu cảnh báo nghĩa là "nên kiểm lại", chưa chắc là lỗi. Bảng không khai báo khoá chính thì tool không cảnh báo cộng lặp được. Số liệu quan trọng thì luôn đối chiếu với SQL ở cột bên phải.

Test tự động chạy trên Windows và Linux mỗi lần sửa code. Tool cũng đã được thử với 100 database tự sinh có sẵn đáp án, nhưng code thật luôn có thể có kiểu viết chưa gặp. Thấy chỗ sai thì [báo giúp](#đóng-góp).

## Hỏi đáp

<details>
<summary><b>Gõ <code>py</code> hoặc <code>python3</code> thì báo không tìm thấy lệnh</b></summary>

Máy chưa có Python. Cài từ [python.org](https://www.python.org/downloads/), tick **Add Python to PATH**, rồi mở lại terminal.
</details>

<details>
<summary><b>Báo <code>No module named oragraph</code></b></summary>

Terminal đang ở sai thư mục. Chuyển vào thư mục có file `README.md` này rồi chạy lại.
</details>

<details>
<summary><b>Báo "Không thấy bảng nào"</b></summary>

File export thiếu phần Tables, hoặc bạn trỏ nhầm thư mục. Xem lại Bước 1 và Bước 2 ở mục [Dùng với Oracle của bạn](#dùng-với-oracle-của-bạn).
</details>

<details>
<summary><b>Trình duyệt hỏi có muốn "upload" file không</b></summary>

Đó là câu hỏi có sẵn của trình duyệt khi bạn chọn cả thư mục. File chỉ được gửi tới chương trình đang chạy trên chính máy bạn.
</details>

<details>
<summary><b>Có nhiều database và hàng trăm bảng thì sao?</b></summary>

Vẫn dùng được. Khi có quá nhiều, sơ đồ chỉ hiện phần quanh thứ bạn đang xem. Dùng ô tìm (phím `/`) để tới thẳng chỗ cần.
</details>

<details>
<summary><b>Có dùng cho MySQL, PostgreSQL, SQL Server được không?</b></summary>

Chưa. Hiện tool chỉ đọc Oracle và dbt.
</details>

## Đóng góp

- **Báo lỗi:** mở một [Issue](https://github.com/ChiCongNguyen2002/oracle-schema-graph/issues), kèm một đoạn SQL ngắn làm lỗi xảy ra. Hãy đổi hết sang tên bảng giả, đừng đăng code hay ảnh chụp của công ty.
- **Sửa code:** xem [cấu trúc source](docs/huong-dan-chi-tiet.md#cấu-trúc-source), chạy `py -m unittest` cho qua hết rồi mở Pull Request.

## Giấy phép

[MIT](LICENSE). Tác giả: [ChiCongNguyen2002](https://github.com/ChiCongNguyen2002).

Giao diện phát triển từ [qlineage-cli](https://github.com/MarkPhamm/qlineage_cli), kiểu vẽ bảng theo [Archify](https://archify.si). Cả hai đều dùng giấy phép MIT, xem [THIRD_PARTY_LICENSE.txt](oragraph/THIRD_PARTY_LICENSE.txt).
