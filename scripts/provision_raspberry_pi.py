#!/usr/bin/env python3
"""Entry point for inspectable Raspberry Pi appliance provisioning."""

import sys
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from provisioning.raspberry_pi import main


if __name__ == "__main__":
    raise SystemExit(main())
