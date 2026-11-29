# Active Sprint: Bản Vá v3.1.2 Trên Nhánh OpenCode

- **Yêu cầu người dùng (29/11/2026)**: Sửa các vấn đề đã phân tích, kiểm tra rồi đẩy lên nhánh GitHub `OpenCode`. Không đẩy master, không tạo tag/GitHub Release, không gửi email thật.
- **Đã triển khai**: Xung đột tên/bí danh, hash trên payload đính kèm, gửi lại từ kỳ/cấu hình hiện tại, kết quả To/CC bền vững và lọc địa chỉ đã nhận ở cả Gửi thường/Gửi lại, gửi CC-only đúng envelope, intent trước SMTP, dừng khi ghi lịch sử lỗi, khóa kết quả SMTP chưa xác định và không cho đổi tên để vượt khóa, migration v2 nguyên tử, CI hoạt động và cổng coverage, cài wheel/editable có tài nguyên.
- **Bất biến**: Giữ MIME filename RFC 2047 của v3.1.1, Windows DPAPI, PyWebView và giới hạn đường dẫn native. Dùng fake SMTP và database/thư mục tạm khi kiểm tra.
- **Giới hạn cần ghi rõ**: Chưa có UI đối soát lần gửi chưa xác định; cần quản trị viên kiểm tra thư Gmail và Message-ID. Không xóa lịch sử để vượt khóa. Chưa kiểm tra Gmail thật/GUI end-to-end. Máy không có Inno Setup nên chưa tạo `Setup.exe` v3.1.2.
- **Build cục bộ cuối**: Đã build thành công app + updater từ mã cuối v3.1.2, kiểm chứng archive (main 11 mục, updater 54 mục), Windows FileVersion `3.1.2.0`, 4 tài nguyên web/icon đúng byte và updater `--help` exit 0. Log: `C:\Users\minhh\AppData\Local\Temp\opencode\opencode-v3.1.2-final-build-w57_l_1n\build.log`. Mã trong bản sao build khớp mã app đã kiểm tra trong checkout.
- **Kiểm tra cuối**: 157/157 test đạt, coverage có nhánh 87.82% (ngưỡng 85%), Ruff đạt, mypy đạt 24 source files, JavaScript syntax và whitespace đạt. Cài wheel/editable và đọc đủ 5 tài nguyên UI/icon từ ngoài checkout đạt. Log: `C:\Users\minhh\AppData\Local\Temp\opencode\opencode-v3.1.2-final-quality-huxxcn8w`.
- **Review độc lập**: Bốn phát hiện bổ sung đã được tái hiện và sửa bằng regression tests. Follow-up xác nhận ba mục dispatcher/storage; SMTP dùng stdlib thật với protocol giả và full suite xác minh CC-only.
- **Đang hoàn tất**: Commit cục bộ trên `OpenCode`; push `origin/OpenCode` bị chặn bởi quyền GitHub. HTTPS dry-run trả 403 vì identity `minhhai110494` không có quyền ghi repo `minhhai1104/Sending_gmail_for_Mrs_Ha`; SSH trả `Permission denied (publickey)`. Cần người dùng xác thực tài khoản có quyền ghi; không tự đổi remote hay credentials toàn cục. Không báo nhánh remote đã tạo khi push chưa thành công.
- **Kế hoạch**: `docs/superpowers/plans/2026-11-29-mail-safety-fixes.md`.

## Mốc Trước: v3.1.1 ("Domain Mail Attachment Compatibility")

- **Sprint Goal**:
  - Kế thừa trọn vẹn bản tái thiết kế toàn diện **v3.0.0 ("Zero-Manual Enterprise")** và **v3.1.0 ("High-Density 50+ Supplier Table")** (PyWebView + Edge WebView2, SQLite WAL SSOT, Windows DPAPI Vault, Động cơ Khớp File 3 Tầng, Bảng NCC 1 dòng 38px tối ưu 50+ đối tác, Bộ cài 1-Click `Setup.exe`, OTA 2 tiến trình SHA-256).
  - **Bản vá khẩn cấp v3.1.1 (21/11/2026)**: Khắc phục triệt để lỗi hỏng tên file đính kèm & mất đuôi `.xlsx`/`.pdf` khi gửi sang mail domain doanh nghiệp (DaouOffice `@hso.co.kr`, Hiworks, Naver Works, Outlook/Exchange cũ) tại `app/adapters/smtp_mailer.py` (chuyển từ RFC 2231 `filename*0*=` sang RFC 2047 UTF-8 Base64 trên cả `Content-Type; name=` và `Content-Disposition; filename=`, chuẩn hóa NFC, bảng MIME tường minh cho `.xlsx`/`.xls`/`.pdf`/logo, giữ nguyên tương thích 100% trên Gmail).
- **Trạng thái**: **Hoàn tất 100% (`v3.1.1` Verified, Built & Published on GitHub Releases)**.
- **Bằng chứng Kiểm chứng Thực nghiệm (`v3.1.1`)**:
  - `ruff check app tests scripts main.py updater_runner.py` (kèm rule bảo mật `S` & `B`): **0 errors**.
  - `mypy app main.py updater_runner.py`: **0 errors** (24 source files).
  - `pytest -v --cov --cov-fail-under=85`: **76/76 Passed (100%)**, tổng branch coverage **86.49%**.
  - **Đóng gói thực tế**: `Ban_phat_hanh/Cai_dat_Gui_mail_Haesung_Vina_v3.1.1.exe` (Inno Setup Per-User 1-Click) + `Ban_phat_hanh/App/Gui_mail_nha_cung_cap.exe` + `Ban_phat_hanh/App/updater.exe` + `Ban_phat_hanh/Gui_mail_nha_cung_cap_v3.1.1.zip` + `Ban_phat_hanh/version.json` (SHA-256).

