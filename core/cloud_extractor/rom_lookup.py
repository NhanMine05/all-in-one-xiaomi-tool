"""Tra cứu link Xiaomi Recovery ROM đa nguồn (hyperos.fans, xiaomirom.com, mifirm.net, mirom.ezbox.idv.tw, XiaomiFirmwareUpdater)."""

from __future__ import annotations

import concurrent.futures
import json
import re
import ssl
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from core.cloud_extractor.http_range import ROM_MIRRORS, USER_AGENT

HYPEROS_FANS_DEVICE_URL = "https://data.hyperos.fans/devices/{codename}.json"
HYPEROS_FANS_INDEX_URL = "https://data.hyperos.fans/devices.json"
XIAOMIROM_BASE_URL = "https://xiaomirom.com"
XIAOMIROM_SERIES_URL = "https://xiaomirom.com/series/"
XFU_LATEST_YML_URL = (
    "https://raw.githubusercontent.com/XiaomiFirmwareUpdater/"
    "miui-updates-tracker/master/data/latest.yml"
)
MIFIRM_BASE_URL = "https://mifirm.net"
MIFIRM_MODEL_URL = "https://mifirm.net/model/{codename}.ttt"
MIFIRM_AJAX_MODEL_URL = "https://mifirm.net/ajax/model?query={query}"
MIROM_EZBOX_BASE_URL = "https://mirom.ezbox.idv.tw"
MIROM_EZBOX_DEVICE_URL = "https://mirom.ezbox.idv.tw/en/phone/{codename}/"
MIROM_EZBOX_INDEX_URL = "https://mirom.ezbox.idv.tw/en/phone/"

# Danh sách nguồn tra cứu theo thứ tự hiển thị & ưu tiên trên giao diện
LOOKUP_SOURCES: Tuple[str, ...] = (
    "hyperos.fans",
    "xiaomirom.com",
    "mifirm.net",
    "mirom.ezbox.idv.tw",
    "XiaomiFirmwareUpdater",
)

CANONICAL_REGIONS: Tuple[str, ...] = (
    "China",
    "Global",
    "EEA",
    "Taiwan",
    "India",
    "Indonesia",
    "Russia",
    "Turkey",
    "Japan",
)
_REGION_ORDER: Dict[str, int] = {region: idx for idx, region in enumerate(CANONICAL_REGIONS)}
_UNKNOWN_REGION_ORDER = 99

DEFAULT_LOOKUP_TIMEOUT_SECONDS = 12.0
FAST_LOOKUP_TIMEOUT_SECONDS = 10.0
CATALOG_LOOKUP_TIMEOUT_SECONDS = 15.0
MAX_XIAOMIROM_PAGES = 10
MAX_XIAOMIROM_WORKERS = 6
MAX_MIFIRM_PER_REGION = 3
MAX_MIFIRM_DOWNLOAD_PAGES = 15
MAX_MIFIRM_WORKERS = 6
MAX_MIROM_EZBOX_PER_REGION = 8
MAX_LOOKUP_PARALLEL_SOURCES = 5

_REGION_EXACT_MAP: Dict[str, str] = {
    "cn": "China",
    "china": "China",
    "zh": "China",
    "global": "Global",
    "mi": "Global",
    "intl": "Global",
    "eea": "EEA",
    "eu": "EEA",
    "europe": "EEA",
    "tw": "Taiwan",
    "taiwan": "Taiwan",
    "in": "India",
    "india": "India",
    "id": "Indonesia",
    "indonesia": "Indonesia",
    "ru": "Russia",
    "russia": "Russia",
    "tr": "Turkey",
    "turkey": "Turkey",
    "jp": "Japan",
    "japan": "Japan",
    "kr": "Korea",
    "korea": "Korea",
    "lm": "Latin America",
    "mx": "Mexico",
}

# Các từ khóa vùng cụ thể phải được kiểm tra TRƯỚC "global" (ví dụ: songyuan_eea_global -> EEA)
_REGION_KEYWORD_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("china", "China"),
    ("eea", "EEA"),
    ("europe", "EEA"),
    ("taiwan", "Taiwan"),
    ("india", "India"),
    ("indonesia", "Indonesia"),
    ("russia", "Russia"),
    ("turkey", "Turkey"),
    ("japan", "Japan"),
    ("korea", "Korea"),
)

_REGION_CODE_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("cn", "China"),
    ("eu", "EEA"),
    ("tw", "Taiwan"),
    ("in", "India"),
    ("id", "Indonesia"),
    ("ru", "Russia"),
    ("tr", "Turkey"),
    ("jp", "Japan"),
    ("kr", "Korea"),
)

_SOURCE_PRIORITY: Dict[str, int] = {
    "hyperos.fans": 5,
    "xiaomirom.com": 4,
    "mifirm.net": 3,
    "mirom.ezbox.idv.tw": 2,
    "XiaomiFirmwareUpdater": 1,
}
_MISSING_META_VALUES = frozenset({"", "Unknown", "—"})

# Mã vùng 2 ký tự trong mã bản dựng 7 chữ cái của Xiaomi (vd: OS4.0.8.0.XPMCNXM -> CN)
_BUILD_REGION_CODE_RE = re.compile(
    r"\.[A-Z]{3}(CN|MI|EU|TW|IN|ID|RU|TR|JP|KR|LM|MX)[A-Z]{2}$",
    re.IGNORECASE,
)

