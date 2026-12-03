#!/usr/bin/env python3
"""
WeChat Chat History Exporter

Export chat history with a specific contact or group from decrypted WeChat databases.
Outputs TXT (human-readable), CSV (spreadsheet), and JSON (structured data).

Usage:
    python3 export_chat.py --name "联系人昵称或备注" --output ./output_dir
    python3 export_chat.py --name "Chris" --output ~/Downloads/chris
    python3 export_chat.py --name "工作群" --output ~/Downloads/work_group
    python3 export_chat.py --list                    # List all conversations
    python3 export_chat.py --list --top 30           # List top 30 by message count
"""

import sqlite3
import os
import sys
import json
import csv
import hashlib
import argparse
from datetime import datetime, timezone, timedelta

from message_utils import (
    decompress_content,
    display_name_for,
    is_group_username,
    split_group_content,
)

_cfg = None
DECRYPTED_DIR = None
CONTACT_DB = None

MY_WXID = None  # Auto-detected
MY_NAME = "我"
CST = timezone(timedelta(hours=8))


def _ensure_config():
    """延迟加载配置，避免 import / --help 时因缺少微信目录而退出。"""
    global _cfg, DECRYPTED_DIR, CONTACT_DB
    if _cfg is not None:
        return _cfg
    from config import load_config
    _cfg = load_config()
    DECRYPTED_DIR = _cfg["decrypted_dir"]
    CONTACT_DB = os.path.join(DECRYPTED_DIR, "contact", "contact.db")
    return _cfg

MSG_TYPES = {
    1: "文本", 3: "图片", 34: "语音", 42: "名片", 43: "视频",
    47: "表情", 48: "位置", 49: "链接/文件/小程序", 50: "语音/视频通话",
    51: "系统消息", 10000: "系统提示", 10002: "撤回消息",
}

MEDIA_TYPES = {3, 34, 43, 47}


def get_message_dbs():
    """Find all message database files."""
    _ensure_config()
    msg_dir = os.path.join(DECRYPTED_DIR, "message")
    dbs = []
    if os.path.isdir(msg_dir):
        for f in sorted(os.listdir(msg_dir)):
            if f.startswith("message_") and f.endswith(".db") and "fts" not in f:
                dbs.append(os.path.join(msg_dir, f))
    return dbs


def load_contact_map():
    """Load username -> (nick_name, remark, alias)."""
    _ensure_config()
    contact_map = {}
    if not os.path.exists(CONTACT_DB):
        return contact_map
    try:
        conn = sqlite3.connect(CONTACT_DB)
        for username, nick, remark, alias in conn.execute(
            "SELECT username, nick_name, remark, alias FROM contact"
        ):
            contact_map[username] = (nick or "", remark or "", alias or "")
        conn.close()
    except Exception:
        pass
    return contact_map


def find_contact(query, contact_map=None):
    """Search contacts by nickname, remark, alias, or username."""
    if contact_map is None:
        contact_map = load_contact_map()
    q = (query or "").lower()
    results = []
    for username, (nick, remark, alias) in contact_map.items():
        haystacks = (username, nick, remark, alias)
        if any(q in (h or "").lower() for h in haystacks):
            results.append((username, nick, remark, alias))
    # Prefer exact / prefix matches first
    results.sort(
        key=lambda r: (
            0 if q == (r[2] or "").lower() or q == (r[1] or "").lower() or q == r[0].lower()
            else 1 if (r[2] or "").lower().startswith(q) or (r[1] or "").lower().startswith(q)
            else 2,
            -(1 if r[2] else 0),
            r[1] or r[0],
        )
    )
    return results


