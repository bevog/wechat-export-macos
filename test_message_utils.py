#!/usr/bin/env python3
"""message_utils 单元测试（不依赖本机微信数据）。"""
import unittest

import zstandard as zstd

from message_utils import (
    decompress_content,
    display_name_for,
    is_group_username,
    split_group_content,
)


class TestDecompressContent(unittest.TestCase):
    def test_plain_str(self):
        self.assertEqual(decompress_content("hello", 0), "hello")

    def test_plain_bytes(self):
        self.assertEqual(decompress_content("你好".encode("utf-8"), 0), "你好")

    def test_zstd_bytes(self):
        raw = zstd.ZstdCompressor().compress("压缩消息".encode("utf-8"))
        self.assertEqual(decompress_content(raw, 4), "压缩消息")

    def test_none(self):
        self.assertEqual(decompress_content(None, 0), "")


class TestGroupHelpers(unittest.TestCase):
    def test_is_group(self):
        self.assertTrue(is_group_username("12345@chatroom"))
        self.assertFalse(is_group_username("wxid_abc"))

    def test_split_group_content(self):
        sender, text = split_group_content("wxid_abc:\n今晚吃饭吗")
        self.assertEqual(sender, "wxid_abc")
        self.assertEqual(text, "今晚吃饭吗")

    def test_split_rejects_spaces(self):
        sender, text = split_group_content("hello world:\n正文")
        self.assertEqual(sender, "")
        self.assertEqual(text, "hello world:\n正文")

    def test_display_name(self):
        cmap = {"wxid_a": ("小明", "老板", "")}
        self.assertEqual(display_name_for("wxid_a", cmap), "老板")
        self.assertEqual(display_name_for("missing", cmap, fallback="?"), "?")


if __name__ == "__main__":
    unittest.main()