_XIAOMIROM_LINK_RE = re.compile(
    r'(?:href|nav)=["\']?((?:https?://xiaomirom\.com)?/rom/[^\s"\'<>]+)',
    re.IGNORECASE,
)
_XIAOMIROM_ZIP_RE = re.compile(
    r"([A-Za-z0-9._-]+(?:-ota_full-[A-Za-z0-9._-]+-user-[0-9.]+-[0-9a-fA-F]{8,16}"
    r"|_[A-Za-z0-9._-]+_[0-9a-fA-F]{10}_[0-9.]+)\.zip)"
)
_MIFIRM_ZIP_SECTION_RE = re.compile(
    r'id=["\']([a-z0-9_-]+)-zip-(stable|dev)["\']',
    re.IGNORECASE,
)
_MIFIRM_ROW_RE = re.compile(
    r"<tr[^>]*>\s*<td[^>]*>\s*([^<\s]+)\s*</td>\s*<td[^>]*>\s*([^<]*?)\s*</td>.*?"
    r'href=["\']\s*((?:https?://mifirm\.net)?/downloadzip/\d+)\s*["\']',
    re.IGNORECASE | re.DOTALL,
)
_MIFIRM_FILENAME_RE = re.compile(
    r"File\s+name\s*</div>\s*<div[^>]*>\s*([^<\s]+\.zip)\s*</div>",
    re.IGNORECASE,
)
_MIROM_EZBOX_INDEX_RE = re.compile(
    r'<a[^>]+href=["\']/en/phone/([a-z0-9_]+)/["\'][^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)


@dataclass
class RomLookupEntry:
    region: str
    version: str
    android_ver: str
    filename: str
    url: str
    source: str = ""
    # Danh sách toàn bộ nguồn cùng xác nhận tệp ROM này sau khi gộp trùng lặp
    sources: Tuple[str, ...] = ()


def _http_get_text(url: str, timeout: float = DEFAULT_LOOKUP_TIMEOUT_SECONDS) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    ssl_context = ssl.create_default_context()
    with urllib.request.urlopen(request, timeout=timeout, context=ssl_context) as response:
        return response.read().decode("utf-8", errors="replace")


def _resolve_http_get_text() -> Callable[[str, float], str]:
    """Lấy hàm tải HTTP qua package facade để giữ tương thích khi test monkeypatch core.cloud_extractor._http_get_text."""
    package_module = sys.modules.get("core.cloud_extractor")
    if package_module is not None:
        patched = getattr(package_module, "_http_get_text", None)
        if callable(patched):
            return patched
    return _http_get_text


def _fetch_text(url: str, timeout: float = DEFAULT_LOOKUP_TIMEOUT_SECONDS) -> str:
    return _resolve_http_get_text()(url, timeout=timeout)


def normalize_region_label(raw: str) -> str:
    """Chuẩn hóa mã vùng, slug URL hoặc tên nhánh ROM về nhãn khu vực Xiaomi chuẩn."""
    normalized = (raw or "").strip().lower()
    if not normalized:
        return "Global"

    exact_match = _REGION_EXACT_MAP.get(normalized)
    if exact_match is not None:
        return exact_match

    tokens = [token for token in re.split(r"[^a-z0-9]+", normalized) if token]
    token_set = set(tokens)
    for keyword, label in _REGION_KEYWORD_PAIRS:
        if keyword in token_set:
            return label

    # Khớp mã 2 ký tự nằm giữa dấu '_' hoặc '-' (ví dụ: songyuan_tw_global -> Taiwan)
    for code, label in _REGION_CODE_PAIRS:
        if f"_{code}_" in f"_{normalized}_" or f"-{code}-" in f"-{normalized}-":
            return label

    if "global" in token_set:
        return "Global"
    return "Global"


def _detect_region_label(slug: str) -> str:
    return normalize_region_label(slug)


def _detect_region_from_version_or_name(version: str, filename: str) -> str:
    """Suy ra khu vực từ mã bản dựng 7 chữ cái (vd: XPMCNXM -> China), dự phòng tên tệp."""
    build_match = _BUILD_REGION_CODE_RE.search((version or "").strip())
    if build_match:
        return normalize_region_label(build_match.group(1))
    return normalize_region_label(filename)


def _version_sort_key(version: str) -> Tuple[int, Tuple[int, ...], str]:
    """Tạo khóa sắp xếp ưu tiên bản HyperOS (OS*) mới hơn MIUI (V*) và số phiên bản lớn hơn."""
    text = (version or "").strip()
    upper = text.upper()
    tier = 2 if upper.startswith("OS") else (1 if upper.startswith("V") else 0)
    match = re.search(r"(\d+(?:\.\d+)*)", text)
    version_numbers = tuple(int(part) for part in match.group(1).split(".")) if match else ()
    return (tier, version_numbers, text)


def _is_secondary_rom_entry(entry: RomLookupEntry) -> bool:
    """Xác định bản ROM phụ (Demo / Enterprise) để xếp sau bản Stable chính thức."""
    filename_lower = entry.filename.lower()
    version_lower = entry.version.lower()
    return (
        ("_demo" in filename_lower)
        or ("demo-" in filename_lower)
        or (".ep." in version_lower)
        or ("epstdee" in filename_lower)
    )


def parse_rom_zip_metadata(zname: str) -> Optional[Tuple[str, str]]:
    """Trích xuất cặp (phiên_bản_OS, phiên_bản_Android) từ tên tệp Recovery ROM .zip của Xiaomi."""
    hyperos_match = re.search(r"-ota_full-([A-Za-z0-9.]+)-user-([0-9.]+)-[0-9a-fA-F]{8,16}\.zip$", zname)
    if hyperos_match:
        return hyperos_match.group(1), hyperos_match.group(2)

    parts = zname[:-4].split("_") if zname.lower().endswith(".zip") else []
    if "_pre_" in zname and len(parts) >= 6:
        return parts[3], parts[-1]
    if len(parts) >= 5:
        return parts[2], parts[-1]
    return None


def parse_xiaomirom_series_links(html: str, filter_token: str = "") -> List[str]:
    """Trích xuất các đường dẫn trang ROM theo khu vực (/rom/...) từ HTML của xiaomirom.com."""
    pages: List[str] = []
    normalized_token = filter_token.strip().lower()
    token_slug = re.sub(r"[\s_]+", "-", normalized_token) if normalized_token else ""
    base_codename = normalized_token.split("_")[0] if normalized_token else ""

    for match in _XIAOMIROM_LINK_RE.finditer(html):
        href = match.group(1)
        if href.startswith("/"):
            href = XIAOMIROM_BASE_URL + href
        if normalized_token:
            slug = href.rstrip("/").rsplit("/", 1)[-1].lower()
            if f"-{base_codename}-" not in f"-{slug}-" and token_slug not in slug:
                continue
        if href not in pages:
            pages.append(href)
    return pages


def parse_xiaomirom_region_zips(
    page_html: str,
    region: str,
    max_per_region: int = 8,
) -> List[RomLookupEntry]:
    """Trích xuất danh sách tệp Recovery .zip từ một trang khu vực trên xiaomirom.com."""
    normalized_region = normalize_region_label(region)
    entries: List[RomLookupEntry] = []
    seen_filenames = set()

    for match in _XIAOMIROM_ZIP_RE.finditer(page_html):
        zip_name = match.group(1)
        if zip_name in seen_filenames:
            continue
        seen_filenames.add(zip_name)
        parsed_meta = parse_rom_zip_metadata(zip_name)
        if not parsed_meta:
            continue
        os_version, android_version = parsed_meta
        entries.append(
            RomLookupEntry(
                region=normalized_region,
                version=os_version,
                android_ver=android_version,
                filename=zip_name,
                url=f"{ROM_MIRRORS[0]}/{os_version}/{zip_name}",
                source="xiaomirom.com",
            )
        )
        if len(entries) >= max_per_region:
            break
    return entries


def parse_hyperos_fans_index(index_data: object, query: str, max_matches: int = 3) -> List[str]:
    """Tìm mã máy (codename) khớp từ khóa từ chỉ mục data.hyperos.fans/devices.json."""
    if not isinstance(index_data, dict):
        return []
    normalized_query = query.strip().lower()
    if not normalized_query:
        return []
    query_tokens = [token for token in re.split(r"[\s/_-]+", normalized_query) if token]
    if not query_tokens:
        return []

    exact_matches: List[str] = []
    partial_matches: List[str] = []
    seen_codes = set()

    for brand_block in index_data.values():
        if not isinstance(brand_block, dict):
            continue
        devices = brand_block.get("devices")
        if not isinstance(devices, list):
            continue
        for device in devices:
            if not isinstance(device, dict):
                continue
            codename = str(device.get("code") or "").strip().lower()
            if not codename or codename in seen_codes:
                continue
            name_obj = device.get("name") or {}
            series_obj = device.get("series") or {}
            name_en = str(name_obj.get("en") or "").lower() if isinstance(name_obj, dict) else str(name_obj).lower()
            name_zh = str(name_obj.get("zh") or "").lower() if isinstance(name_obj, dict) else ""
            series_en = str(series_obj.get("en") or "").lower() if isinstance(series_obj, dict) else ""
            searchable_text = f"{codename} {name_en} {name_zh} {series_en}"

            if codename == normalized_query or codename == normalized_query.split("_")[0]:
                seen_codes.add(codename)
                exact_matches.append(codename)
            elif all(token in searchable_text for token in query_tokens):
                seen_codes.add(codename)
                partial_matches.append(codename)

    return (exact_matches + partial_matches)[:max_matches]


def _is_hyperos_secondary_branch(branch: dict, branch_code: str, branch_name_en: str) -> bool:
    """Phân biệt nhánh Demo / Enterprise (EP) để không đẩy lên trước bản Stable."""
    ep_raw = str(branch.get("ep") or "0")
    ep_flag = int(ep_raw) if ep_raw.isdigit() else 0
    id_tag = str(branch.get("idtag") or "").strip().upper()
    branch_code_lower = branch_code.lower()
    branch_name_lower = branch_name_en.lower()
    return (
        ep_flag != 0
        or "demo" in branch_code_lower
        or "demo" in branch_name_lower
        or "enterprise" in branch_name_lower
        or id_tag in {"CNOD", "EPSTD"}
        or id_tag.startswith("EP")
    )


def parse_hyperos_fans_device_json(data: object, max_per_region: int = 12) -> List[RomLookupEntry]:
    """Phân tích JSON thiết bị của hyperos.fans thành danh sách RomLookupEntry đã sắp xếp theo khu vực."""
    if not isinstance(data, dict):
        return []
    branches = data.get("branches")
    if not isinstance(branches, list):
        return []

    by_region: Dict[str, List[Tuple[int, RomLookupEntry]]] = {}
    seen_filenames = set()

    for branch in branches:
        if not isinstance(branch, dict):
            continue
        raw_region = str(branch.get("region") or "").strip()
        branch_code = str(branch.get("branchCode") or "").strip()
        name_obj = branch.get("name")
        branch_name_en = (
            str(name_obj.get("en") or "").strip()
            if isinstance(name_obj, dict)
            else str(name_obj or "").strip()
        )
        region = normalize_region_label(raw_region or branch_code or branch_name_en)
        branch_priority = 1 if _is_hyperos_secondary_branch(branch, branch_code, branch_name_en) else 0

        roms = branch.get("roms")
        if not isinstance(roms, dict):
            continue
        for version_key, rom_info in roms.items():
            if not isinstance(rom_info, dict):
                continue
            recovery_ref = str(rom_info.get("recovery") or "").strip()
            if not recovery_ref or not recovery_ref.lower().endswith(".zip"):
                continue

            if recovery_ref.lower().startswith(("http://", "https://")):
                rom_url = recovery_ref
                filename = urllib.parse.urlsplit(recovery_ref).path.rsplit("/", 1)[-1]
            else:
                filename = recovery_ref.rsplit("/", 1)[-1]
                rom_url = ""

            if not filename:
                continue
            filename_key = filename.lower()
            if filename_key in seen_filenames:
                continue

            parsed_meta = parse_rom_zip_metadata(filename)
            os_version = str(rom_info.get("os") or "").strip()
            if not os_version:
                os_version = parsed_meta[0] if parsed_meta else str(version_key or "").strip()
            if not os_version:
                continue

            android_version = str(rom_info.get("android") or "").strip()
            if not android_version:
                android_version = parsed_meta[1] if parsed_meta else "—"

            if not rom_url:
                rom_url = f"{ROM_MIRRORS[0]}/{os_version}/{filename}"

            seen_filenames.add(filename_key)
            entry = RomLookupEntry(
                region=region,
                version=os_version,
                android_ver=android_version,
                filename=filename,
                url=rom_url,
                source="hyperos.fans",
            )
            by_region.setdefault(region, []).append((branch_priority, entry))

    results: List[RomLookupEntry] = []
    for region in sorted(by_region.keys(), key=lambda reg: (_REGION_ORDER.get(reg, _UNKNOWN_REGION_ORDER), reg)):
        bucket = by_region[region]
        # Sắp xếp ổn định: mới nhất trước, sau đó đẩy nhánh Stable (priority=0) lên trước Demo/EP (priority=1)
        bucket.sort(key=lambda pair: _version_sort_key(pair[1].version), reverse=True)
        bucket.sort(key=lambda pair: pair[0])
        results.extend(entry for _, entry in bucket[:max_per_region])
    return results


def lookup_hyperos_fans_roms(query: str, max_per_region: int = 12) -> List[RomLookupEntry]:
    """Truy vấn JSON từ hyperos.fans (ưu tiên mã máy trực tiếp, dự phòng tìm theo tên qua devices.json)."""
    normalized_query = query.strip().lower()
    if not normalized_query:
        return []
    base_codename = normalized_query.split("_")[0]

    # 1. Tra trực tiếp JSON theo mã máy (~25 KB, phản hồi nhanh)
    for candidate_code in dict.fromkeys([normalized_query, base_codename]):
        if not re.fullmatch(r"[a-z0-9-]+", candidate_code):
            continue
        try:
            response_text = _fetch_text(
                HYPEROS_FANS_DEVICE_URL.format(codename=candidate_code),
                timeout=FAST_LOOKUP_TIMEOUT_SECONDS,
            )
            entries = parse_hyperos_fans_device_json(json.loads(response_text), max_per_region=max_per_region)
            if entries:
                return entries
        except Exception:
            pass

    # 2. Dự phòng tra theo từ khóa tên máy qua devices.json (ví dụ: "k100 pro max", "xiaomi 13")
    try:
        index_text = _fetch_text(HYPEROS_FANS_INDEX_URL, timeout=DEFAULT_LOOKUP_TIMEOUT_SECONDS)
        matched_codes = parse_hyperos_fans_index(json.loads(index_text), normalized_query, max_matches=3)
    except Exception:
        return []

    if not matched_codes:
        return []

    def fetch_codename(codename: str) -> List[RomLookupEntry]:
        try:
            response_text = _fetch_text(
                HYPEROS_FANS_DEVICE_URL.format(codename=codename),
                timeout=FAST_LOOKUP_TIMEOUT_SECONDS,
            )
            return parse_hyperos_fans_device_json(json.loads(response_text), max_per_region=max_per_region)
        except Exception:
            return []

    entries: List[RomLookupEntry] = []
    if len(matched_codes) == 1:
        entries.extend(fetch_codename(matched_codes[0]))
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(matched_codes)) as pool:
            for chunk in pool.map(fetch_codename, matched_codes):
                entries.extend(chunk)
    return entries


