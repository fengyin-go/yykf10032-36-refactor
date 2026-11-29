"""业务路由汇总：固定路径辅助接口先注册，再挂通用资源路由。

``/api/{module}`` 会吞掉后面的固定路径，所以动作回执和数据流接口必须排在前面。
"""
from __future__ import annotations

from app.routers import auxiliary, resource

ROUTERS = [auxiliary, resource]
