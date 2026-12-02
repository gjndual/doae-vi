#!/usr/bin/env python3
"""Prepare native Mesen libretro cores, HD Pack, and optional ROM for Android build."""

import base64
import io
import os
import pathlib
import shutil
import urllib.request
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
ANDROID_MAIN = ROOT / "android" / "app" / "src" / "main"
JNILIBS_DIR = ANDROID_MAIN / "jniLibs"
ASSETS_DIR = ANDROID_MAIN / "assets"

ROM_NAME = "Destiny of an Emperor (VI).nes"
HD_PACK_NAME = "Destiny of an Emperor (VI)"

CORE_URLS = {
    "arm64-v8a": "https://buildbot.libretro.com/nightly/android/latest/arm64-v8a/mesen_libretro_android.so.zip",
    "armeabi-v7a": "https://buildbot.libretro.com/nightly/android/latest/armeabi-v7a/mesen_libretro_android.so.zip",
}


def download_cores() -> None:
    for abi, url in CORE_URLS.items():
        abi_dir = JNILIBS_DIR / abi
        abi_dir.mkdir(parents=True, exist_ok=True)
        out_so = abi_dir / "libmesen_libretro_android.so"
        if out_so.exists() and out_so.stat().st_size > 100_000:
            print(f"[OK] Cached core: {out_so}")
            continue

        print(f"[DL] Fetching {url} ...")
        req = urllib.request.Request(url, headers={"User-Agent": "doae-vi-android-builder"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            zip_bytes = resp.read()

        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            so_names = [n for n in zf.namelist() if n.endswith(".so")]
            if not so_names:
                raise RuntimeError(f"No .so found inside {url}: {zf.namelist()}")
            out_so.write_bytes(zf.read(so_names[0]))
        print(f"[OK] Saved {out_so} ({out_so.stat().st_size:,} bytes)")


def stage_hd_pack() -> None:
    src_hd = ROOT / "hdpack" / HD_PACK_NAME
    if not (src_hd / "hires.txt").exists():
        raise FileNotFoundError(f"Missing HD Pack at {src_hd}")

    dest_hd = ASSETS_DIR / "HdPacks" / HD_PACK_NAME
    if dest_hd.exists():
        shutil.rmtree(dest_hd)
    dest_hd.mkdir(parents=True, exist_ok=True)

    count = 0
    for item in src_hd.iterdir():
        if item.is_file() and item.suffix.lower() in {".txt", ".png"}:
            shutil.copy2(item, dest_hd / item.name)
            count += 1
    print(f"[OK] Staged {count} HD Pack files into {dest_hd}")


def stage_optional_rom() -> None:
    dest_rom_dir = ASSETS_DIR / "rom"
    dest_rom_dir.mkdir(parents=True, exist_ok=True)
    dest_rom = dest_rom_dir / ROM_NAME

    rom_b64 = os.environ.get("ROM_BASE64", "").strip()
    if rom_b64:
        data = base64.b64decode(rom_b64)
        if data[:4] != b"NES\x1a":
            raise ValueError("ROM_BASE64 secret does not decode to a valid iNES (.nes) file")
        dest_rom.write_bytes(data)
        print(f"[OK] Decoded ROM_BASE64 -> {dest_rom} ({len(data):,} bytes)")
        return

    local_rom = ROOT / ROM_NAME
    if local_rom.exists():
        shutil.copy2(local_rom, dest_rom)
        print(f"[OK] Copied local ROM -> {dest_rom}")
        return

    print(
        "[INFO] No .nes ROM staged (neither ROM_BASE64 env nor local file found). "
        "APK will prompt user to pick Destiny of an Emperor (VI).nes on first launch."
    )


def main() -> None:
    download_cores()
    stage_hd_pack()
    stage_optional_rom()


if __name__ == "__main__":
    main()