def detect_my_wxid(contact_map=None):
    """Auto-detect current user's wxid from session / contact databases."""
    _ensure_config()
    session_db = os.path.join(DECRYPTED_DIR, "session", "session.db")
    if contact_map is None:
        contact_map = load_contact_map()

    # Prefer contact self-entry
    try:
        if os.path.exists(CONTACT_DB):
            conn = sqlite3.connect(CONTACT_DB)
            self_entry = conn.execute(
                "SELECT username FROM contact WHERE username LIKE 'wxid_%' "
                "AND local_type = 0 LIMIT 1"
            ).fetchone()
            conn.close()
            if self_entry:
                return self_entry[0]
    except Exception:
        pass

    # Fallback: account folder name / most common wxid in session Name2Id
    if os.path.exists(session_db):
        try:
            conn = sqlite3.connect(session_db)
            rows = conn.execute(
                "SELECT user_name FROM Name2Id WHERE user_name LIKE 'wxid_%'"
            ).fetchall()
            conn.close()
            counts = {}
            for (uname,) in rows:
                counts[uname] = counts.get(uname, 0) + 1
            if counts:
                return max(counts, key=counts.get)
        except Exception:
            pass

    # Last resort: wechat_base_dir folder name
    base = _cfg.get("wechat_base_dir", "")
    if base:
        folder = os.path.basename(base.rstrip("/\\"))
        if folder.startswith("wxid_"):
            return folder.split("_")[0] + "_" + folder.split("_")[1] if "_" in folder else folder
        # folder often looks like wxid_xxxx_xxxx
        if "wxid_" in folder:
            return folder.rsplit("_", 1)[0] if folder.count("_") >= 2 else folder

    return None


def list_conversations(top_n=20):
    """List all conversations with message counts."""
    conversations = {}
    for db_path in get_message_dbs():
        conn = sqlite3.connect(db_path)
        try:
            tables = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'Msg_%'"
            ).fetchall()

            for (table_name,) in tables:
                try:
                    row = conn.execute(f"""
                        SELECT COUNT(*),
                               datetime(MIN(create_time), 'unixepoch', 'localtime'),
                               datetime(MAX(create_time), 'unixepoch', 'localtime')
                        FROM [{table_name}] WHERE create_time > 0
                    """).fetchone()
                    count, earliest, latest = row
                    if count == 0:
                        continue
                    if table_name not in conversations:
                        conversations[table_name] = {
                            "count": 0, "earliest": earliest, "latest": latest
                        }
                    conversations[table_name]["count"] += count
                    if earliest and (not conversations[table_name]["earliest"]
                                    or earliest < conversations[table_name]["earliest"]):
                        conversations[table_name]["earliest"] = earliest
                    if latest and (not conversations[table_name]["latest"]
                                  or latest > conversations[table_name]["latest"]):
                        conversations[table_name]["latest"] = latest
                except Exception:
                    continue
        finally:
            conn.close()

    contact_map = load_contact_map()
    table_to_user = {}
    for username, info in contact_map.items():
        h = hashlib.md5(username.encode()).hexdigest()
        table_to_user[f"Msg_{h}"] = (username, display_name_for(username, contact_map))

    sorted_convs = sorted(conversations.items(), key=lambda x: x[1]["count"], reverse=True)

    print(f"\n{'排名':<4} {'消息数':<8} {'时间范围':<45} {'显示名':<20} {'用户名'}")
    print("-" * 120)
    for i, (table, info) in enumerate(sorted_convs[:top_n], 1):
        if table in table_to_user:
            username, display = table_to_user[table]
        else:
            username = table
            display = "(?)"
        time_range = f"{info['earliest']} ~ {info['latest']}"
        print(f"{i:<4} {info['count']:<8} {time_range:<45} {display:<20} {username}")

    print(f"\n共 {len(conversations)} 个会话")


def _render_content(msg_type, content):
    if msg_type in MEDIA_TYPES:
        return f"[{MSG_TYPES.get(msg_type, '媒体')}]"
    if msg_type != 1 and not content:
        return f"[{MSG_TYPES.get(msg_type, f'未知({msg_type})')}]"
    return content


