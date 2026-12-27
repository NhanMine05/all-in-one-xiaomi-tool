## Xiaomi Recovery-to-Fastboot Studio v1.5.0

### Tiếng Việt — Thay đổi

#### 1. Giao diện hoàn toàn mới — "Cobalt Bento" (Sáng / Tối)
- **Bộ nhận diện mới "Cobalt Bento"**: nền canvas xám băng `#EDF1F7`, thẻ Bento trắng bo `18px`, điểm nhấn Royal Cobalt `#1D54B5`, chữ ink `#0F172A`. Chế độ Tối **"Midnight Cobalt"** với nền `#0C1220`, thẻ `#131C2E` và accent `#2563EB`.
- **Chuyển Sáng/Tối tức thì** từ nút Mặt trời/Mặt trăng trên thanh trên cùng hoặc trong **Cài đặt → Giao diện**; áp dụng ngay cho toàn bộ 12 trang, icon SVG tự đổi màu, không cần khởi động lại.
- **Ghi nhớ lựa chọn**: `theme` và `sidebar_expanded` được lưu vào `config.json` và khôi phục ở lần mở kế tiếp.
- Toàn bộ cặp màu chữ/nền đã được kiểm tra đạt **WCAG AA ≥ 4.5:1** (kể cả chữ phụ và metadata).

#### 2. Tab "Tổng quan" (Overview) mới
- **4 thẻ KPI Bento** hiển thị dữ liệu thật: thiết bị đang kết nối, trạng thái Bootloader, số công cụ sẵn sàng (`N/4`), dung lượng trống của ổ xuất ROM.
- **Hero card** chào mừng kèm nút hành động nhanh và **sơ đồ pipeline** Chuyển đổi → Flash an toàn.
- **Gauge nửa vòng** cho tiến độ bộ công cụ, **thanh dung lượng** đọc trực tiếp từ `shutil.disk_usage`, thẻ trạng thái driver USB Qualcomm/MediaTek.
- **Quick Access** 1 chạm tới Flash nhanh, Vendor Boot No-AVB, Xoá App Rác ADB và Scrcpy.
- Tự cập nhật theo thời gian thực khi cắm/rút thiết bị hoặc sau khi tải công cụ.

#### 3. Khung ứng dụng (Shell) mới
- **Thanh điều hướng nổi** dạng icon rail bo tròn, thu gọn (`64px`, chỉ icon + tooltip) hoặc mở rộng (`228px`, hiện đủ nhãn VI/EN) bằng 1 cú nhấp; trạng thái được ghi nhớ.
- **Brand tile tách rời** ở góc trên trái, nhấp để quay về Tổng quan.
- **Header không viền** với tiêu đề + phụ đề từng trang, pill trạng thái thiết bị, nút làm mới thiết bị, nút đổi Sáng/Tối và công tắc VI/EN.
- **Quick-Jump Search**: gõ để nhảy nhanh tới bất kỳ chức năng nào; **tìm không dấu vẫn khớp** ("xoa app rac" → "Xoá App Rác"), gợi ý trực tiếp kèm phụ đề, điều hướng bằng `↑` `↓`, `Enter` để mở, `Esc` để đóng.
- Toàn bộ trang được tái thiết kế lại theo hệ thẻ Bento, bo góc, đổ bóng mềm và nhịp khoảng cách thống nhất.

#### 4. Tra cứu Recovery ROM đa nguồn
- **Thêm nguồn `hyperos.fans`** (`data.hyperos.fans/devices/<codename>.json`), có dự phòng tra theo **tên dòng máy** qua `devices.json` (vd: "k100 pro max", "xiaomi 13").
- **Truy vấn song song 3 nguồn**: `hyperos.fans`, `xiaomirom.com` và `XiaomiFirmwareUpdater`, sau đó **gộp – chuẩn hoá – khử trùng lặp theo tên tệp** và chấm điểm chất lượng để chọn bản tốt nhất (ưu tiên `hyperos.fans`, bổ sung metadata còn thiếu từ nguồn khác).
- **Chuẩn hoá nhãn khu vực** (China, Global, EEA, Taiwan, India, Indonesia, Russia…) và thêm **cột "Nguồn"** trong bảng kết quả.
- **Lọc theo nguồn + khu vực**, chip tóm tắt số lượng theo nguồn, dòng trạng thái dạng `Hiển thị 12/38 gói…`.
- **Trạng thái rỗng thông minh thay vì bảng trắng**:
  - Không có ROM ở khu vực đang lọc → gợi ý các khu vực có ROM kèm nút **Xem tất cả khu vực**.
  - Bộ lọc không khớp → nút **Đặt lại bộ lọc**.
  - Lỗi mạng → thẻ lỗi riêng với **Thử lại** / **Nhập mã máy khác**.
  - Chưa tra cứu → thẻ hướng dẫn (idle) thay cho bảng trống.

#### 5. Design system & widget
- Thêm `DESIGN.md` mô tả token, bố cục và quy tắc thiết kế; `ui/theme.py` có `ThemeProxy` (đăng ký theo dõi, đổi theme runtime) và `apply_card_shadow`.
- Widget mới: `StorageCapacityBar`, `SemiCircleGauge`, `PipelineStackGraphic`; `LogConsole` tô màu theo mức log; helper `set_themed_icon` / `set_themed_pixmap` / `refresh_widget_tree_theme` để icon đổi màu tức thì.

