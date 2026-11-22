import os
from dataclasses import dataclass

@dataclass
class AppConfig:
    # 视觉桥梁服务地址
    # 你当前截图里的地址是：
    #   http://192.168.10.180:8765
    # 如果后面改成 HTTPS，就改成你的 https 地址
    vision_bridge_base_url: str = os.getenv(
        "VISION_BRIDGE_BASE_URL",
        "http://192.168.10.180:8765",
    ).rstrip("/")

    # 如果桥梁服务有鉴权，可放 token
    vision_bridge_token: str = os.getenv("VISION_BRIDGE_TOKEN", "")

    # HTTPS 是否校验证书
    # 如果你后面切到 HTTPS 且是自签名证书，开发期可设为 false
    verify_ssl: bool = os.getenv("VISION_VERIFY_SSL", "true").lower() in {"1", "true", "yes", "y"}

    # 请求超时
    request_timeout_sec: int = int(os.getenv("VISION_REQUEST_TIMEOUT_SEC", "20"))

    # 自动轮询间隔
    refresh_interval_sec: int = int(os.getenv("VISION_REFRESH_INTERVAL_SEC", "5"))

    # 启动时是否自动加载最新 run
    auto_load_latest: bool = os.getenv("VISION_AUTO_LOAD_LATEST", "true").lower() in {"1", "true", "yes", "y"}

CONFIG = AppConfig()