def lookup_xiaomirom_roms(query: str) -> List[RomLookupEntry]:
    """Truy vấn trang /series/<codename>/ và các trang khu vực trên xiaomirom.com."""
    normalized_query = query.strip().lower()
    if not normalized_query:
        return []
    base_codename = normalized_query.split("_")[0]

    rom_pages: List[str] = []
    # 1. Tra trực tiếp trang /series/<codename>/ (~13 KB)
    for candidate_code in dict.fromkeys([normalized_query, base_codename]):
        if not re.fullmatch(r"[a-z0-9-]+", candidate_code):
            continue
        try:
            series_html = _fetch_text(
                f"{XIAOMIROM_SERIES_URL}{candidate_code}/",
                timeout=FAST_LOOKUP_TIMEOUT_SECONDS,
            )
            rom_pages = parse_xiaomirom_series_links(series_html)
            if rom_pages:
                break
        except Exception:
            pass

    # 2. Dự phòng quét toàn bộ danh mục /series/ khi người dùng nhập tên thương mại
    if not rom_pages:
        try:
            catalog_html = _fetch_text(XIAOMIROM_SERIES_URL, timeout=CATALOG_LOOKUP_TIMEOUT_SECONDS)
            rom_pages = parse_xiaomirom_series_links(catalog_html, filter_token=normalized_query)
        except Exception:
            pass

    rom_pages.sort(
        key=lambda page_url: _REGION_ORDER.get(
            _detect_region_label(page_url.rstrip("/").rsplit("/", 1)[-1]),
            _UNKNOWN_REGION_ORDER,
        )
    )

    def fetch_region_page(page_url: str) -> List[RomLookupEntry]:
        slug = page_url.rstrip("/").rsplit("/", 1)[-1]
        region_label = _detect_region_label(slug)
        try:
            page_html = _fetch_text(page_url, timeout=DEFAULT_LOOKUP_TIMEOUT_SECONDS)
            return parse_xiaomirom_region_zips(page_html, region_label)
        except Exception:
            return []

    results: List[RomLookupEntry] = []
    target_pages = rom_pages[:MAX_XIAOMIROM_PAGES]
    if target_pages:
        worker_count = min(MAX_XIAOMIROM_WORKERS, len(target_pages))
        with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count) as pool:
            for chunk in pool.map(fetch_region_page, target_pages):
                results.extend(chunk)
    return results


