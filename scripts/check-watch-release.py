"""Check the standalone Watch navigation in an unstripped watchOS device build."""
from pathlib import Path
import plistlib
import subprocess
import sys

if len(sys.argv) != 2:
    raise SystemExit("Usage: python3 scripts/check-watch-release.py PATH/TO/RoyalVNC.app")
app = Path(sys.argv[1])
info = plistlib.loads((app / "Info.plist").read_bytes())
if info.get("DTPlatformName") != "watchos" or not info.get("WKWatchOnly"):
    raise SystemExit("Expected a standalone watchOS device build")
binary = app / info["CFBundleExecutable"]
for arch in subprocess.check_output(["lipo", "-archs", binary], text=True).split():
    symbols = subprocess.check_output(["nm", "-arch", arch, binary])
    names = subprocess.check_output(["xcrun", "swift-demangle"], input=symbols).decode()
    # SwiftUI's body type records the destinations actually compiled into the
    # home screen. Checking linked SDK symbols alone misses simulator-only UI.
    home = "\n".join(line for line in names.splitlines() if "RoyalVNC.ConnectView.body.getter" in line)
    for destination in ("CreateConnectionView", "SettingsView", "DiscoveredServer", "SessionView"):
        if destination not in home:
            raise SystemExit(f"{arch}: missing {destination} in Watch home screen")
    print(f"{arch}: standalone Watch connection UI verified")
