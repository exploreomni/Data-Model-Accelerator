"""Narrow capability check for synthetic symlink fixtures."""
import sys
import unittest


LINK_REASON = 'Windows symlink creation unavailable (WinError 1314)'


def create_test_link(link, target):
    try:
        link.symlink_to(target)
    except OSError as error:
        if sys.platform == 'win32' and getattr(error, 'winerror', None) == 1314:
            raise unittest.SkipTest(LINK_REASON) from None
        raise
