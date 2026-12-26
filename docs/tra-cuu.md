# Tra cứu: số này ở đâu ra?

Dành cho người có code nằm ở nhiều nơi: procedure Oracle, model dbt (GitLab), file Python và notebook Spark (JupyterLab), bảng Hadoop. Bạn gõ tên một bảng, tool vẽ đường đi của dữ liệu qua tất cả các nơi đó, trên cùng giao diện với các lệnh khác.

Hình chỉ là một phần. Mục đích là:

- **Bạn hiểu luồng và logic** của một con số: đi từ đâu, qua proc nào, công thức gì. Để debug, và để kiểm tra AI làm đúng không.
- **AI hiểu cùng bối cảnh đó thật nhanh**: một bản tóm tắt có luồng, công thức và số dòng, thay cho hàng nghìn dòng code.

Phần còn lại bạn cần hiểu là **nghiệp vụ**, vì code không nói được. Hãy ghi vào file `.md`, xem mục [Ghi nghiệp vụ](#ghi-nghiệp-vụ).

![Mỗi nguồn một dải màu, dữ liệu đi từ trên xuống tới bảng bạn hỏi](tra-cuu.jpg)

## Bạn cần làm gì

| Nguồn | Lấy về bằng cách nào | Ở đâu |
|---|---|---|
| **Oracle** | Chạy 1 câu SQL, xuất ra 1 file `source.csv` chứa mọi proc | Máy vào được Oracle |
| **GitLab** | `git clone` hoặc Download ZIP project dbt | Máy vào được GitLab |
| **JupyterLab** | Tải thư mục `.py`, `.ipynb` | Máy vào được JupyterLab |
| **Hadoop** | Không cần lấy gì. Bảng Hadoop hiện ra từ code dbt và Python đọc nó | |

**Bước 1. Xuất proc từ Oracle (làm một lần).** Tạo câu SQL lấy mọi schema tài khoản của bạn xem được. Chỉ muốn vài schema thì ghi tên chúng sau chữ `queries`:

```
py -m oragraph queries --out sql-can-chay
```

Mở `04_source.sql` bằng SQL Developer, bấm F9, chuột phải vào kết quả, chọn Export, định dạng csv, tên file `source.csv`. File này thay cho hàng nghìn file proc tải lẻ.

Nên chạy thêm, mỗi câu ra một file: `01_columns.sql` ra `columns.csv` (tên cột), `02_keys.sql` ra `keys.csv` (khoá), `03_views.sql` ra `views.csv` (code của view), `05_jobs.sql` ra `jobs.csv` (lịch chạy), `06_tables.sql` ra `tables.csv` (mô tả bảng, để hình ghi tên dễ hiểu).

Code của công ty chỉ nên nằm trên máy được công ty cho phép. Hỏi trước nếu chưa chắc.

**Bước 2. Mở tool.** Để các file CSV vào một thư mục, ví dụ `oracle`, rồi ghi tên các thư mục sau lệnh:

```
py -m oragraph lookup oracle repo-dbt code-jupyter ghi-chu
```

Lần sau chỉ cần `py -m oragraph lookup`. Lúc này không cần mạng công ty hay VPN nữa.

**Bước 3. Gõ tên vào ô tìm.**

| Bạn muốn biết | Gõ | Bạn thấy |
|---|---|---|
| Proc nào ghi bảng này? | Tên bảng | Tên proc ngay dưới kết quả tìm |
| Số trong bảng này từ đâu ra? | Tên bảng, Enter | Hình đi qua từng nguồn |
| Proc này làm gì? | Tên proc, cả proc nằm trong package | Từng bước, SQL bên cạnh |
| Một cột tính ra sao? | Mở bảng, bấm tên cột | Công thức |
| Số bị lệch thì kiểm ở đâu? | Mở bảng, bấm tên cột | Tối đa 3 chỗ nên kiểm trước, đánh dấu A, B, C |
| Khác cột của bảng khác ở đâu? | Mở cột, bấm **So với cột khác** | Từng chỗ khác, hai bên cạnh nhau |
| Thêm cột thì sửa ở đâu? | Mở bảng, bấm **Thêm cột vào bảng này** | Lấy từ bảng nào, sửa bước nào, có bị nhân dòng không |

Không nhớ tên thì gõ một phần. Khi proc trên Oracle thay đổi, xuất lại `source.csv` rồi bấm **Đọc lại code**.

Không thấy proc cần tìm? Tài khoản Oracle chỉ xuất được những proc nó có quyền xem. Nếu tài khoản xem được danh mục `DBA_` thì thêm `--dba` vào lệnh ở bước 1.

## Chạy thử

```
py -m oragraph lookup demo-4nguon
```

1. Mở ra là thấy ngay một ví dụ. Gõ `tb_dang_nhap` rồi Enter. Đọc hình từ trên xuống: mỗi dải màu là một nguồn, ô đậm là bảng bạn hỏi, dải cuối là nơi đang dùng bảng đó.
2. Bên phải là các bước mang cùng số với hình: bước đó làm gì, đọc bảng nào, ghi bảng nào. Kéo xuống là nghiệp vụ, các cột, ai chạy và điều gì chưa biết.
3. Bấm cột `so_lan_vao` để xem số đó tính ra sao. Ô **Tóm lại** trả lời trong một câu, bên dưới là từng bước và SQL.
4. Ngay dưới là **Số bị lệch? Kiểm 3 chỗ này trước**. Chữ A, B, C trong danh sách trùng với chữ trên hình. Bấm một chỗ thì dòng code đó được tô bên phải. Chỗ nào có nút **Chép câu kiểm** thì chép câu SQL đó, tự chạy trong SQL Developer.
5. Bấm **Quay lại**, rồi bấm ô số 3. Ô đó mở ra từng bước ngay trên hình, SQL hiện bên cạnh. Bấm **‹ Về tổng quát** để gập lại.

Hình của một bảng chỉ giữ đường chính cho dễ nhìn. Chương trình chỉ đi gọi chương trình khác thì nằm ở dòng **Ai chạy** bên phải, file dbt chỉ chuyển tiếp dữ liệu thì ghi ở chữ "Gồm cả" của bước dùng nó.

**Không phải hành trình nào cũng bắt đầu từ Hadoop.** Bảng nào đi hết trong Oracle thì hình chia theo tầng: bảng gốc, view, package, rồi tới bảng kết quả. Ai nạp dữ liệu vào bảng gốc mà code không cho biết thì hình ghi là chưa biết.

Nét liền là lấy dữ liệu, nét chấm là chương trình này gọi chương trình kia chạy. Nút **Lưu hình** lưu sơ đồ thành file PNG, nút **Chép tóm tắt cho AI** chép vài dòng chữ thay cho cả file code.

Lời mô tả trên ô, ví dụ "Mỗi sáng: lấy lượt đăng nhập từ Hadoop", lấy nguyên từ ghi chú người viết để trong code: dòng `--` ngay trên procedure, dòng đầu file Python, hoặc tiêu đề notebook. Code không có ghi chú thì ô không có lời mô tả, tool không tự đặt ra.

## So hai cột

Dùng khi số của bạn lệch với bảng khác. Tool so những thứ quyết định con số: cột ngày, điều kiện lọc, một dòng là gì, công thức, bảng ghép, bảng gốc và chỗ sửa lại sau.

- Tên cột và tên tắt khác nhau không sao, vì tool lần mỗi cột về bảng gốc rồi mới so.
- Chỉ so được khi cả hai bảng có code trong thư mục đã đọc.
- Tool không thấy dữ liệu. Chỗ khác nhau chưa chắc là lý do số lệch. Ngược lại, không thấy chỗ khác thì hãy so giờ chạy và ngày dữ liệu.
- Phần nào tool không đọc rõ, hoặc còn code phía trước chưa đọc, trang có ghi.

## Thêm cột

Thử với `tb_dang_nhap` trong ví dụ: bấm **Thêm cột vào bảng này**, gõ `tinh`, chọn `tinh_thanh`.

![Hai cách lấy cột tinh_thanh và các chỗ cần sửa](them-cot.jpg)

Tool tìm hai kiểu, xếp cách ít rủi ro lên trước, hiện tối đa 3 cách:

- **Cột đã có sẵn ở một bước phía trước.** Chỉ cần đưa cột đi tiếp, không ghép thêm bảng. Thử với `vao_dau`.
- **Cột nằm ở bảng khác.** Tool tìm bước muộn nhất còn ghép được, để không vướng bước gom nhóm phía sau. Nút **Chép câu ghép** cho sẵn câu `LEFT JOIN`.

Mỗi cách có danh sách chỗ cần sửa theo đúng thứ tự. Bấm một chỗ thì dòng code đó được tô bên phải. Bảng nào phải có cột mới trước khi chạy cũng được ghi ra.

- Nhãn **An toàn** nói về số dòng, dựa vào code và khoá trong `keys.csv`. Nó không nói cột đó đúng nghiệp vụ. Cùng tên cột chưa chắc cùng nghĩa.
- Bảng không có trong code thì chỉ tìm được khi có `columns.csv`. Bảng chưa rõ khoá thì có nút **Chép câu kiểm** để bạn tự chạy.
- Model dbt kiểu `incremental` cần chạy lại toàn bộ thì dòng cũ mới có giá trị, trang có nhắc.
- Bảng chưa có code ghi trên máy thì không có nút này, vì chưa biết phải sửa ở đâu.
- Hãy chạy thử trên môi trường test trước, và so số dòng trước và sau.

## Các loại file đọc được

Không cần sắp xếp lại file. Tool nhớ đường dẫn các thư mục trong file `.oragraph/folders.txt` ở thư mục người dùng, không chép nội dung code.

| Tool đọc được | Dùng để |
|---|---|
| `TEN.PROCEDURE.sql`, `TEN.PACKAGE_BODY.sql`… hoặc file xuất từ SQL Developer | Bung từng bước, công thức |
| Thư mục dbt có `dbt_project.yml` | Bung từng bước, công thức |
| `.sql` viết tay (`INSERT`, `DELETE`, `MERGE`, `CREATE TABLE … AS SELECT`) | Bung từng bước, công thức |
| `.py`, `.ipynb` | Bung công thức trong câu `SELECT`, pandas và Spark, cho biết ghi bảng nào, gọi procedure nào |
| `.md` | Hiện ghi chú có nhắc tới bảng đang xem |
| `source.csv` | Mọi procedure, package, function, trigger |
| `columns.csv`, `keys.csv`, `views.csv`, `jobs.csv`, `tables.csv` | Kiểu dữ liệu, khoá, code của view, lịch chạy, mô tả bảng |

## Ghi nghiệp vụ

Tạo file cùng tên với bảng, ví dụ `TB_DANG_NHAP.md`, để trong thư mục ghi chú bạn đưa vào lệnh `lookup`:

```
# TB_DANG_NHAP

## Là gì
Mỗi dòng là một khách, một kỳ và một mức (ngày, tuần, tháng).

## Lưu ý
- Khi tính số khách phải lọc `muc`, nếu không sẽ đếm ba lần.
```

Nội dung này hiện ở ô **Nghiệp vụ** trên trang của bảng, và đi kèm trong bản tóm tắt cho AI. Bảng chưa có ghi chú thì tool nói là chưa có, và dặn AI phải hỏi chứ không tự suy ra.

## File Python

Thử với `tb_xep_hang_tuan` trong ví dụ, rồi bấm ô `xep_hang_tuan.py`.

![Các bước của một file pandas](python.jpg)

| Trong code | Tool làm gì |
|---|---|
| Câu SQL trong `spark.sql`, `read_sql` | Bung từng bước như SQL thường |
| pandas, Spark: lọc, ghép, gom nhóm, bỏ trùng, tạo cột, `np.where`, `when`, `Window`, nối bảng | Mỗi lần đổi là một bước, công thức viết lại theo kiểu SQL |
| Cùng một biến được gán lại | Ghi là `df (lần 2)`, `df (lần 3)` |
| Ghi bảng bằng `to_sql`, `saveAsTable`, JDBC, `INSERT` | Nối tới bảng đó |
| Hàm dùng chung ở file khác, `%run` | Đi vào trong hàm, nếu file đó có trong thư mục đã đọc |
| Tên bảng trong `.json`, `.yaml`, `.ini`, `.env`, `.toml` | Tra ra tên bảng. Mục có tên như `password`, `token`, `user` bị bỏ qua |
| `iloc`, `melt`, hàm không có code | Ghi là chưa đọc được, kèm số dòng |
| `if`, vòng lặp phụ thuộc dữ liệu | Vẽ một nhánh hoặc một lượt, có ghi chú |
| `pivot` không ghi danh sách giá trị | Ghi là tên cột nằm trong dữ liệu |

Công thức hiện ở giữa là bản tool viết lại cho dễ đọc. Code thật là phần bên phải, cần chắc chắn thì đọc bên đó.

## Cho AI đọc và kiểm tra AI

Bấm **Chép tóm tắt cho AI** ở trang của bảng, proc hoặc cột rồi dán vào Copilot. Hoặc dùng lệnh:

```
py -m oragraph explain TB_DANG_NHAP              # nghiệp vụ, ai ghi, lấy từ đâu, công thức từng cột
py -m oragraph explain TB_DANG_NHAP.CO_HOP_DONG  # một cột đi qua những công thức nào
py -m oragraph explain CAP_NHAT                  # một proc, cả proc nằm trong package
```

Mỗi công thức có tên chương trình và số dòng. Khi AI trả lời, so với chỗ đó: AI nêu bảng hoặc công thức không có trong bản tóm tắt thì cần xem lại.

Để AI tự dùng, dán đoạn này vào file hướng dẫn của nó (`AGENTS.md` hoặc `.github/copilot-instructions.md`):

```
Khi cần biết một bảng hoặc một cột từ đâu ra, chạy trước:
  py -m oragraph explain TEN_BANG
  py -m oragraph explain TEN_BANG.TEN_COT
  py -m oragraph explain TEN_PROC
Khi trả lời, ghi kèm tên chương trình và số dòng. Phần nghiệp vụ chưa có ghi chú thì hỏi lại, không tự suy ra.
Chỉ mở file code khi kết quả chưa đủ, và chỉ đọc quanh số dòng được nêu.
```

Bản tóm tắt có tên bảng và công thức. Hãy theo quy định của công ty về nội dung được gửi cho AI.

## Giới hạn

- Chỉ biết những gì có trong thư mục đã đọc. Không thấy thì tool nói không thấy, không đoán.
- File Python: xem mục [File Python](#file-python) để biết phần nào đọc được, phần nào không.
- File Python ghi nhiều bảng thì mọi câu SQL được nối tới mọi bảng, và trang của file có ghi rõ điều này.
- Mục "Số bị lệch?" chỉ ra chỗ đáng nghi trong code. Tool không xem dữ liệu, nên chỗ được nêu chưa chắc là chỗ sai, và lỗi thật có thể nằm ngoài danh sách.
- Tên bảng ghép lúc chạy có thể bị thiếu. Chỗ chưa chắc được ghi ở phần lưu ý của file.
- Hình của một bảng vẽ tối đa 9 bước gần bảng đó nhất, và ghi rõ còn bao nhiêu bước phía trước.
- Code tải về từ ngày nào thì hình đúng tới ngày đó. Có code mới thì bấm **Đọc lại code**.