def parse_mifirm_ajax_models(payload: object, max_matches: int = 3) -> List[str]:
    """Trích xuất danh sách mã máy (codename) từ JSON autocomplete của mifirm.net/ajax/model."""
    if not isinstance(payload, dict):
        return []
    suggestions = payload.get("suggestions")
    if not isinstance(suggestions, list):
        return []
    codenames: List[str] = []
    seen = set()
    for item in suggestions:
        if not isinstance(item, dict):
            continue
        code = str(item.get("data") or "").strip().lower()
        if code and re.fullmatch(r"[a-z0-9_-]+", code) and code not in seen:
            seen.add(code)
            codenames.append(code)
            if len(codenames) >= max_matches:
                break
    return codenames


def parse_mifirm_model_zip_links(
    model_html: str,
    max_per_region: int = MAX_MIFIRM_PER_REGION,
) -> List[Tuple[str, str, str, str]]:
    """Trích danh sách (region, os_version, android_ver, downloadzip_url) từ các bảng ZIP của mifirm.net."""
    section_matches = list(_MIFIRM_ZIP_SECTION_RE.finditer(model_html))
    if not section_matches:
        return []

    by_region: Dict[str, List[Tuple[int, str, str, str]]] = {}
    seen_urls = set()

    for idx, section_match in enumerate(section_matches):
        region = normalize_region_label(section_match.group(1))
        branch_priority = 0 if section_match.group(2).lower() == "stable" else 1
        start_pos = section_match.end()
        # Cắt đoạn HTML đến trước panel tab tiếp theo để không trộn dữ liệu Fastboot/.tgz
        next_pane = re.search(
            r'id=["\'][a-z0-9_-]+-(?:fastboot|zip)-(?:stable|dev)["\']',
            model_html[start_pos:],
            re.IGNORECASE,
        )
        end_pos = start_pos + next_pane.start() if next_pane else len(model_html)
        section_html = model_html[start_pos:end_pos]

        for row_match in _MIFIRM_ROW_RE.finditer(section_html):
            os_version = row_match.group(1).strip()
            android_version = row_match.group(2).strip() or "—"
            href = row_match.group(3).strip()
            if href.startswith("/"):
                href = MIFIRM_BASE_URL + href
            if href in seen_urls or not os_version:
                continue
            seen_urls.add(href)
            by_region.setdefault(region, []).append(
                (branch_priority, os_version, android_version, href)
            )

    selected: List[Tuple[str, str, str, str]] = []
    for region in sorted(
        by_region.keys(),
        key=lambda reg: (_REGION_ORDER.get(reg, _UNKNOWN_REGION_ORDER), reg),
    ):
        bucket = by_region[region]
        bucket.sort(key=lambda item: _version_sort_key(item[1]), reverse=True)
        bucket.sort(key=lambda item: item[0])
        for _prio, os_version, android_version, dl_url in bucket[:max_per_region]:
            selected.append((region, os_version, android_version, dl_url))
    return selected[:MAX_MIFIRM_DOWNLOAD_PAGES]


