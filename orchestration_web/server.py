"""Local HTTP entry point for the orchestration notebook's inference UI."""

import argparse
import gc
import json
import logging
import re
from http import HTTPStatus
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from threading import Lock, Thread
from time import perf_counter
from urllib.parse import urlsplit

from .eureka import EurekaClient, EurekaError


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CATALOG = ROOT / "orchestration_tools.json"
MAX_BODY_BYTES = 64 * 1024
ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/compare.js": ("compare.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
    "/examples.json": ("examples.json", "application/json"),
}
EVENTS_ROUTE = re.compile(r"/api/eureka/runs/([A-Za-z0-9_-]{32})/events")
STOP_ROUTE = re.compile(r"/api/eureka/runs/([A-Za-z0-9_-]{32})/stop")


class ModelNotReady(RuntimeError):
    pass


class ModelService:
    def __init__(self, model_dir, heads_path, device):
        self.model_dir = model_dir
        self.heads_path = heads_path
        self.device = device
        self.model = None
        self.state = "unloaded"
        self.phase = "等待加载"
        self.error = None
        self.loaded_ms = None
        self.started = None
        self.status_lock = Lock()
        self.inference_lock = Lock()

    def update_phase(self, phase):
        with self.status_lock:
            self.phase = phase

    def start_load(self):
        with self.status_lock:
            if self.state not in ("unloaded", "error"):
                return False
            self.state = "loading"
            self.phase = "初始化推理环境"
            self.error = None
            self.loaded_ms = None
            self.started = perf_counter()
        Thread(target=self.load, daemon=True).start()
        return True

    def load(self):
        try:
            from .model import OrchestrationModel

            model = OrchestrationModel(
                self.model_dir, self.heads_path, CATALOG, self.device, self.update_phase
            )
        except Exception as exc:
            logging.exception("Model load failed")
            with self.status_lock:
                self.error = str(exc) or "模型加载失败，详细信息见本地服务终端。"
                self.loaded_ms = (perf_counter() - self.started) * 1000
                self.state = "error"
            return

        with self.status_lock:
            device = str(model.device)
            self.model = model
            del model
            self.loaded_ms = (perf_counter() - self.started) * 1000
            elapsed_seconds = self.loaded_ms / 1000
            self.state = "ready"
        logging.info("Model ready on %s after %.2f s", device, elapsed_seconds)

    def start_unload(self):
        with self.status_lock:
            if self.state != "ready":
                return False
            self.state = "unloading"
            self.phase = "等待推理完成并清理内存"
        Thread(target=self.unload, daemon=True).start()
        return True

    def unload(self):
        with self.inference_lock:
            with self.status_lock:
                device_type = self.model.device.type
                self.model = None
            gc.collect()
            try:
                if device_type == "mps":
                    import torch

                    torch.mps.synchronize()
                    torch.mps.empty_cache()
            except Exception:
                logging.exception("Could not clear the model device cache")
                with self.status_lock:
                    self.error = "模型已卸载，设备缓存清理遇到错误。详细信息见本地服务终端。"

            with self.status_lock:
                self.state = "unloaded"
                self.phase = "模型已卸载"
        logging.info("Model unloaded")

    def status(self):
        with self.status_lock:
            load_ms = self.loaded_ms
            if self.state == "loading":
                load_ms = (perf_counter() - self.started) * 1000
            return {
                "state": self.state,
                "phase": self.phase,
                "load_ms": load_ms,
                "device": str(self.model.device) if self.model else None,
                "tool_ids": self.model.tool_ids if self.model else [],
                "error": self.error,
            }

    def predict(self, query, history):
        with self.inference_lock:
            with self.status_lock:
                if self.state != "ready":
                    raise ModelNotReady("模型尚未就绪。")
            return self.model.predict(query, history)


