"""
消息内容解码与展示辅助函数。

处理 WCDB 的 zstd 压缩字段，以及群聊消息里的 `wxid:\\n正文` 前缀。
"""
from __future__ import annotations

try:
    import zstandard as zstd
except ImportError:  # pragma: no cover - 运行时给出明确提示
    zstd = None

_ZSTD_DCTX = zstd.ZstdDecompressor() if zstd is not None else None

# WCDB_CT_message_content == 4 表示 zstd 压缩
WCDB_CT_ZSTD = 4


def decompress_content(raw, ct_flag=0) -> str:
    """将 message_content（可能是 bytes + zstd）解码为 UTF-8 字符串。"""
    if raw is None:
        return ""

    if isinstance(raw, bytes):
        if ct_flag == WCDB_CT_ZSTD:
            if _ZSTD_DCTX is None:
                return "[压缩内容: 请安装 zstandard: pip3 install zstandard]"
            try:
                return _ZSTD_DCTX.decompress(raw).decode("utf-8", errors="replace")
            except Exception:
                return "[压缩内容: 解压失败]"
        try:
            return raw.decode("utf-8", errors="replace")
        except Exception:
            return "[二进制内容]"

    return str(raw)


def is_group_username(username: str) -> bool:
    return bool(username) and (
        username.endswith("@chatroom") or username.endswith("@im.chatroom")
    )


def split_group_content(content: str):
    """群聊内容常为 `wxid_xxx:\\n正文`，拆出发送者前缀与正文。"""
    if not content or ":\n" not in content:
        return "", content or ""
    sender, text = content.split(":\n", 1)
    # 群消息前缀一般是账号 ID（wxid_ / @chatroom 成员 / 企业微信等），避免误切长文本
    if not sender or len(sender) > 80 or "\n" in sender or " " in sender:
        return "", content
    return sender, text


def display_name_for(username: str, contact_map: dict, fallback: str = "") -> str:
    """从 contact_map {username: (nick, remark, alias)} 取展示名。"""
    if not username:
        return fallback or ""
    info = contact_map.get(username)
    if not info:
        return fallback or username
    nick, remark, alias = info[0], info[1], info[2] if len(info) > 2 else ""
    return remark or nick or alias or username