#### 6. Kiểm thử
- **75 bài test** (tăng từ 68), bổ sung test cho: tìm kiếm không dấu + điều hướng bàn phím, đổi theme, gộp kết quả tra cứu đa nguồn, trạng thái rỗng của hộp thoại tra cứu, và đồng bộ khoá dịch VI/EN.

#### 7. Tương thích
- Cấu hình cũ được giữ nguyên; `config.json` chỉ thêm 2 khoá mới (`theme`, `sidebar_expanded`) với mặc định **Sáng** và **rail thu gọn**.
- Không thay đổi định dạng Fastboot ROM đầu ra, script flash hay quy trình chống brick.

### Tệp tải về
- **Windows 10/11 (x64):** `XiaomiRecoveryToFastbootStudio.exe`
- **Linux CachyOS / Arch (x64):** `XiaomiRecoveryToFastbootStudio-linux-x64.tar.gz`
- **Linux Ubuntu / Debian / Mint (amd64):** `xiaomi-recovery-to-fastboot-studio_1.5.0_amd64.deb`

---

### English — Changes

#### 1. All-new "Cobalt Bento" interface (Light / Dark)
- **New visual identity**: ice-slate canvas `#EDF1F7`, white `18px` Bento cards, Royal Cobalt accent `#1D54B5`, ink `#0F172A`. Dark mode **"Midnight Cobalt"** uses `#0C1220` canvas, `#131C2E` cards, and `#2563EB` accent.
- **Instant Light/Dark switching** from the Sun/Moon button in the top bar or **Settings → Appearance**; all 12 pages and SVG icons re-tint live, no restart required.
- **Persisted preference**: `theme` and `sidebar_expanded` are stored in `config.json` and restored on next launch.
- Every foreground/background pair was checked against **WCAG AA ≥ 4.5:1**, including helper and metadata text.

#### 2. New Overview tab
- **Four live Bento KPI cards**: connected device, bootloader state, tools ready (`N/4`), and free space on the ROM output drive.
- **Hero card** with a welcome message, primary action, and a Convert → Flash pipeline graphic.
- **Semi-circle gauge** for toolchain readiness, a **real storage bar** driven by `shutil.disk_usage`, and a Qualcomm/MediaTek USB driver status card.
- **Quick Access** cards jump straight to Quick Flash, Vendor Boot No-AVB, ADB Debloater, and Scrcpy.
- Updates in real time when a device is plugged in or tools finish downloading.

#### 3. New application shell
- **Floating icon-rail navigation** that collapses to `64px` (icons + tooltips) or expands to `228px` (full VI/EN labels) in one click, with the state remembered.
- **Detached brand tile** in the top-left corner; click it to return to Overview.
- **Borderless header** with per-page title and subtitle, live device status pill, refresh button, theme toggle, and VI/EN switcher.
- **Quick-Jump Search**: jump to any feature by typing; **diacritic-insensitive matching** ("xoa app rac" finds "Xoá App Rác"), live suggestions with subtitles, `↑` `↓` navigation, `Enter` to open, `Esc` to dismiss.
- Every page was re-skinned with the same Bento card, radius, shadow, and spacing system.

#### 4. Multi-source Recovery ROM lookup
- **Added `hyperos.fans`** (`data.hyperos.fans/devices/<codename>.json`) with a **model-keyword fallback** through `devices.json` (e.g. "k100 pro max", "xiaomi 13").
- **Three sources queried in parallel**: `hyperos.fans`, `xiaomirom.com`, and `XiaomiFirmwareUpdater`, then **merged, normalized, and deduplicated by filename** with quality scoring (hyperos.fans preferred; missing metadata backfilled from other sources).
- **Normalized region labels** (China, Global, EEA, Taiwan, India, Indonesia, Russia, …) and a new **Source** column.
- **Source and region filters**, per-source count chips, and a summary line such as `Showing 12/38 packages…`.
- **Helpful empty states instead of a blank table**:
  - No ROM in the selected region → suggests regions that do have ROMs with **Show All Regions**.
  - Filter mismatch → **Reset Filters**.
  - Network failure → dedicated error card with **Retry** / **Try Another Codename**.
  - Before searching → guided idle card instead of an empty table.

#### 5. Design system & widgets
- Added `DESIGN.md` documenting tokens, layout, and design rules; `ui/theme.py` gained `ThemeProxy` (runtime subscribers, live mode switching) and `apply_card_shadow`.
- New widgets: `StorageCapacityBar`, `SemiCircleGauge`, `PipelineStackGraphic`; `LogConsole` now color-codes log levels; `set_themed_icon` / `set_themed_pixmap` / `refresh_widget_tree_theme` re-tint icons instantly.

#### 6. Tests
- **75 tests** (up from 68), adding coverage for diacritic-insensitive search and keyboard navigation, theme switching, multi-source lookup merging, lookup dialog empty states, and VI/EN locale key parity.

#### 7. Compatibility
- Existing settings are preserved; `config.json` only gains two keys (`theme`, `sidebar_expanded`) defaulting to **Light** and **collapsed rail**.
- Output Fastboot ROM layout, flash scripts, and the anti-brick policy are unchanged.

### Release Assets
- **Windows 10/11 (x64):** `XiaomiRecoveryToFastbootStudio.exe`
- **Linux CachyOS / Arch (x64):** `XiaomiRecoveryToFastbootStudio-linux-x64.tar.gz`
- **Linux Ubuntu / Debian / Mint (amd64):** `xiaomi-recovery-to-fastboot-studio_1.5.0_amd64.deb`
