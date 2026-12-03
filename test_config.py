#!/usr/bin/env python3
"""config 自动检测相关单元测试。"""
import os
import tempfile
import unittest
from unittest import mock

import config


class TestMacOSDetect(unittest.TestCase):
    def test_collects_sandbox_db_storage(self):
        with tempfile.TemporaryDirectory() as tmp:
            account = os.path.join(
                tmp,
                "Library",
                "Containers",
                "com.tencent.xinWeChat",
                "Data",
                "Documents",
                "xwechat_files",
                "wxid_demo_abcd",
                "db_storage",
            )
            msg = os.path.join(account, "message")
            os.makedirs(msg)
            # touch so mtime exists
            open(os.path.join(msg, "message_0.db"), "wb").close()

            with mock.patch.object(config, "_SYSTEM", "darwin"), mock.patch.object(
                config, "_home_dirs", return_value=[tmp]
            ), mock.patch.object(config, "_choose_candidate", side_effect=lambda c: c[0] if c else None):
                found = config._auto_detect_db_dir_macos()
            self.assertEqual(found, account)


class TestPathHelpers(unittest.TestCase):
    def test_sort_by_activity(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = os.path.join(tmp, "a", "db_storage")
            b = os.path.join(tmp, "b", "db_storage")
            os.makedirs(os.path.join(a, "message"))
            os.makedirs(os.path.join(b, "message"))
            # make b newer
            newer = os.path.join(b, "message", "x")
            open(newer, "wb").close()
            os.utime(os.path.join(b, "message"), (9999999999, 9999999999))
            sorted_c = config._sort_candidates_by_activity([a, b])
            self.assertEqual(sorted_c[0], b)


if __name__ == "__main__":
    unittest.main()
