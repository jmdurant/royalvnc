#!/usr/bin/env python3
"""Check the actual signed app metadata before uploading an archive or IPA."""
from pathlib import Path
import plistlib
import sys
from zipfile import ZipFile

root = Path(__file__).resolve().parent.parent
source = plistlib.loads((root / 'iOSApp/Info.plist').read_bytes())
if len(sys.argv) != 2:
    raise SystemExit('Usage: python3 scripts/check-ios-release.py FILE.xcarchive|FILE.ipa')
path = Path(sys.argv[1])
if path.suffix == '.ipa':
    with ZipFile(path) as ipa:
        entry, = [name for name in ipa.namelist() if name.startswith('Payload/')
                  and name.endswith('.app/Info.plist') and name.count('/') == 2]
        info = plistlib.loads(ipa.read(entry))
else:
    entry, = (path / 'Products/Applications').glob('*.app/Info.plist')
    info = plistlib.loads(entry.read_bytes())

expected = {key: source[key] for key in ('CFBundleVersion', 'CFBundleShortVersionString',
            'NSBonjourServices', 'NSLocalNetworkUsageDescription', 'ITSAppUsesNonExemptEncryption')}
expected.update(CFBundleDisplayName='DesktopOnDemand', CFBundleIdentifier='com.doctordurant.desktopondemand')
for key, value in expected.items():
    if info.get(key) != value:
        raise SystemExit(f'{key} expected {value!r}, found {info.get(key)!r}')
unexpected = [key for key in info if key.endswith('UsageDescription') and key not in expected]
if unexpected:
    raise SystemExit(f'Unexpected permissions: {unexpected}')
print(f"Verified {info['CFBundleDisplayName']} {info['CFBundleShortVersionString']} ({info['CFBundleVersion']}), local network only")