def parse_mifirm_download_filename(download_html: str) -> Optional[str]:
    """Đọc tên tệp Recovery ROM `.zip` chính thức từ trang chi tiết mifirm.net/downloadzip/<id>."""
    match = _MIFIRM_FILENAME_RE.search(download_html)
    if match:
        return match.group(1).strip()
    fallback_match = _XIAOMIROM_ZIP_RE.search(download_html)
    return fallback_match.group(1).strip() if fallback_match else None


def lookup_mifirm_roms(
    query: str,
    max_per_region: int = MAX_MIFIRM_PER_REGION,
) -> List[RomLookupEntry]:
    """Truy vấn mifirm.net (ưu tiên trang /model/<codename>.ttt, dự phòng tìm qua /ajax/model)."""
    normalized_query = query.strip().lower()
    if not normalized_query:
        return []
    base_codename = normalized_query.split("_")[0]

    candidate_rows: List[Tuple[str, str, str, str]] = []
    # 1. Tra trực tiếp trang model theo codename
    for candidate_code in dict.fromkeys([normalized_query, base_codename]):
        if not re.fullmatch(r"[a-z0-9_-]+", candidate_code):
            continue
        try:
            model_html = _fetch_text(
                MIFIRM_MODEL_URL.format(codename=candidate_code),
                timeout=FAST_LOOKUP_TIMEOUT_SECONDS,
            )
            candidate_rows = parse_mifirm_model_zip_links(
                model_html, max_per_region=max_per_region
            )
            if candidate_rows:
                break
        except Exception:
            pass

    # 2. Dự phòng tra mã máy theo tên thương mại qua JSON autocomplete của MiFirm
    if not candidate_rows:
        try:
            ajax_url = MIFIRM_AJAX_MODEL_URL.format(
                query=urllib.parse.quote(normalized_query)
            )
            matched_codes = parse_mifirm_ajax_models(
                json.loads(_fetch_text(ajax_url, timeout=FAST_LOOKUP_TIMEOUT_SECONDS)),
                max_matches=2,
            )
        except Exception:
            matched_codes = []

        for code in matched_codes:
            try:
                model_html = _fetch_text(
                    MIFIRM_MODEL_URL.format(codename=code),
                    timeout=FAST_LOOKUP_TIMEOUT_SECONDS,
                )
                candidate_rows.extend(
                    parse_mifirm_model_zip_links(model_html, max_per_region=max_per_region)
                )
            except Exception:
                continue
        candidate_rows = candidate_rows[:MAX_MIFIRM_DOWNLOAD_PAGES]

    if not candidate_rows:
        return []

    def resolve_download_row(
        row: Tuple[str, str, str, str],
    ) -> Optional[RomLookupEntry]:
        region, os_version, android_version, download_url = row
        try:
            download_html = _fetch_text(download_url, timeout=FAST_LOOKUP_TIMEOUT_SECONDS)
        except Exception:
            return None
        zip_name = parse_mifirm_download_filename(download_html)
        if not zip_name:
            return None
        parsed_meta = parse_rom_zip_metadata(zip_name)
        final_version = os_version or (parsed_meta[0] if parsed_meta else "Unknown")
        final_android = (
            android_version
            if android_version and android_version != "—"
            else (parsed_meta[1] if parsed_meta else "—")
        )
        return RomLookupEntry(
            region=region,
            version=final_version,
            android_ver=final_android,
            filename=zip_name,
            url=f"{ROM_MIRRORS[0]}/{final_version}/{zip_name}",
            source="mifirm.net",
        )

    entries: List[RomLookupEntry] = []
    worker_count = min(MAX_MIFIRM_WORKERS, len(candidate_rows))
    with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count) as pool:
        for resolved in pool.map(resolve_download_row, candidate_rows):
            if resolved is not None:
                entries.append(resolved)
    return entries


