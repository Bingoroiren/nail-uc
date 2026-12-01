# -*- coding: utf-8 -*-
"""
RESET TIẾN TRÌNH CÀO GOOGLE MAPS TIỆM NAIL ÁO (AT_NAIL)
=============================================================================
Tự động dọn dẹp checkpoint và các tệp dữ liệu cũ để cào lại mới 100% từ đầu:
1. Sao lưu dữ liệu cũ vào archive/at_austria/backup_old/ (an toàn tuyệt đối).
2. Xóa checkpoint progress/progress_nail_at.json (đưa tiến trình về 0/63 vị trí).
3. Xóa các tệp thô và trung gian để engine không nạp lại Place ID cũ.
"""

import os
import shutil
import sys
from pathlib import Path

# Đảm bảo UTF-8 cho Windows Console
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent

PROGRESS_FILE = ROOT_DIR / "progress" / "progress_nail_at.json"
RAW_DATA_1 = ROOT_DIR / "data" / "raw" / "AT_NAIL_GMAP_0RAW.csv"
RAW_DATA_2 = ROOT_DIR / "AT_NAIL_GMAP_0RAW.csv"
CLEAN_DATA = ROOT_DIR / "data" / "formatted" / "AT_NAIL_GMAP_0RAW_clean.csv"
ENR_DATA = ROOT_DIR / "data" / "formatted" / "AT_NAIL_GMAP_1ENR.csv"

BACKUP_DIR = ROOT_DIR / "archive" / "at_austria" / "backup_old"
BACKUP_DIR.mkdir(parents=True, exist_ok=True)

def reset_pipeline():
    print("=" * 75)
    print("  RESET TIẾN TRÌNH CÀO GOOGLE MAPS: TIỆM NAIL ÁO (AT_NAIL)")
    print("=" * 75)

    # 1. Sao lưu an toàn
    files_to_backup = [PROGRESS_FILE, RAW_DATA_1, RAW_DATA_2, CLEAN_DATA, ENR_DATA]
    backed_up_count = 0
    for f in files_to_backup:
        if f.exists():
            dest = BACKUP_DIR / f.name
            shutil.copy2(f, dest)
            backed_up_count += 1
            print(f"  [*] Đã sao lưu dự phòng: {f.name} -> {dest.relative_to(ROOT_DIR)}")

    print(f"[+] Hoàn tất sao lưu dự phòng {backed_up_count} tệp.")

    # 2. Xóa checkpoint để scraper không bỏ qua 63 vị trí
    if PROGRESS_FILE.exists():
        PROGRESS_FILE.unlink()
        print(f"  [x] Đã xóa checkpoint: progress/progress_nail_at.json (Tiến trình về 0/63)")

    # 3. Xóa các file raw để scraper không nạp Place ID cũ
    for raw in [RAW_DATA_1, RAW_DATA_2]:
        if raw.exists():
            raw.unlink()
            print(f"  [x] Đã xóa file thô cũ: {raw.relative_to(ROOT_DIR)}")

    # 4. Xóa các file trung gian
    for inter in [CLEAN_DATA, ENR_DATA]:
        if inter.exists():
            inter.unlink()
            print(f"  [x] Đã xóa file trung gian cũ: {inter.relative_to(ROOT_DIR)}")

    print("\n" + "=" * 75)
    print("  RESET HOÀN TẤT 100%! HỆ THỐNG ĐÃ SẴN SÀNG CÀO MỚI TỪ ĐẦU.")
    print("  Bây giờ bạn có thể chạy: runners\\run_nail_at.bat")
    print("=" * 75 + "\n")

if __name__ == "__main__":
    reset_pipeline()