class RequestHandler(BaseHTTPRequestHandler):
    @property
    def service(self):
        return self.server.model_service

    def parse_request(self):
        if not super().parse_request():
            return False
        if self.server.direct_host and (
            self.headers.get("Host") != self.server.direct_host
            or not any(IPv4Address(self.client_address[0]) in network for network in self.server.allowed_clients)
        ):
            self.close_connection = True
            self.send_json(HTTPStatus.FORBIDDEN, {"error": "此客户端没有工作台内网访问权限。"})
            return False
        return True

    def send_content(self, status, content, content_type):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_content(status, data, "application/json")

    def send_eureka_error(self, error):
        self.send_json(error.status, {"error": str(error), "current_status": error.current_status})

    def send_eureka_events(self, token):
        if self.server.eureka is None:
            self.send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "当前服务尚未配置 Eureka。"})
            return
        try:
            upstream = self.server.eureka.events(token, self.headers.get("Last-Event-ID"))
        except EurekaError as error:
            self.send_eureka_error(error)
            return
        try:
            with upstream:
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-transform")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("Connection", "close")
                self.end_headers()
                for line in upstream:
                    self.wfile.write(line)
                    self.wfile.flush()
        except (OSError, HTTPException):
            # A browser can close the stream after receiving a terminal event.
            pass

    def do_GET(self):
        path = urlsplit(self.path).path
        events = EVENTS_ROUTE.fullmatch(path)
        if path == "/api/status":
            status = self.service.status()
            status["compare_available"] = self.server.eureka is not None
            self.send_json(HTTPStatus.OK, status)
        elif events:
            self.send_eureka_events(events[1])
        elif path in ASSETS:
            filename, mime_type = ASSETS[path]
            self.send_content(HTTPStatus.OK, (HERE / "static" / filename).read_bytes(), mime_type)
        else:
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "页面不存在。"})

    def do_POST(self):
        path = urlsplit(self.path).path
        stop = STOP_ROUTE.fullmatch(path)
        if path not in ("/api/predict", "/api/model/load", "/api/model/unload", "/api/eureka/runs") and not stop:
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "接口不存在。"})
            return
        if self.headers.get_content_type() != "application/json":
            self.send_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "请求格式应为 JSON。"})
            return
        if path in ("/api/model/load", "/api/model/unload"):
            action = self.service.start_load if path == "/api/model/load" else self.service.start_unload
            if action():
                self.send_json(HTTPStatus.ACCEPTED, self.service.status())
            else:
                self.send_json(HTTPStatus.CONFLICT, {"error": "模型状态已变化，请根据当前状态操作。"})
            return
        if (stop or path == "/api/eureka/runs") and self.server.eureka is None:
            self.send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "当前服务尚未配置 Eureka。"})
            return
        if stop:
            try:
                self.send_json(HTTPStatus.OK, self.server.eureka.stop(stop[1]))
            except EurekaError as error:
                self.send_eureka_error(error)
            return
        if path == "/api/predict" and self.service.status()["state"] != "ready":
            self.send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "模型尚未就绪。"})
            return

        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if not 0 < size <= MAX_BODY_BYTES:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "请求为空或超过 64 KB。"})
            return

        try:
            payload = json.loads(self.rfile.read(size))
        except (UnicodeError, ValueError):
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "无法读取请求 JSON。"})
            return
        query = payload.get("query") if isinstance(payload, dict) else None
        if not isinstance(query, str) or not query.strip():
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "请输入需求。"})
            return
        if path == "/api/eureka/runs":
            try:
                self.send_json(HTTPStatus.CREATED, self.server.eureka.start(query.strip()))
            except EurekaError as error:
                self.send_eureka_error(error)
            return
        history = payload.get("history", [])
        if not isinstance(history, list) or not all(isinstance(tool, str) for tool in history):
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "历史必须是工具 ID 列表。"})
            return

        try:
            result = self.service.predict(query.strip(), history)
        except ModelNotReady as exc:
            self.send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(exc)})
            return
        except ValueError as exc:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        except Exception:
            logging.exception("Inference failed")
            self.send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "推理失败，详细信息见本地服务终端。"})
            return
        self.send_json(HTTPStatus.OK, result)

    def log_request(self, code="-", size="-"):
        if self.path != "/api/status" or code != HTTPStatus.OK:
            super().log_request(code, size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", type=IPv4Address, default="127.0.0.1", help="IPv4 address to bind to.")
    parser.add_argument(
        "--allow-client", type=IPv4Network, action="append", default=[],
        help="Client IPv4 address or CIDR allowed on a non-loopback listener. Repeat to add ranges.",
    )
    parser.add_argument("--port", type=int, default=7860)
    parser.add_argument("--model-dir", type=Path, default=Path.home() / "models" / "GLiNER2.5-Decide")
    parser.add_argument("--heads", type=Path, default=ROOT / "runs" / "orchestration-pilot-v1" / "heads.pt")
    parser.add_argument("--device", choices=("auto", "mps", "cpu"), default="auto")
    load_mode = parser.add_mutually_exclusive_group()
    load_mode.add_argument("--auto-load", action="store_true", help="Load model weights when the server starts.")
    load_mode.add_argument(
        "--manual-load", dest="auto_load", action="store_false",
        help="Wait for the Load Model button after startup (default).",
    )
    parser.set_defaults(auto_load=False)
    args = parser.parse_args()
    if args.host.is_unspecified:
        parser.error("--host requires a specific IPv4 address.")
    if not args.host.is_loopback and not args.allow_client:
        parser.error("--allow-client is required for a non-loopback listener.")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    with ThreadingHTTPServer((str(args.host), args.port), RequestHandler) as server:
        service = ModelService(args.model_dir.expanduser(), args.heads.expanduser(), args.device)
        server.model_service = service
        server.eureka = EurekaClient.from_environment()
        server.direct_host = None if args.host.is_loopback else f"{args.host}:{server.server_port}"
        server.allowed_clients = tuple(args.allow_client)
        print(f"GLiNER2 编排工作台  http://{args.host}:{server.server_port}", flush=True)
        if args.auto_load:
            service.start_load()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