def parse_mirom_ezbox_index(index_html: str, query: str, max_matches: int = 3) -> List[str]:
    """Tìm mã máy khớp từ khóa trên trang danh mục mirom.ezbox.idv.tw/en/phone/."""
    normalized_query = query.strip().lower()
    query_tokens = [token for token in re.split(r"[\s/_-]+", normalized_query) if token]
    if not query_tokens:
        return []

    exact_matches: List[str] = []
    partial_matches: List[str] = []
    seen = set()

    for match in _MIROM_EZBOX_INDEX_RE.finditer(index_html):
        codename = match.group(1).strip().lower()
        if not codename or codename in seen:
            continue
        label_text = re.sub(r"<[^>]+>", " ", match.group(2))
        searchable = f"{codename} {label_text}".lower()
        if codename == normalized_query or codename == normalized_query.split("_")[0]:
            seen.add(codename)
            exact_matches.append(codename)
        elif all(token in searchable for token in query_tokens):
            seen.add(codename)
            partial_matches.append(codename)
    return (exact_matches + partial_matches)[:max_matches]


def parse_mirom_ezbox_device_html(
    page_html: str,
    max_per_region: int = MAX_MIROM_EZBOX_PER_REGION,
) -> List[RomLookupEntry]:
    """Trích danh sách gói Recovery ROM đầy đủ (bỏ qua OTA incremental) từ trang mirom.ezbox.idv.tw."""
    by_region: Dict[str, List[RomLookupEntry]] = {}
    seen_filenames = set()

    for match in _XIAOMIROM_ZIP_RE.finditer(page_html):
        zip_name = match.group(1)
        filename_key = zip_name.lower()
        # Bỏ qua bản vá tăng dần (incremental) vì payload.bin không chứa đầy đủ phân vùng
        if filename_key in seen_filenames or "-ota_incremental-" in filename_key:
            continue
        parsed_meta = parse_rom_zip_metadata(zip_name)
        if not parsed_meta:
            continue
        seen_filenames.add(filename_key)
        os_version, android_version = parsed_meta
        region = _detect_region_from_version_or_name(os_version, zip_name)
        entry = RomLookupEntry(
            region=region,
            version=os_version,
            android_ver=android_version,
            filename=zip_name,
            url=f"{ROM_MIRRORS[0]}/{os_version}/{zip_name}",
            source="mirom.ezbox.idv.tw",
        )
        by_region.setdefault(region, []).append(entry)

    results: List[RomLookupEntry] = []
    for region in sorted(
        by_region.keys(),
        key=lambda reg: (_REGION_ORDER.get(reg, _UNKNOWN_REGION_ORDER), reg),
    ):
        bucket = by_region[region]
        bucket.sort(key=lambda entry: _version_sort_key(entry.version), reverse=True)
        results.extend(bucket[:max_per_region])
    return results


