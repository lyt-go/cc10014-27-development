"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import resource, withdrawal

# 撤回专用路由须先于通用资源路由注册，避免 /api/{module} 动态路径抢先匹配。
ROUTERS = [withdrawal, resource]
