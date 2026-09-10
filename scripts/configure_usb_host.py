"""Plan/apply/restore the scoped Raspberry Pi 3 USB host workaround."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from provisioning.usb_host import main

if __name__ == "__main__":
    raise SystemExit(main())
