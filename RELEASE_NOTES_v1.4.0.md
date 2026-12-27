## Xiaomi Recovery-to-Fastboot Studio v1.4.0

### Tiếng Việt — Thay đổi
- **Thêm tab mới `Trích xuất từ Link` (`Cloud Extractor`):**
  - Đọc trực tiếp tệp `.zip` và Android OTA `payload.bin` (`CrAU` v2) từ link HTTP/HTTPS qua giao thức **HTTP Range (`206 Partial Content`)** kèm bộ nhớ đệm khối 128 KB — trích xuất riêng từng tệp/phân vùng (`boot.img`, `init_boot.img`, `vendor_boot.img`, `vbmeta.img`...) mà **không cần tải cả gói ROM nhiều GB**.
  - Tải đa luồng song song trên nền `QThread` (tùy chỉnh 1–16 luồng), hỗ trợ hủy tải giữa chừng, tự động đối chiếu mã băm **SHA-256** và thống kê dung lượng băng thông tiết kiệm được.
  - Tích hợp hộp thoại **Tra cứu ROM Xiaomi theo mã máy (`Codename`)**: quét song song đa khu vực (`China`, `Global`, `EEA`, `Taiwan`, `India`, `Indonesia`, `Russia`), tự điền mã máy từ thiết bị ADB/Fastboot đang kết nối, hỗ trợ đầy đủ định dạng tên ROM MIUI & HyperOS 1–4+ (như `myron`, `fuxi`, `houji`, `dada`...), dự phòng nguồn `XiaomiFirmwareUpdater` và tự chuyển đổi giữa 3 mirror CDN Xiaomi.
  - Xem nhanh Metadata ROM (`META-INF/com/android/metadata`, `payload_properties.txt`), kéo-thả tệp cục bộ, và nút **chuyển tiếp 1 chạm** sang tab **Flash .img & Reboot** hoặc **Vendor Boot No-AVB** sau khi trích xuất xong.
- **Cải tiến & Sửa lỗi tab `Flash trực tiếp` (`Direct Flash`) và bộ sinh script (`.bat` / `.sh`):**
  - **Đọc trực tiếp kịch bản MiFlash chính hãng (`.bat`):** Khi nạp thư mục Fastboot ROM bên ngoài không có `rom_manifest.json`, ứng dụng phân tích nguyên bản các lệnh `fastboot` (kể cả nhánh `if exist (...) else (...)`, hậu tố `_ab`/đơn slot và thứ tự `set_active`) từ `flash_all.bat` / `flash_all_except_storage.bat` / `flash_all_except_data.bat` (vẫn chặn tuyệt đối mọi lệnh khóa Bootloader).
  - **Bảo vệ phân vùng đơn slot & tránh trùng lặp xóa dữ liệu:** Thêm `persistbak`, `dummy`, `vm-persist`, `qtvm-dtbo`, `qtvm_dtbo` vào danh sách đơn slot (`NON_AB_PARTITIONS`); tự động bỏ qua `dummy` và `persist` khi lập kế hoạch tự động; tách riêng `metadata` / `userdata` chỉ xử lý 1 lần trong chế độ **Flash sạch** và giữ nguyên khi **Cập nhật (Giữ dữ liệu)**.
  - **Phân loại cảnh báo Fastboot vô hại:** Các dòng cảnh báo thường gặp như `Failed to fetch first ... bytes of super partition` hoặc `Warning: skip copying ... avb footer due to sparse image` được hiển thị ở mức `INFO` thay vì báo đỏ `ERROR`.
  - **Tinh gọn hộp thoại xác nhận Flash:** Chỉ cần tích chọn ô xác nhận hiểu rõ rủi ro thay vì phải gõ lại mã máy thủ công.

### Tệp tải về
- **Windows 10/11 (x64):** `XiaomiRecoveryToFastbootStudio.exe`
- **Linux CachyOS / Arch (x64):** `XiaomiRecoveryToFastbootStudio-linux-x64.tar.gz`
- **Linux Ubuntu / Debian / Mint (amd64):** `xiaomi-recovery-to-fastboot-studio_1.4.0_amd64.deb`

---

### English — Changes
- **Added new `Cloud Extractor` tab (`Trích xuất từ Link`):**
  - Inspects remote `.zip` central directories and Android OTA `payload.bin` (`CrAU` v2) manifests over **HTTP Range (`206 Partial Content`)** with a 128 KB block cache — extract individual files/partitions (`boot.img`, `init_boot.img`, `vendor_boot.img`, `vbmeta.img`, etc.) without downloading multi-GB ROM packages.
  - Parallel multi-threaded `QThread` extraction (1–16 workers) with safe cancellation, automatic **SHA-256** verification, and bandwidth-saved reporting.
  - Built-in **Xiaomi Recovery ROM Lookup** dialog by codename: parallel multi-region lookup (`China`, `Global`, `EEA`, `Taiwan`, `India`, `Indonesia`, `Russia`), auto-fills codename from connected ADB/Fastboot devices, supports MIUI & HyperOS 1–4+ naming formats (`myron`, `fuxi`, `houji`, `dada`, etc.), `XiaomiFirmwareUpdater` fallback, and automatic Xiaomi CDN mirror failover.
  - Built-in ROM metadata viewer, local archive drag-and-drop, and **1-click handoff** to **Quick Flash & Reboot** or **Vendor Boot No-AVB** after extraction.
- **Direct Flash & Script Generator improvements:**
  - **Verbatim official MiFlash `.bat` parsing:** External Fastboot ROM folders without `rom_manifest.json` now parse exact `fastboot` clauses (including `if exist (...) else (...)`, `_ab` vs single-slot targets, and `set_active`) from official `.bat` scripts while still strictly blocking all bootloader-relock commands.
  - **Single-slot guards & deduplicated wipe handling:** Added `persistbak`, `dummy`, `vm-persist`, `qtvm-dtbo`, and `qtvm_dtbo` to `NON_AB_PARTITIONS`; auto-skips `dummy` and `persist` in generated/fallback plans; handles `metadata` and `userdata` cleanly once in Clean Flash and never in Update (Keep Data).
  - **Benign Fastboot warning classification:** Harmless super/AVB fetch notices (`Failed to fetch first ... bytes of super partition`, `Warning: skip copying ...`) now log as `INFO` instead of `ERROR`.
  - **Streamlined Flash confirmation dialog:** Requires only the explicit risk-acknowledgment checkbox instead of manual codename re-typing.

### Release Assets
- **Windows 10/11 (x64):** `XiaomiRecoveryToFastbootStudio.exe`
- **Linux CachyOS / Arch (x64):** `XiaomiRecoveryToFastbootStudio-linux-x64.tar.gz`
- **Linux Ubuntu / Debian / Mint (amd64):** `xiaomi-recovery-to-fastboot-studio_1.4.0_amd64.deb`
