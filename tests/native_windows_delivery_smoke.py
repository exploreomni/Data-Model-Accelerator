"""Run the delivery contract against real private NTFS files with no service calls."""
import os
from pathlib import Path
import sys
import unittest

if __name__ == '__main__':
    if os.name != 'nt':
        raise SystemExit('Run on native Windows 11 x64 with a fixed local NTFS workspace.')
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_windows_delivery import WindowsDeliveryTests
    unittest.main(verbosity=2)
