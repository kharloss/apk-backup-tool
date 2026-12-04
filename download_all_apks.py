#!/usr/bin/env python3
"""
Download APK files for installed Android packages from a connected device via ADB.

By default, this script downloads all packages (system + user apps).
Use --third-party to download only user-installed apps.
Use --system to download only system apps.
Use --honor to download only Honor stock apps (com.hihonor.* / com.huawei.* / com.honor.*).
Use --samsung to download only Samsung stock apps (com.samsung.* / com.sec.* / ...).

Examples:
  python download_all_apks.py
  python download_all_apks.py --third-party
  python download_all_apks.py --system
  python download_all_apks.py --honor
  python download_all_apks.py --honor --system
  python download_all_apks.py --samsung
  python download_all_apks.py --samsung --system
  python download_all_apks.py --output apks_backup
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path


PACKAGE_RE = re.compile(r"^package:([A-Za-z0-9._-]+)$")
PATH_RE = re.compile(r"^package:(/.+\.apk)$")

# Package prefixes used by Honor devices. Newer (post-2020) Honor models ship
# com.hihonor.* apps, while older Honor/Huawei models use com.huawei.*.
HONOR_PREFIXES = ("com.hihonor", "com.huawei", "com.honor")

# Package prefixes used by Samsung devices. Stock apps live under com.samsung.*
# and com.sec.*, Galaxy accessories under com.samsungaccessory.*, and the
# Samsung account stack under com.osp.*.
SAMSUNG_PREFIXES = ("com.samsung", "com.sec", "com.samsungaccessory", "com.osp")


def run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, text=True, capture_output=True, check=check)


def ensure_adb_available() -> None:
    try:
        run(["adb", "version"])
    except FileNotFoundError:
        print("Error: 'adb' not found in PATH. Install Android Platform Tools first.", file=sys.stderr)
        sys.exit(1)
    except subprocess.CalledProcessError as e:
        print(f"Error running adb: {e.stderr.strip() or e.stdout.strip()}", file=sys.stderr)
        sys.exit(1)


def ensure_device_connected() -> None:
    try:
        cp = run(["adb", "devices"])
    except subprocess.CalledProcessError as e:
        print(f"Error checking connected devices: {e.stderr.strip() or e.stdout.strip()}", file=sys.stderr)
        sys.exit(1)

    lines = [line.strip() for line in cp.stdout.splitlines()[1:] if line.strip()]
    online = [line for line in lines if line.endswith("\tdevice")]
    if not online:
        print("Error: No connected/authorized device found. Check USB debugging and authorization.", file=sys.stderr)
        sys.exit(1)


def list_packages(third_party_only: bool = False, system_only: bool = False) -> list[str]:
    cmd = ["adb", "shell", "pm", "list", "packages"]
    if third_party_only:
        cmd.append("-3")
    elif system_only:
        cmd.append("-s")

    try:
        cp = run(cmd)
    except subprocess.CalledProcessError as e:
        print(f"Error listing packages: {e.stderr.strip() or e.stdout.strip()}", file=sys.stderr)
        sys.exit(1)

    packages: list[str] = []
    for line in cp.stdout.splitlines():
        m = PACKAGE_RE.match(line.strip())
        if m:
            packages.append(m.group(1))

    return packages


def matches_prefixes(package_name: str, prefixes: tuple[str, ...]) -> bool:
    return any(package_name == p or package_name.startswith(p + ".") for p in prefixes)


def vendor_selection(args: argparse.Namespace) -> tuple[str, tuple[str, ...]] | None:
    """Return (vendor label, package prefixes) for a vendor filter, if any."""
    if args.honor:
        prefixes = tuple(args.honor_prefix) if args.honor_prefix else HONOR_PREFIXES
        return "Honor", prefixes
    if args.samsung:
        prefixes = tuple(args.samsung_prefix) if args.samsung_prefix else SAMSUNG_PREFIXES
        return "Samsung", prefixes
    return None


def get_apk_paths(package_name: str) -> list[str]:
    try:
        cp = run(["adb", "shell", "pm", "path", package_name])
    except subprocess.CalledProcessError:
        return []

    paths: list[str] = []
    for line in cp.stdout.splitlines():
        m = PATH_RE.match(line.strip())
        if m:
            paths.append(m.group(1))
    return paths


def unique_destination(base: Path) -> Path:
    if not base.exists():
        return base

    idx = 1
    while True:
        candidate = base.with_name(f"{base.stem}_{idx}{base.suffix}")
        if not candidate.exists():
            return candidate
        idx += 1


def pull_apk(remote_path: str, dest_path: Path) -> bool:
    try:
        cp = run(["adb", "pull", remote_path, str(dest_path)], check=False)
        if cp.returncode != 0:
            msg = cp.stderr.strip() or cp.stdout.strip()
            print(f"  Failed: {remote_path} -> {dest_path.name} ({msg})")
            return False
        return True
    except Exception as e:
        print(f"  Failed: {remote_path} -> {dest_path.name} ({e})")
        return False


def default_output_dir(args: argparse.Namespace) -> str:
    suffixes: list[str] = []
    vendor = vendor_selection(args)
    if vendor:
        suffixes.append(vendor[0].lower())
    if args.system:
        suffixes.append("system")
    elif args.third_party:
        suffixes.append("third_party")
    if not suffixes:
        return "apks_backup"
    return "apks_backup_" + "_".join(suffixes)


def describe_selection(args: argparse.Namespace) -> str:
    if args.third_party:
        scope = "user-installed apps"
    elif args.system:
        scope = "system apps"
    else:
        scope = "all apps"
    vendor = vendor_selection(args)
    if vendor:
        return f"{vendor[0]} apps only ({scope})"
    return scope


def main() -> None:
    parser = argparse.ArgumentParser(description="Download APKs from a connected Android device using ADB.")
    parser.add_argument(
        "--output",
        default=None,
        help=(
            "Output directory for downloaded APKs. Defaults to apks_backup for a full dump, "
            "apks_backup_system, apks_backup_honor, apks_backup_samsung, apks_backup_third_party, "
            "etc. depending on the mode"
        ),
    )
    scope_group = parser.add_mutually_exclusive_group()
    scope_group.add_argument(
        "--third-party",
        "-3",
        action="store_true",
        dest="third_party",
        help="Download only user-installed (non-system) app APKs",
    )
    scope_group.add_argument(
        "--system",
        "-s",
        action="store_true",
        help="Download only system app APKs",
    )
    vendor_group = parser.add_mutually_exclusive_group()
    vendor_group.add_argument(
        "--honor",
        action="store_true",
        help="Download only Honor stock apps (com.hihonor.*, com.huawei.*, com.honor.*)",
    )
    vendor_group.add_argument(
        "--samsung",
        action="store_true",
        help=(
            "Download only Samsung stock apps "
            "(com.samsung.*, com.sec.*, com.samsungaccessory.*, com.osp.*)"
        ),
    )
    parser.add_argument(
        "--honor-prefix",
        action="append",
        metavar="PREFIX",
        help=(
            "Package prefix to treat as an Honor app. Repeat to add more "
            "(default: %s)" % ", ".join(HONOR_PREFIXES)
        ),
    )
    parser.add_argument(
        "--samsung-prefix",
        action="append",
        metavar="PREFIX",
        help=(
            "Package prefix to treat as a Samsung app. Repeat to add more "
            "(default: %s)" % ", ".join(SAMSUNG_PREFIXES)
        ),
    )
    args = parser.parse_args()

    if args.honor_prefix and not args.honor:
        parser.error("--honor-prefix requires --honor")
    if args.samsung_prefix and not args.samsung:
        parser.error("--samsung-prefix requires --samsung")

    vendor = vendor_selection(args)
    out_dir = Path(args.output) if args.output else Path(default_output_dir(args))

    ensure_adb_available()
    ensure_device_connected()

    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Mode: {describe_selection(args)}")

    packages = list_packages(third_party_only=args.third_party, system_only=args.system)
    if vendor:
        packages = [pkg for pkg in packages if matches_prefixes(pkg, vendor[1])]

    if not packages:
        print(f"No {vendor[0]} packages found on this device." if vendor else "No packages found.")
        return

    print(f"Found {len(packages)} packages. Starting download...")

    total_ok = 0
    total_failed = 0

    for i, pkg in enumerate(packages, start=1):
        apk_paths = get_apk_paths(pkg)
        if not apk_paths:
            total_failed += 1
            print(f"[{i}/{len(packages)}] {pkg}: no APK path found")
            continue

        print(f"[{i}/{len(packages)}] {pkg}: {len(apk_paths)} file(s)")

        for remote_apk in apk_paths:
            remote_name = Path(remote_apk).name
            if remote_name.lower().endswith(".apk"):
                stem = remote_name[:-4]
            else:
                stem = remote_name

            local_name = f"{pkg}__{stem}.apk"
            local_path = unique_destination(out_dir / local_name)

            if pull_apk(remote_apk, local_path):
                total_ok += 1
            else:
                total_failed += 1

    print("\nDone.")
    print(f"Downloaded: {total_ok}")
    print(f"Failed:     {total_failed}")
    print(f"Output dir: {out_dir.resolve()}")


if __name__ == "__main__":
    main()