def lookup_mirom_ezbox_roms(
    query: str,
    max_per_region: int = MAX_MIROM_EZBOX_PER_REGION,
) -> List[RomLookupEntry]:
    """Truy vấn mirom.ezbox.idv.tw (1 HTTP GET trực tiếp cho toàn bộ khu vực theo codename)."""
    normalized_query = query.strip().lower()
    if not normalized_query:
        return []
    base_codename = normalized_query.split("_")[0]

    for candidate_code in dict.fromkeys([normalized_query, base_codename]):
        if not re.fullmatch(r"[a-z0-9_]+", candidate_code):
            continue
        try:
            page_html = _fetch_text(
                MIROM_EZBOX_DEVICE_URL.format(codename=candidate_code),
                timeout=FAST_LOOKUP_TIMEOUT_SECONDS,
            )
            entries = parse_mirom_ezbox_device_html(page_html, max_per_region=max_per_region)
            if entries:
                return entries
        except Exception:
            pass

    # Dự phòng tìm codename theo tên thương mại trên trang danh mục /en/phone/
    try:
        index_html = _fetch_text(
            MIROM_EZBOX_INDEX_URL, timeout=CATALOG_LOOKUP_TIMEOUT_SECONDS
        )
        matched_codes = parse_mirom_ezbox_index(index_html, normalized_query, max_matches=2)
    except Exception:
        return []

    entries: List[RomLookupEntry] = []
    for code in matched_codes:
        try:
            page_html = _fetch_text(
                MIROM_EZBOX_DEVICE_URL.format(codename=code),
                timeout=FAST_LOOKUP_TIMEOUT_SECONDS,
            )
            entries.extend(
                parse_mirom_ezbox_device_html(page_html, max_per_region=max_per_region)
            )
        except Exception:
            continue
    return entries


def lookup_xfu_roms(query: str) -> List[RomLookupEntry]:
    """Truy vấn danh sách bản dựng mới nhất từ XiaomiFirmwareUpdater (miui-updates-tracker/data/latest.yml)."""
    normalized_query = query.strip().lower()
    if not normalized_query:
        return []
    base_codename = normalized_query.split("_")[0]

    results: List[RomLookupEntry] = []
    try:
        yaml_text = _fetch_text(XFU_LATEST_YML_URL, timeout=CATALOG_LOOKUP_TIMEOUT_SECONDS)
        for block in yaml_text.split("\n- "):
            block_lower = block.lower()
            if f"codename: {base_codename}" not in block_lower:
                continue
            if "method: recovery" not in block_lower:
                continue
            link_match = re.search(r"link:\s*(https?://\S+\.zip)", block, re.IGNORECASE)
            if not link_match:
                continue
            file_url = link_match.group(1).strip()
            zip_name = file_url.rsplit("/", 1)[-1]
            parsed_meta = parse_rom_zip_metadata(zip_name)
            os_version, android_version = parsed_meta if parsed_meta else ("Unknown", "—")

            region = _detect_region_from_version_or_name(os_version, zip_name)
            name_match = re.search(r"name:\s*(.+)", block)
            if name_match:
                device_name = name_match.group(1).strip()
                if any(
                    keyword in device_name.lower()
                    for keyword in (
                        "china",
                        "eea",
                        "europe",
                        "global",
                        "taiwan",
                        "india",
                        "indonesia",
                        "russia",
                        "turkey",
                        "japan",
                    )
                ):
                    region = normalize_region_label(device_name)

            results.append(
                RomLookupEntry(
                    region=region,
                    version=os_version,
                    android_ver=android_version,
                    filename=zip_name,
                    url=file_url,
                    source="XiaomiFirmwareUpdater",
                )
            )
    except Exception:
        pass
    return results


