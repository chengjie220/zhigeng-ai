"""把当前数据库导出成快照，随代码一起发布。

云端容器重建时 SQLite 文件不会保留（`*.db` 不在版本库），
有了这份快照，启动瞬间就能把上次的数据放回去，不必等采集。
"""
import json
import sqlite3
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
DB = BACKEND / "zhigeng.db"
OUT = BACKEND / "data" / "snapshot.json"

SOURCE_FIELDS = ["name", "url", "parser_key", "content_types", "enabled", "is_custom"]
NOTICE_FIELDS = [
    "title",
    "original_url",
    "published_at",
    "body_text",
    "content_hash",
    "category",
    "summary",
    "deadline_date",
    "deadline_time",
    "audience_json",
    "requirements_json",
    "application_method",
    "evidence_json",
    "attachments_json",
    "extra_json",
    "ai_status",
]


def main() -> None:
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row

    sources = []
    id_map = {}
    for row in conn.execute("select * from sources order by id"):
        item = {k: row[k] for k in SOURCE_FIELDS}
        item["_old_id"] = row["id"]
        sources.append(item)
        id_map[row["id"]] = row["url"]

    notices = []
    for row in conn.execute("select * from notices order by id"):
        url = id_map.get(row["source_id"])
        if not url:
            continue
        item = {k: row[k] for k in NOTICE_FIELDS}
        item["source_url"] = url
        notices.append(item)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    payload = {"sources": sources, "notices": notices}
    OUT.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    size = OUT.stat().st_size
    print(f"已导出 {len(sources)} 个来源、{len(notices)} 条通知 → {OUT}（{size / 1024:.0f} KB）")


if __name__ == "__main__":
    main()
