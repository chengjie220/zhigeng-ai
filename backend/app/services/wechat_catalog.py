"""公众号目录：候选名单不再写死在代码里，而是由真实检索结果自增长。

- 初次运行时写入一份种子目录（此前人工核实过的账号）；
- 每次「实时联网检索」「添加前验证」「订阅成功」都会把新账号写入目录；
- 目录里的条目带来源与核实时间，前端据此展示「实时 / 已核实」。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

_DEFAULT_FILE = Path(__file__).resolve().parents[2] / "data" / "wechat_catalog.json"
CATALOG_FILE = Path(os.environ.get("WECHAT_CATALOG_FILE") or _DEFAULT_FILE)

# 首次启动的种子目录：只放已经人工核实过的号，之后目录完全靠检索与验证扩充。
SEED: tuple[tuple[str, str], ...] = (
    ("成都大学", "校园"),
    ("成都大学财务处", "校园"),
    ("成大球知道", "校园"),
    ("cdu学长科创工作室", "校园"),
    ("学信网", "升学考研"),
    ("研招网资讯", "升学考研"),
    ("四川省教育考试院", "升学考试"),
    ("四川教育发布", "教育政策"),
    ("四川人社", "考公考编"),
    ("成都发布", "就业招聘"),
    ("金牛人社", "就业招聘"),
    ("电子商务三创赛", "竞赛"),
    ("青知活动", "竞赛"),
)


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M")


def _seed_entries() -> dict[str, dict]:
    return {
        name: {"category": category, "source": "种子", "verified_at": "", "hits": 0}
        for name, category in SEED
    }


def load_catalog() -> dict[str, dict]:
    """读取目录；文件缺失或损坏时用种子目录重建。返回 {账号名: 元信息}。"""
    try:
        raw = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    accounts = raw.get("accounts") if isinstance(raw, dict) else None
    if not isinstance(accounts, dict) or not accounts:
        accounts = _seed_entries()
        save_catalog(accounts)
    return accounts


def save_catalog(accounts: dict[str, dict]) -> None:
    CATALOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    CATALOG_FILE.write_text(
        json.dumps({"accounts": accounts}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def upsert_account(
    name: str,
    *,
    category: str = "",
    source: str = "联网检索",
) -> None:
    """把检索/验证到的账号写进目录，命中次数累加，作为后续排序依据。"""
    clean = (name or "").strip()
    if not clean:
        return
    accounts = load_catalog()
    entry = accounts.get(clean) or {}
    if category:
        entry["category"] = category
    elif not entry.get("category"):
        entry["category"] = "已核实"
    entry["source"] = source
    entry["verified_at"] = _now()
    entry["hits"] = int(entry.get("hits") or 0) + 1
    accounts[clean] = entry
    save_catalog(accounts)


def touch_account(name: str) -> None:
    """已有账号被再次检索/选择时累加命中，不打乱其来源标记。"""
    clean = (name or "").strip()
    if not clean:
        return
    accounts = load_catalog()
    entry = accounts.get(clean)
    if not entry:
        return
    entry["hits"] = int(entry.get("hits") or 0) + 1
    entry.setdefault("verified_at", _now())
    accounts[clean] = entry
    save_catalog(accounts)