def _entry_quality_score(entry: RomLookupEntry) -> Tuple[int, int, int, int, int]:
    """Chấm điểm bản ghi khi gộp trùng lặp để ưu tiên mirror CDN chuẩn và metadata đầy đủ hơn."""
    url_lower = (entry.url or "").strip().lower()
    if any(url_lower.startswith(mirror.lower() + "/") for mirror in ROM_MIRRORS):
        cdn_score = 3
    elif url_lower.startswith("https://") and url_lower.endswith(".zip"):
        cdn_score = 2
    elif url_lower.startswith("http://") and url_lower.endswith(".zip"):
        cdn_score = 1
    else:
        cdn_score = 0

    has_version = 1 if (entry.version and entry.version not in _MISSING_META_VALUES) else 0
    has_android = 1 if (entry.android_ver and entry.android_ver not in _MISSING_META_VALUES) else 0
    has_canonical_region = 1 if entry.region in CANONICAL_REGIONS else 0
    source_priority = _SOURCE_PRIORITY.get(entry.source, 0)
    return (cdn_score, has_version + has_android, has_canonical_region, has_version, source_priority)


def merge_rom_lookup_entries(entries: List[RomLookupEntry]) -> List[RomLookupEntry]:
    """Gộp, chuẩn hóa khu vực, khử trùng lặp theo tên tệp và sắp xếp kết quả ROM từ nhiều nguồn."""
    deduplicated: Dict[str, RomLookupEntry] = {}
    for raw_entry in entries:
        filename = (raw_entry.filename or "").strip()
        if not filename:
            continue
        source_name = (raw_entry.source or "").strip()
        raw_sources = tuple(
            dict.fromkeys(
                s for s in (raw_entry.sources or ((source_name,) if source_name else ())) if s
            )
        )
        normalized_entry = RomLookupEntry(
            region=normalize_region_label(raw_entry.region),
            version=(raw_entry.version or "").strip() or "Unknown",
            android_ver=(raw_entry.android_ver or "").strip() or "—",
            filename=filename,
            url=(raw_entry.url or "").strip(),
            source=source_name,
            sources=raw_sources,
        )
        dedup_key = filename.lower()
        existing = deduplicated.get(dedup_key)
        if existing is None:
            deduplicated[dedup_key] = normalized_entry
            continue

        if _entry_quality_score(normalized_entry) > _entry_quality_score(existing):
            winner, loser = normalized_entry, existing
        else:
            winner, loser = existing, normalized_entry

        # Bù các trường metadata còn thiếu từ nguồn kia nhưng vẫn giữ mirror/nguồn thắng cuộc
        if winner.version in _MISSING_META_VALUES and loser.version not in _MISSING_META_VALUES:
            winner.version = loser.version
        if winner.android_ver in _MISSING_META_VALUES and loser.android_ver not in _MISSING_META_VALUES:
            winner.android_ver = loser.android_ver
        if winner.region == "Global" and loser.region != "Global" and loser.region in CANONICAL_REGIONS:
            winner.region = loser.region
        if not winner.source and loser.source:
            winner.source = loser.source
        combined_sources = sorted(
            set(winner.sources) | set(loser.sources),
            key=lambda src: (-_SOURCE_PRIORITY.get(src, 0), src),
        )
        winner.sources = tuple(combined_sources)
        deduplicated[dedup_key] = winner

    merged = list(deduplicated.values())
    merged.sort(key=lambda entry: _version_sort_key(entry.version), reverse=True)
    merged.sort(
        key=lambda entry: (
            _REGION_ORDER.get(entry.region, _UNKNOWN_REGION_ORDER),
            1 if _is_secondary_rom_entry(entry) else 0,
        )
    )
    return merged


def lookup_xiaomi_recovery_roms(query: str) -> List[RomLookupEntry]:
    """Tra cứu song song 5 nguồn ROM Xiaomi (hyperos.fans, xiaomirom.com, mifirm.net, mirom.ezbox.idv.tw, XFU)."""
    normalized_query = query.strip().lower()
    if not normalized_query:
        return []

    providers = (
        lookup_hyperos_fans_roms,
        lookup_xiaomirom_roms,
        lookup_mifirm_roms,
        lookup_mirom_ezbox_roms,
        lookup_xfu_roms,
    )
    combined: List[RomLookupEntry] = []
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=MAX_LOOKUP_PARALLEL_SOURCES
    ) as pool:
        futures = [pool.submit(provider, normalized_query) for provider in providers]
        for future in futures:
            try:
                combined.extend(future.result())
            except Exception:
                pass

    return merge_rom_lookup_entries(combined)
