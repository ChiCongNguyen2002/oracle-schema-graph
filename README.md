<div align="center">

# Oragraph

**Số này ở đâu ra? Gõ tên bảng, bấm vào cột, thấy ngay đường đi và công thức.**

[![CI](https://github.com/ChiCongNguyen2002/oracle-schema-graph/actions/workflows/ci.yml/badge.svg)](https://github.com/ChiCongNguyen2002/oracle-schema-graph/actions/workflows/ci.yml)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776ab)
![Không cần thư viện](https://img.shields.io/badge/th%C6%B0%20vi%E1%BB%87n%20ngo%C3%A0i-0-2e8b57)
[![MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[Chạy thử](#chạy-thử) ·
[Đọc màn hình](#đọc-màn-hình) ·
[Đưa code của bạn vào](#đưa-code-của-bạn-vào) ·
[Dùng trong công ty](#dùng-trong-công-ty) ·
[Hỏi đáp](#hỏi-đáp)

![Mỗi nguồn một dải màu: dữ liệu đi từ Hadoop qua dbt, JupyterLab, Oracle tới nơi đang dùng](docs/tra-cuu.jpg)

</div>

Một con số thường đi qua nhiều nơi: Hadoop, dbt trên GitLab, notebook trên JupyterLab, rồi procedure trong Oracle. Oragraph đọc code ở cả bốn nơi và vẽ thành **một hình**, có SQL nằm ngay bên cạnh.

Tool chỉ đọc file trên máy bạn. **Không kết nối database, không gửi gì ra ngoài.**

> **English:** Oragraph traces a number across Hadoop, dbt, pandas and Spark notebooks, and Oracle PL/SQL, and draws the path next to the SQL. It runs locally, with no database connection and no dependencies. The interface and docs are in Vietnamese.

## Chạy thử

Có sẵn ví dụ với dữ liệu bịa, bạn chưa cần đưa code của mình vào.

1. **Cài Python** 3.9 trở lên từ [python.org](https://www.python.org/downloads/). Trên Windows, nhớ tick **Add Python to PATH**. Máy có rồi thì bỏ qua.
2. **Tải tool:** bấm nút xanh **Code > Download ZIP** ở đầu trang này, rồi giải nén.
3. **Mở thư mục có file `README.md`**, gõ `powershell` vào thanh địa chỉ rồi Enter.
4. **Dán lệnh này**, Enter:

```
py -m oragraph lookup demo-4nguon
```

Trình duyệt tự mở ra. Muốn tắt thì quay lại cửa sổ lệnh, bấm `Ctrl+C`.

> Dùng Mac hoặc Linux thì mở Terminal trong thư mục đó, và thay `py` bằng `python3` trong mọi lệnh.

## Đọc màn hình

**Gõ tên bảng vào ô tìm, Enter.** Bạn thấy hình ở đầu trang này. Đọc từ trên xuống: mỗi dải màu là một nguồn, ô đậm là bảng bạn hỏi. Bấm một ô để xem bên trong, bấm **‹ Về tổng quát** để quay lại.

**Bấm vào một cột** để hỏi số đó tính ra sao:

![Trang của một cột: đường đi, câu tóm lại, ba chỗ nên kiểm và SQL](docs/kiem-so.jpg)

| Ở đâu | Cho bạn biết |
|---|---|
| Bên trái | Số đi qua những bước nào |
| Ô xanh **Tóm lại** | Số tính ra sao, trong vài dòng |
| Ô cam **Số bị lệch?** | Tối đa 3 chỗ nên kiểm trước. Chữ A, B, C trùng với chữ trên hình |
| Bên phải | Code gốc. Bấm A, B hoặc C thì tới đúng dòng đó |

Chỗ nào có nút **Chép câu kiểm** thì chép câu SQL đó, dán vào SQL Developer rồi tự chạy.

> Tool chỉ đọc code, không thấy dữ liệu. A, B, C là chỗ **đáng nghi**, chưa chắc là chỗ sai.

### Số của mình lệch với bảng của đội khác?

Ở trang của một cột, bấm **So với cột khác** rồi chọn bảng kia. Tool đặt hai bên cạnh nhau và chỉ nêu chỗ khác:

![So hai cột: lọc ngày theo cột khác nhau, một bên bỏ khách bị chặn, một bên tách thêm theo mức](docs/so-cot.jpg)

Trong ví dụ này cả hai bảng đều có cột `ngay`, nhưng một bên lấy từ `luc_vao`, bên kia lấy từ `ngay_nap`. Tool lần về tận bảng gốc nên thấy được chỗ đó. Bấm một ô để tới đúng dòng code, bấm **Chép kết quả so** để gửi cho đội kia.

### Muốn thêm một cột vào bảng?

Mở bảng, bấm **Thêm cột vào bảng này**, gõ tên cột rồi chọn. Tool cho biết lấy từ bảng nào và phải sửa những bước nào, theo thứ tự:

![Thêm cột tinh_thanh: lấy từ tb_khach thì an toàn, lấy từ tb_dia_chi thì dễ nhân dòng, kèm từng chỗ cần sửa](docs/them-cot.jpg)

Trong ví dụ này có hai bảng cùng có `tinh_thanh`. Bảng `tb_khach` mỗi khách một dòng nên ghép vào không sao. Bảng `tb_dia_chi` mỗi khách có thể có nhiều dòng, ghép thẳng thì số bị nhân lên.

| Nhãn | Nghĩa là |
|---|---|
| **An toàn** | Theo code và khoá của bảng, số dòng không đổi |
| **Cần quyết** | Có bước gom nhóm hoặc bỏ dòng trùng. Bạn chọn cách tính |
| **Kiểm trước** | Chưa biết khoá của bảng. Bấm **Chép câu kiểm**, chạy trước rồi mới ghép |
| **Dễ nhân dòng** | Khoá của bảng cho thấy một dòng có thể ghép ra nhiều dòng |

Muốn tool biết đủ cột và khoá thì xuất thêm `columns.csv` và `keys.csv` ở mục dưới. Tool chỉ gợi ý, không tự sửa code.

### Số được tính bằng Python thì sao?

Cũng bấm vào như SQL. Tool đọc được công thức viết bằng pandas và Spark, nói lại bằng lời và tô đúng dòng Python:

![File Python xep_hang_tuan.py mở ra 5 bước, bước gom nhóm được nói bằng lời, dòng code được tô bên phải](docs/python.jpg)

Thử với `tb_xep_hang_tuan` trong ví dụ. Tên bảng đích của file này nằm trong `bang.json`, hàm ghi bảng nằm trong `ket_noi.py`, tool vẫn nối được. Nhớ tải cả thư mục code, đừng tải lẻ một file.

## Đưa code của bạn vào

> Code công ty chỉ để trên máy được công ty cho phép. Đọc mục [Dùng trong công ty](#dùng-trong-công-ty) trước nhé.

Tạo thư mục `data` ngay trong thư mục tool, rồi bỏ code vào như sau. Có nguồn nào thì bỏ nguồn đó, không cần đủ cả.

```
data/
├── oracle/      source.csv
├── gitlab/      project dbt
└── jupyter/     các file .py, .ipynb
```

### Oracle: một câu SQL lấy mọi procedure

Có 1.000 hay 10.000 bảng thì cũng làm đúng **một lần**, không phải gõ tên bảng nào.

1. Chạy lệnh:

   ```
   py -m oragraph queries
   ```

2. Tool tạo thư mục `queries`. Mở file `04_source.sql` trong đó bằng SQL Developer, bấm `F9`.
3. Chuột phải vào bảng kết quả, chọn **Export**, định dạng **csv**, lưu tên `source.csv` vào `data/oracle`.

Muốn hình đầy đủ hơn thì làm tương tự với các file này, không bắt buộc:

| Chạy file | Lưu thành | Có thêm |
|---|---|---|
| `01_columns.sql` | `columns.csv` | Danh sách cột, để tìm bảng có cột muốn thêm |
| `02_keys.sql` | `keys.csv` | Khoá, để nhận ra chỗ bị cộng lặp hoặc nhân dòng |
| `03_views.sql` | `views.csv` | Code của view |
| `05_jobs.sql` | `jobs.csv` | Lịch chạy |
| `06_tables.sql` | `tables.csv` | Mô tả bảng, để hình ghi tên dễ hiểu |

### GitLab, JupyterLab, Hadoop

- **GitLab:** tải project dbt về, bỏ vào `data/gitlab`.
- **JupyterLab:** tải cả thư mục code về, gồm file hàm dùng chung và file config, bỏ vào `data/jupyter`. Có mật khẩu trong file config thì xoá trước khi chép.
- **Hadoop:** không cần lấy gì. Bảng Hadoop tự hiện ra từ code dbt và Python đọc nó.

### Mở lên

```
py -m oragraph lookup data
```

**Từ lần sau** chỉ cần `py -m oragraph lookup`. Có code mới thì chép đè vào `data` rồi bấm **Đọc lại code**.

## Dùng hằng ngày

| Bạn muốn biết | Làm |
|---|---|
| Số trong bảng này từ đâu ra? | Gõ tên bảng, Enter |
| Proc nào ghi bảng này? | Gõ tên bảng, nhìn dòng ngay dưới kết quả tìm |
| Proc này làm gì? | Gõ tên proc, Enter |
| Cột này tính ra sao, sao bị lệch? | Mở bảng, bấm tên cột |
| Khác bảng của đội kia ở đâu? | Mở cột, bấm **So với cột khác** |
| Thêm cột thì sửa ở đâu? | Mở bảng, bấm **Thêm cột vào bảng này** |
| Muốn AI trả lời đúng hơn | Bấm **Chép tóm tắt cho AI**, xem [quy định công ty](#dùng-trong-công-ty) trước khi dán |

Không nhớ tên thì gõ một phần. Bấm phím `/` để nhảy vào ô tìm.

Ghi thêm nghiệp vụ cho từng bảng, dùng lệnh `explain` cho AI: xem [hướng dẫn tra cứu](docs/tra-cuu.md).

**Chỉ có file xuất từ Oracle và muốn nhìn toàn cảnh mọi bảng?** Dùng lệnh `ui`, thử với `py -m oragraph ui demo-dwh`. Xem [hướng dẫn màn hình toàn cảnh](docs/huong-dan-chi-tiet.md#màn-hình-toàn-cảnh).

## Dùng trong công ty

Phần này viết để bạn gửi cho người phụ trách bảo mật. Từng ý đều kiểm lại được trong source.

| Câu hỏi | Trả lời | Kiểm ở đâu |
|---|---|---|
| Có kết nối database không? | Không. Lệnh của tool chỉ đọc file bạn đưa vào | `oragraph/loader.py` |
| Có gửi gì ra Internet không? | Không. Không có theo dõi, không tự cập nhật | Tìm `http` trong `oragraph/`: chỉ thấy địa chỉ của chính máy bạn, tên chuẩn SVG và link giấy phép |
| Máy khác vào xem được không? | Không. Trang chỉ mở ở `127.0.0.1`, và từ chối yêu cầu đến từ website khác | `oragraph/server.py` |
| Có kéo theo thư viện lạ không? | Không có thư viện ngoài nào | `dependencies = []` trong `pyproject.toml` |
| Có chạy SQL trong file không? | Không, chỉ đọc chữ | `oragraph/plsql.py` |
| File config có mật khẩu thì sao? | Tool chỉ lấy tên bảng và câu SQL trong file config. Mục có tên như `password`, `token`, `user` bị bỏ qua, không hiện lên màn hình. Dù vậy, nên xoá mật khẩu trước khi chép | `oragraph/settings.py` |
| Có chạy code Python trong file không? | Không, chỉ đọc chữ | `oragraph/frames.py` |
| Có lưu code của công ty không? | Không. Lệnh `lookup` chỉ nhớ đường dẫn các thư mục, trong file `.oragraph/folders.txt` ở thư mục người dùng. File nạp bằng nút Import nằm trong thư mục tạm, đọc xong là xoá | `oragraph/lookup.py`, `oragraph/server.py` |

Có một file tuỳ chọn là `oragraph/jupyter.py`, dùng kết nối Oracle do bạn tự đưa vào để xuất danh sách cột. Các lệnh của tool không gọi tới nó, không dùng thì xoá đi được.

**Trước khi dùng với code thật:**

1. Hỏi người phụ trách xem có được cài tool này và xuất cấu trúc database ra file không. Tên bảng và code cũng có thể là thông tin nội bộ.
2. Ghi lại đúng phiên bản đã được duyệt (mã commit). Khi có bản mới thì xem thay đổi rồi mới cập nhật.
3. Không đưa các thư mục `data/`, `out/`, `queries/` lên GitHub. Chúng đã nằm trong `.gitignore`.
4. Mở file đã xuất bằng AI trên mạng thì nội dung sẽ rời khỏi máy bạn. Việc đó do bạn quyết định, Oragraph không tự làm.

Đây là dự án mới, chưa có bên thứ ba nào kiểm tra bảo mật. Giấy phép MIT cho phép dùng trong công ty, sửa lại và không mất phí, chỉ cần giữ file giấy phép đi kèm.

## Tin được tới đâu

Tool đọc code theo luật cố định, không dùng AI. Cùng một file thì luôn ra cùng một kết quả. Chỗ nào không thấy code thì tool nói là không thấy, không đoán.

**Chưa đọc được:**

- Một số phép tính Python ít gặp, như `iloc`, `melt`, hoặc hàm tự viết mà thư mục không có code. Bước đó hiện là chưa đọc được, kèm số dòng để bạn tự xem
- Python có `if` hoặc vòng lặp phụ thuộc dữ liệu: hình chỉ vẽ một nhánh hoặc một lượt, và có ghi chú
- Tên cột chỉ có khi chạy, ví dụ `pivot` mà không ghi danh sách giá trị
- SQL ghép chuỗi lúc chạy, ví dụ `'DELETE FROM ' || ten_bang`
- Code Oracle đã mã hoá (`wrapped`), cột do macro dbt sinh ra
- `IF` nào sẽ đúng với dữ liệu thật, vì tool không chạy code

Số liệu quan trọng thì luôn đối chiếu với SQL ở bên phải. Test tự động chạy trên Windows và Linux mỗi lần sửa code, nhưng code thật luôn có thể có kiểu viết chưa gặp. Thấy chỗ sai thì [báo giúp](#đóng-góp).

## Hỏi đáp

<details>
<summary><b>Gõ <code>py</code> hoặc <code>python3</code> thì báo không tìm thấy lệnh</b></summary>

Máy chưa có Python. Cài từ [python.org](https://www.python.org/downloads/), tick **Add Python to PATH**, rồi mở lại cửa sổ lệnh. Máy công ty không cho tự cài thì nhờ IT.
</details>

<details>
<summary><b>Báo <code>No module named oragraph</code></b></summary>

Cửa sổ lệnh đang ở sai thư mục. Giải nén ZIP trên Windows hay ra hai thư mục lồng nhau: vào tới thư mục nhìn thấy file `README.md`, rồi mở `powershell` từ đó.
</details>

<details>
<summary><b>Tìm không thấy proc hoặc bảng</b></summary>

- Proc: tài khoản Oracle chỉ xuất được proc nó có quyền xem. Nếu tài khoản xem được danh mục `DBA_`, chạy lại `py -m oragraph queries --dba` rồi xuất lại.
- Vừa chép code mới vào: bấm **Đọc lại code**.
</details>

<details>
<summary><b>Có cần mạng công ty hay VPN không?</b></summary>

Chỉ cần lúc lấy code về. Lúc mở tool thì không.
</details>

<details>
<summary><b>Có hàng nghìn bảng thì sao?</b></summary>

Không phải làm gì thêm, một file `source.csv` chứa mọi proc. Đã thử với 10.000 bảng tự sinh. Hình chỉ vẽ phần quanh bảng bạn hỏi.

Chỉ muốn lấy vài schema cho nhẹ thì ghi tên sau lệnh: `py -m oragraph queries SCHEMA_A SCHEMA_B`.
</details>

<details>
<summary><b>Có dùng cho MySQL, PostgreSQL, SQL Server được không?</b></summary>

Chưa. Phần database hiện chỉ đọc Oracle.
</details>

## Đóng góp

- **Báo lỗi:** mở một [Issue](https://github.com/ChiCongNguyen2002/oracle-schema-graph/issues), kèm một đoạn SQL ngắn làm lỗi xảy ra. Hãy đổi hết sang tên bảng giả, đừng đăng code hay ảnh chụp của công ty.
- **Sửa code:** xem [cấu trúc source](docs/huong-dan-chi-tiet.md#cấu-trúc-source), chạy `py -m unittest` cho qua hết rồi mở Pull Request.

## Giấy phép

[MIT](LICENSE). Tác giả: [ChiCongNguyen2002](https://github.com/ChiCongNguyen2002).

Giao diện phát triển từ [qlineage-cli](https://github.com/MarkPhamm/qlineage_cli), kiểu vẽ bảng theo [Archify](https://archify.si). Cả hai đều dùng giấy phép MIT, xem [THIRD_PARTY_LICENSE.txt](oragraph/THIRD_PARTY_LICENSE.txt).
