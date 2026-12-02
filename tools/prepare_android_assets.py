#!/usr/bin/env python3
"""Prepare native Mesen libretro cores, HD Pack, and optional ROM for Android build."""

import io
import json
import os
import pathlib
import re
import shutil
import urllib.error
import urllib.parse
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


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _gh_headers(token: str, accept: str = "application/vnd.github+json") -> dict:
    headers = {
        "User-Agent": "doae-vi-android-builder",
        "Accept": accept,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _download_gh_asset(asset_api_url: str, token: str) -> bytes:
    """Download a GitHub release asset without leaking Authorization across S3 redirect."""
    opener = urllib.request.build_opener(_NoRedirectHandler())
    req = urllib.request.Request(
        asset_api_url,
        headers=_gh_headers(token, accept="application/octet-stream"),
    )
    try:
        with opener.open(req, timeout=60) as resp:
            return resp.read()
    except urllib.error.HTTPError as err:
        if err.code in (301, 302, 303, 307, 308):
            location = err.headers.get("Location")
            if not location:
                raise
            clean_req = urllib.request.Request(
                location, headers={"User-Agent": "doae-vi-android-builder"}
            )
            with urllib.request.urlopen(clean_req, timeout=60) as resp2:
                return resp2.read()
        raise


def _download_from_rom_url(rom_url: str, token: str) -> bytes:
    gh_release_re = re.match(
        r"^https?://github\.com/([^/]+)/([^/]+)/releases/download/([^/]+)/(.+)$",
        rom_url,
    )
    if gh_release_re:
        owner, repo, raw_tag, raw_file = gh_release_re.groups()
        tag = urllib.parse.unquote(raw_tag)
        wanted_name = urllib.parse.unquote(raw_file)

        release = None
        tag_api = f"https://api.github.com/repos/{owner}/{repo}/releases/tags/{urllib.parse.quote(tag, safe='')}"
        try:
            req = urllib.request.Request(tag_api, headers=_gh_headers(token))
            with urllib.request.urlopen(req, timeout=30) as resp:
                release = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            if err.code != 404:
                raise
            # Also scan all releases (covers Draft releases matching tag_name)
            list_api = f"https://api.github.com/repos/{owner}/{repo}/releases?per_page=20"
            req = urllib.request.Request(list_api, headers=_gh_headers(token))
            with urllib.request.urlopen(req, timeout=30) as resp:
                for rel in json.loads(resp.read().decode("utf-8")):
                    if rel.get("tag_name") == tag:
                        release = rel
                        break
        if not release:
            raise RuntimeError(
                f"GitHub release tag '{tag}' not found in {owner}/{repo} "
                "(for a private repo, ensure ROM_TOKEN secret has Contents:Read access)"
            )

        assets = release.get("assets", [])
        match = next(
            (a for a in assets if a.get("name") in (wanted_name, raw_file)),
            None,
        )
        if not match:
            nes_assets = [a for a in assets if a.get("name", "").lower().endswith(".nes")]
            if len(nes_assets) == 1:
                match = nes_assets[0]
        if not match:
            names = [a.get("name") for a in assets]
            raise RuntimeError(f"Asset '{wanted_name}' not found in release '{tag}'. Available: {names}")

        print(f"[DL] Fetching GitHub release asset '{match['name']}' from {owner}/{repo} ...")
        return _download_gh_asset(match["url"], token)

    if rom_url.startswith("https://api.github.com/repos/") and "/releases/assets/" in rom_url:
        print("[DL] Fetching GitHub API release asset ...")
        return _download_gh_asset(rom_url, token)

    print("[DL] Fetching ROM from direct ROM_URL ...")
    req = urllib.request.Request(rom_url, headers={"User-Agent": "doae-vi-android-builder"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def stage_optional_rom() -> None:
    dest_rom_dir = ASSETS_DIR / "rom"
    dest_rom_dir.mkdir(parents=True, exist_ok=True)
    dest_rom = dest_rom_dir / ROM_NAME

    rom_url = os.environ.get("ROM_URL", "").strip()
    token = os.environ.get("ROM_TOKEN", "").strip() or os.environ.get("GITHUB_TOKEN", "").strip()
    if rom_url:
        data = _download_from_rom_url(rom_url, token)
        if data[:4] != b"NES\x1a":
            raise ValueError("Downloaded ROM_URL file does not have valid iNES (NES\\x1a) header")
        dest_rom.write_bytes(data)
        print(f"[OK] Downloaded ROM_URL -> {dest_rom} ({len(data):,} bytes)")
        return

    local_rom = ROOT / ROM_NAME
    if local_rom.exists():
        shutil.copy2(local_rom, dest_rom)
        print(f"[OK] Copied local ROM -> {dest_rom}")
        return

    print(
        "[INFO] No .nes ROM staged (neither ROM_URL env nor local file found). "
        "APK will prompt user to pick Destiny of an Emperor (VI).nes on first launch."
    )


def main() -> None:
    download_cores()
    stage_hd_pack()
    stage_optional_rom()


if __name__ == "__main__":
    main()
