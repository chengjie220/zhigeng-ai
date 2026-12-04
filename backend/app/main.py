"""FastAPI 应用入口。

启动：uvicorn app.main:app --reload --port 8000
生产（单端口托管前端静态文件）：python run.py
"""
from contextlib import asynccontextmanager
from pathlib import Path
import os
import threading
import time

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.api import (
    calendar_router,
    notices_router,
    qa_router,
    sources_router,
    system_router,
)
from app.config import get_settings
from app.database import init_db

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def _sync_loop(delay: float = 0) -> None:
    """后台定时同步：启动后立即采集一轮，之后按 sync_interval_hours 周期执行。"""
    from app.database import SessionLocal
    from app.services.sync import sync_all

    # 部署环境要求端口在 60s 内可用：先让服务空转一会儿，别和健康检查抢 CPU/网络
    if delay > 0:
        time.sleep(delay)
    interval = get_settings().sync_interval_hours * 3600
    while True:
        try:
            db = SessionLocal()
            try:
                sync_all(db)
            finally:
                db.close()
        except Exception as exc:  # noqa: BLE001 —— 同步失败不退出服务
            print(f"[auto-sync] failed: {exc}")
        if interval <= 0:
            return
        time.sleep(interval)


def _notice_count() -> int:
    """当前库里的通知条数；查不到就当作 0，交给同步去补。"""
    from sqlalchemy import func, select

    from app.database import SessionLocal
    from app.models import Notice

    db = SessionLocal()
    try:
        return db.execute(select(func.count(Notice.id))).scalar_one()
    except Exception:  # noqa: BLE001 —— 统计失败不该影响启动
        return 0
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_: FastAPI):
    # 建表/补列失败也不该让整个服务起不来：先把端口占住，接口再报错才可诊断
    try:
        init_db()
    except Exception as exc:  # noqa: BLE001
        print(f"[startup] init_db failed: {exc}")

    # 容器重建后库可能是空的：先用随包快照补回来，用户打开就有内容
    try:
        from app.database import SessionLocal
        from app.services.snapshot import restore_if_empty

        db = SessionLocal()
        try:
            restore_if_empty(db)
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001 —— 恢复失败就退回「等采集」
        print(f"[startup] snapshot restore failed: {exc}")

    if get_settings().sync_interval_hours > 0:
        # 库是空的（容器重建、数据库文件没带过来）就立刻采集，
        # 否则用户打开页面会看到「一条都没有」，要等半分钟才慢慢有内容。
        delay = 2 if _notice_count() == 0 else 20
        threading.Thread(target=_sync_loop, args=(delay,), daemon=True, name="zhigeng-sync").start()
    yield


app = FastAPI(title="知更 AI · 校园机会雷达 API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(notices_router, prefix="/api/v1", tags=["notices"])
app.include_router(sources_router, prefix="/api/v1", tags=["sources"])
app.include_router(system_router, prefix="/api/v1", tags=["system"])
app.include_router(qa_router, prefix="/api/v1", tags=["qa"])
app.include_router(calendar_router, prefix="/api/v1", tags=["calendar"])


@app.get("/{full_path:path}")
def spa_fallback(full_path: str):
    """托管前端静态文件；未命中的路径回退 index.html（Vue Router history 模式）。"""
    if full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="not found")
    if full_path:
        candidate = STATIC_DIR / full_path
        if candidate.is_file():
            return FileResponse(candidate, headers={"Cache-Control": "no-cache"})
    index = STATIC_DIR / "index.html"
    if index.is_file():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    raise HTTPException(status_code=404, detail="frontend not built")
