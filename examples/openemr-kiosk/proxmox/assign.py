#!/usr/bin/env python3
"""Compatibility entry point for existing Proxmox assignment commands."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from broker.assign import main

    main()
