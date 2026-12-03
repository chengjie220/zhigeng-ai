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
    push_router,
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


def _wechat_monitor_loop() -> None:
    """公众号新推文复查：默认每 5 分钟一轮，WECHAT_MONITOR_MINUTES 可配置。"""
    from app.database import SessionLocal
    from app.services.monitor import check_accounts

    time.sleep(35)  # 先让端口和健康检查就绪
    try:
        minutes = max(0, int(os.getenv("WECHAT_MONITOR_MINUTES", "5")))
    except ValueError:
        minutes = 5
    if minutes == 0:
        return
    while True:
        db = SessionLocal()
        try:
            result = check_accounts(db)
            if result["new"]:
                print(f"[wechat-monitor] new posts: {result['new']}")
        except Exception as exc:  # noqa: BLE001 —— 监测失败不退出服务
            print(f"[wechat-monitor] failed: {exc}")
        finally:
            db.close()
        time.sleep(minutes * 60)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # 建表/补列失败也不该让整个服务起不来：先把端口占住，接口再报错才可诊断
    try:
        init_db()
    except Exception as exc:  # noqa: BLE001
        print(f"[startup] init_db failed: {exc}")
    if get_settings().sync_interval_hours > 0:
        threading.Thread(target=_sync_loop, args=(20,), daemon=True, name="zhigeng-sync").start()
    threading.Thread(target=_wechat_monitor_loop, daemon=True, name="zhigeng-wechat").start()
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
app.include_router(push_router, prefix="/api/v1", tags=["push"])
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
