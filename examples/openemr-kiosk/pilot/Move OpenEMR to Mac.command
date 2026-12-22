#!/bin/bash
# Open only when the separate employee controller has been prepared and is idle.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
unset PYTHONPATH PYTHONHOME
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
python=/Library/Developer/CommandLineTools/usr/bin/python3
if [[ ! -x "$python" ]]; then
    echo "Install the Command Line Tools used by the workspace agents first."
    exit 1
fi
# Match the installed clinic agent's MariaDB client even for a versioned keg.
client_dir=$("$python" -IB - <<'PY'
from pathlib import Path
import plistlib, shutil
folder=Path.home()/"Library/LaunchAgents"
job=plistlib.loads((folder/"com.desktopondemand.openemr.clinic.plist").read_bytes())
client=shutil.which("mariadb",path=job["EnvironmentVariables"]["PATH"])
if not client or not Path(client).is_absolute():
    raise SystemExit("Check the installed clinic agent's MariaDB path.")
print(Path(client).parent)
PY
)
export PATH="$client_dir:$PATH"
if [[ $# == 1 && $1 == --check ]]; then
    exec "$python" -Bu -m pilot.controller_move preflight
elif [[ $# != 0 ]]; then
    echo "Use --check to verify the staged copy without switching."
    exit 2
fi
"$python" -B - <<'PY'
from pilot import controller_move as move
site, target=move.pair()
if move.BINDING.exists() or (move.BASE/"database.tar").exists():
    raise SystemExit("An earlier transfer exists. Check the active controller before continuing.")
print("Move the OpenEMR pilot from",site.controller,"to",target.controller,"on this Mac.")
print("Only this Mac will be able to open the following addresses after the switch.")
for name in site.plan()["dns"]:
    print("  ",name)
PY
echo "Finish all sessions first. Leave this window open through the checks."
echo "Press Return when ready for the Mac administrator prompt, or close now to cancel."
read -r
"$python" -Bu -m pilot.controller_move move
echo "The controller has moved. Checking recovery, employee routes and Google."
echo "If a check fails, keep the original controller stopped and use the transfer guide."
"$python" -Bu -m pilot.controller_move recovery
"$python" -Bu pilot/check-employee-routes --installed
"$python" -Bu -m pilot.controller_move google
echo "Signed-out checks passed. Open the usual bookmark for the employee sign-in test."
