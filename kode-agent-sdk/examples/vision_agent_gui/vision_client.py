import time
from typing import Any, Dict, Optional, List
from urllib.parse import urljoin

import requests

from config import CONFIG

class VisionBridgeError(RuntimeError):
    pass

class VisionBridgeClient:
    def __init__(
        self,
        base_url: Optional[str] = None,
        token: Optional[str] = None,
        verify_ssl: Optional[bool] = None,
        timeout_sec: Optional[int] = None,
    ):
        self.base_url = (base_url or CONFIG.vision_bridge_base_url).rstrip("/")
        self.token = token if token is not None else CONFIG.vision_bridge_token
        self.verify_ssl = CONFIG.verify_ssl if verify_ssl is None else verify_ssl
        self.timeout_sec = CONFIG.request_timeout_sec if timeout_sec is None else timeout_sec

        self.session = requests.Session()

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Accept": "application/json",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _url(self, path_or_url: str) -> str:
        if path_or_url.startswith("http://") or path_or_url.startswith("https://"):
            return path_or_url
        if not path_or_url.startswith("/"):
            path_or_url = "/" + path_or_url
        return self.base_url + path_or_url

    def request(self, method: str, path_or_url: str, **kwargs) -> Any:
        url = self._url(path_or_url)
        kwargs.setdefault("timeout", self.timeout_sec)
        kwargs.setdefault("verify", self.verify_ssl)
        kwargs.setdefault("headers", self._headers())

        try:
            resp = self.session.request(method, url, **kwargs)
            resp.raise_for_status()
        except requests.RequestException as e:
            raise VisionBridgeError(f"请求桥梁失败: {method} {url} -> {e}") from e

        content_type = resp.headers.get("Content-Type", "")
        if "application/json" in content_type.lower():
            try:
                return resp.json()
            except Exception as e:
                raise VisionBridgeError(f"JSON 解析失败: {url} -> {e}") from e

        return resp.content

    def get_bytes(self, path_or_url: str) -> bytes:
        data = self.request("GET", path_or_url)
        if isinstance(data, (bytes, bytearray)):
            return bytes(data)
        raise VisionBridgeError("响应不是二进制数据")

    def health(self) -> Dict[str, Any]:
        return self.request("GET", "/health")

    def latest(self) -> Dict[str, Any]:
        return self.request("GET", "/latest")

    def runs(self) -> Dict[str, Any]:
        return self.request("GET", "/runs")

    def run_current(self, run_id: str) -> Dict[str, Any]:
        return self.request("GET", f"/run/{run_id}/current")

    def run_bundle(self, run_id: str) -> Dict[str, Any]:
        return self.request("GET", f"/run/{run_id}/bundle")

    def run_summary(self, run_id: str) -> Dict[str, Any]:
        return self.request("GET", f"/run/{run_id}/summary")

    def run_report_md(self, run_id: str) -> Dict[str, Any]:
        return self.request("GET", f"/run/{run_id}/report_md")

    def run_charts(self, run_id: str) -> Dict[str, Any]:
        return self.request("GET", f"/run/{run_id}/charts")

    def run_files(self, run_id: str) -> Dict[str, Any]:
        return self.request("GET", f"/run/{run_id}/files")

    def download_file(self, path_or_url: str) -> bytes:
        return self.get_bytes(path_or_url)

    def download_chart_bytes(self, chart_item: Dict[str, Any]) -> bytes:
        url = chart_item.get("file_url") or chart_item.get("url")
        if not url:
            rel = chart_item.get("rel_path")
            run_id = chart_item.get("run_id")
            if rel and run_id:
                url = f"/run/{run_id}/file?rel_path={rel}"
        if not url:
            raise VisionBridgeError("chart_item 中没有可下载地址")
        return self.get_bytes(url)

    def ask(self, question: str, run_id: Optional[str] = None, top_n: int = 20) -> Dict[str, Any]:
        payload = {
            "question": question,
            "run_id": run_id,
            "top_n": top_n,
        }
        return self.request("POST", "/ask", json=payload)

    def wait_until_ready(self, timeout_sec: int = 60, interval_sec: int = 2) -> bool:
        deadline = time.time() + timeout_sec
        last_error = None

        while time.time() < deadline:
            try:
                info = self.health()
                if info.get("ok"):
                    return True
            except Exception as e:
                last_error = e
            time.sleep(interval_sec)

        if last_error:
            raise VisionBridgeError(f"等待桥梁超时: {last_error}")
        raise VisionBridgeError("等待桥梁超时")

def make_client() -> VisionBridgeClient:
    return VisionBridgeClient()