def export_chat(contact_username, contact_display_name, output_dir, since=None, until=None):
    """Export all messages for a contact or group."""
    _ensure_config()
    table_hash = hashlib.md5(contact_username.encode()).hexdigest()
    table_name = f"Msg_{table_hash}"
    is_group = is_group_username(contact_username)

    os.makedirs(output_dir, exist_ok=True)

    contact_map = load_contact_map()

    global MY_WXID
    if not MY_WXID:
        MY_WXID = detect_my_wxid(contact_map)

    all_messages = []

    for db_path in get_message_dbs():
        conn = sqlite3.connect(db_path)
        db_name = os.path.basename(db_path)
        try:
            name2id = {}
            try:
                for rowid, uname in conn.execute("SELECT rowid, user_name FROM Name2Id"):
                    name2id[rowid] = uname
            except Exception:
                pass

            rows = conn.execute(f"""
                SELECT local_id, server_id, local_type, create_time,
                       real_sender_id, message_content, source,
                       WCDB_CT_message_content
                FROM [{table_name}]
                ORDER BY create_time ASC
            """).fetchall()

            for row in rows:
                ts = row[3] or 0
                if since is not None and ts < since:
                    continue
                if until is not None and ts > until:
                    continue

                sender_wxid = name2id.get(row[4], "")
                content = decompress_content(row[5], row[7] or 0)

                # 群聊：从正文前缀补全发送者，并去掉前缀
                content_sender = ""
                if is_group:
                    content_sender, content = split_group_content(content)
                    if not sender_wxid and content_sender:
                        sender_wxid = content_sender

                if row[2] in (10000, 10002):
                    sender = "系统"
                elif MY_WXID and sender_wxid == MY_WXID:
                    sender = MY_NAME
                elif is_group:
                    sender = display_name_for(
                        sender_wxid, contact_map, fallback=sender_wxid or "?"
                    )
                else:
                    # 1:1：对方用会话显示名，自己用「我」
                    if MY_WXID and sender_wxid and sender_wxid != MY_WXID:
                        sender = contact_display_name
                    elif sender_wxid and sender_wxid != contact_username:
                        sender = display_name_for(
                            sender_wxid, contact_map, fallback=contact_display_name
                        )
                    else:
                        sender = contact_display_name

                all_messages.append({
                    "time": datetime.fromtimestamp(ts, tz=CST).strftime(
                        "%Y-%m-%d %H:%M:%S") if ts else "",
                    "timestamp": ts,
                    "sender": sender,
                    "sender_wxid": sender_wxid,
                    "type": row[2],
                    "type_name": MSG_TYPES.get(row[2], f"未知({row[2]})"),
                    "content": content,
                    "server_id": row[1],
                    "db": db_name,
                })

            if rows:
                print(f"  {db_name}: {len(rows)} 条消息")
        except Exception:
            pass  # Table doesn't exist in this DB
        finally:
            conn.close()

    all_messages.sort(key=lambda x: x["timestamp"] or 0)

    if not all_messages:
        print(f"未找到与 {contact_display_name} 的聊天记录")
        return

    # === TXT ===
    txt_path = os.path.join(output_dir, "chat.txt")
    with open(txt_path, "w", encoding="utf-8") as f:
        kind = "群聊" if is_group else "私聊"
        f.write(f"微信聊天记录: {contact_display_name} ({contact_username}) [{kind}]\n")
        f.write(f"总消息数: {len(all_messages)}\n")
        f.write(f"时间范围: {all_messages[0]['time']} ~ {all_messages[-1]['time']}\n")
        if MY_WXID:
            f.write(f"本机账号: {MY_WXID}\n")
        f.write("=" * 60 + "\n\n")

        for m in all_messages:
            content = _render_content(m["type"], m["content"])
            f.write(f"[{m['time']}] {m['sender']}: {content}\n")

    print(f"  TXT: {txt_path}")

    # === CSV ===
    csv_path = os.path.join(output_dir, "chat.csv")
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["时间", "发送者", "发送者wxid", "类型", "内容"])
        for m in all_messages:
            content = _render_content(m["type"], m["content"])
            writer.writerow([
                m["time"], m["sender"], m.get("sender_wxid", ""),
                m["type_name"], content,
            ])

    print(f"  CSV: {csv_path}")

    # === JSON ===
    json_path = os.path.join(output_dir, "chat.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(all_messages, f, ensure_ascii=False, indent=2)

    print(f"  JSON: {json_path}")
    print(f"\n导出完成: {len(all_messages)} 条消息")


def _parse_date_arg(value, end_of_day=False):
    """Parse YYYY-MM-DD or YYYY-MM-DD HH:MM:SS into unix timestamp (CST)."""
    if not value:
        return None
    value = value.strip()
    formats = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d")
    for fmt in formats:
        try:
            dt = datetime.strptime(value, fmt)
            if fmt == "%Y-%m-%d" and end_of_day:
                dt = dt.replace(hour=23, minute=59, second=59)
            return int(dt.replace(tzinfo=CST).timestamp())
        except ValueError:
            continue
    raise argparse.ArgumentTypeError(
        f"无法解析日期: {value}（请使用 YYYY-MM-DD 或 YYYY-MM-DD HH:MM:SS）"
    )


def main():
    parser = argparse.ArgumentParser(description="微信聊天记录导出工具")
    parser.add_argument("--name", "-n", help="联系人昵称、备注或微信号（模糊搜索）")
    parser.add_argument("--username", "-u", help="联系人用户名（精确匹配，跳过搜索）")
    parser.add_argument("--output", "-o", default="./exported", help="导出目录")
    parser.add_argument("--list", "-l", action="store_true", help="列出所有会话")
    parser.add_argument("--top", type=int, default=20, help="列出前N个会话（默认20）")
    parser.add_argument("--my-wxid", help="你自己的微信ID（可选，自动检测）")
    parser.add_argument("--since", help="起始日期 YYYY-MM-DD")
    parser.add_argument("--until", help="结束日期 YYYY-MM-DD")
    args = parser.parse_args()

    global MY_WXID
    if args.my_wxid:
        MY_WXID = args.my_wxid

    if not args.list and not args.name and not args.username:
        parser.print_help()
        return

    _ensure_config()
    if not os.path.isdir(DECRYPTED_DIR):
        print(f"[ERROR] 解密目录不存在: {DECRYPTED_DIR}")
        print("请先运行: python3 decrypt_db.py")
        sys.exit(1)

    if args.list:
        list_conversations(args.top)
        return

    try:
        since = _parse_date_arg(args.since) if args.since else None
        until = _parse_date_arg(args.until, end_of_day=True) if args.until else None
    except argparse.ArgumentTypeError as e:
        print(f"[ERROR] {e}")
        sys.exit(1)

    contact_map = load_contact_map()
    if not contact_map and not args.username:
        print(f"[ERROR] 找不到联系人数据库: {CONTACT_DB}")
        print("请确认已成功解密 contact/contact.db")
        sys.exit(1)

    if args.username:
        info = contact_map.get(args.username)
        if info:
            nick, remark, alias = info
            display = remark or nick or args.username
        else:
            # 精确匹配失败时再做一次模糊
            results = find_contact(args.username, contact_map)
            if results:
                username, nick, remark, alias = results[0]
                display = remark or nick
                print(f"\n导出: {display} ({username})")
                export_chat(username, display, args.output, since=since, until=until)
                return
            display = args.username
        print(f"\n导出: {display} ({args.username})")
        export_chat(args.username, display, args.output, since=since, until=until)
        return

    results = find_contact(args.name, contact_map)

    if not results:
        print(f"未找到匹配 \"{args.name}\" 的联系人")
        return

    if len(results) == 1:
        username, nick, remark, alias = results[0]
        display = remark or nick
        print(f"\n找到联系人: {display} ({username})")
        export_chat(username, display, args.output, since=since, until=until)
    else:
        print(f"\n找到 {len(results)} 个匹配的联系人:")
        for i, (username, nick, remark, alias) in enumerate(results, 1):
            display = remark or nick
            print(
                f"  {i}. {display} (昵称: {nick}, 备注: {remark}, "
                f"微信号: {alias}, ID: {username})"
            )

        try:
            choice = input("\n请选择 [1-{}]: ".format(len(results))).strip()
            if choice.isdigit() and 1 <= int(choice) <= len(results):
                idx = int(choice) - 1
                username, nick, remark, alias = results[idx]
                display = remark or nick
                print(f"\n导出: {display} ({username})")
                export_chat(username, display, args.output, since=since, until=until)
            else:
                print("已取消")
        except (EOFError, KeyboardInterrupt):
            print("\n已取消")


if __name__ == "__main__":
    main()
