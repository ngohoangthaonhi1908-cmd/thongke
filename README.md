# LocaStatEdu Thống kê 6–9

Ứng dụng web dạy học Thống kê Toán 6–9 với số liệu thật của 34 tỉnh, thành phố.

- `index.html`: ứng dụng.
- `data/so-lieu.json`: số liệu các năm (mã tự cập nhật, không sửa tay).
- `cap_nhat.py`: đọc các bảng Phụ lục 34 tỉnh, thành phố ở pxweb.nso.gov.vn. Có năm mới, đủ và khớp số thì mới thêm.
- `.github/workflows/cap-nhat.yml`: chạy 10:17 sáng thứ Hai hằng tuần (giờ Việt Nam) rồi đăng lại trang.

Chạy tay: thẻ **Actions** → **Cập nhật số liệu và đăng web** → **Run workflow**.

Nguồn số liệu: Cục Thống kê (Bộ Tài chính).
