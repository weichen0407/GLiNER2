"""Connect the private workbench to its configured Eureka QA instance."""

import json
import os
import re
from dataclasses import dataclass
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class EurekaError(Exception):
    def __init__(self, message, status=502, current_status=None):
        super().__init__(message)
        self.status = status
        self.current_status = current_status


class DirectRequests(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class Run:
    session_id: str
    correlation_id: str
    created_at: float


class EurekaClient:
    def __init__(self, base_url, user_id, tenant_id, language, model):
        address = urlsplit(base_url)
        if address.scheme not in ("http", "https") or not address.hostname:
            raise ValueError("EUREKA_BASE_URL must be an HTTP(S) URL")
        self.base_url = base_url.rstrip("/")
        self.user_id = user_id
        self.tenant_id = tenant_id
        self.language = language
        self.model = model
        self.runs = {}
        self.lock = Lock()
        self.opener = build_opener(ProxyHandler({}), DirectRequests())

    @classmethod
    def from_environment(cls):
        url = os.getenv("EUREKA_BASE_URL")
        user_id = os.getenv("EUREKA_TEST_USER_ID")
        if not url or not user_id:
            return None
        return cls(
            url, user_id, os.getenv("EUREKA_TEST_TENANT_ID", "test-tenant"),
            os.getenv("EUREKA_TEST_LANGUAGE", "zh-CN"), os.getenv("EUREKA_TEST_MODEL", "Claude"),
        )

    def get_run(self, token):
        with self.lock:
            run = self.runs.get(token)
        if run is None or monotonic() - run.created_at > 86_400:
            raise EurekaError("找不到此工作台发起的 Eureka 会话。", 404)
        return run

    def open(self, path, correlation_id, *, data=None, stream=False, last_event_id=None):
        headers = {
            "X-User-Id": self.user_id,
            "X-Tenant-Id": self.tenant_id,
            "X-Correlation-Id": correlation_id,
            "Accept": "text/event-stream" if stream else "application/json",
        }
        body = None
        if data is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        if last_event_id and len(last_event_id) <= 256:
            headers["Last-Event-ID"] = last_event_id
        req = Request(self.base_url + "/api/eureka" + path, data=body, headers=headers)
        try:
            return self.opener.open(req, timeout=45 if stream else 30)
        except HTTPError as exc:
            with exc:
                current_status = None
                if path == "/interrupt" and exc.code == 400:
                    try:
                        current_status = json.loads(exc.read(32_768)).get("current_status")
                    except (ValueError, AttributeError, OSError):
                        pass
            status = exc.code if 400 <= exc.code < 500 else 502
            raise EurekaError(f"Eureka 返回 HTTP {exc.code}。", status, current_status) from None
        except (URLError, TimeoutError, OSError):
            raise EurekaError("无法连接 Eureka 测试服务。") from None

    def json_request(self, path, correlation_id, data):
        try:
            with self.open(path, correlation_id, data=data) as response:
                result = json.load(response)
            if isinstance(result, dict):
                return result
        except (ValueError, OSError):
            pass
        raise EurekaError("Eureka 返回了无法读取的响应。")

    def start(self, query):
        correlation_id = "gliner2-compare-" + token_urlsafe(12)
        result = self.json_request(
            "/query/conversational", correlation_id,
            {"user_id": self.user_id, "query": query, "language": self.language, "model_name": self.model},
        )
        nested = result.get("data")
        session_id = result.get("session_id")
        if session_id is None and isinstance(nested, dict):
            session_id = nested.get("session_id")
        if not isinstance(session_id, str) or not re.fullmatch(r"[\w-]{1,128}", session_id, re.ASCII):
            raise EurekaError("Eureka 未返回有效的 session_id。")

        token = token_urlsafe(24)
        now = monotonic()
        with self.lock:
            self.runs = {key: run for key, run in self.runs.items() if now - run.created_at <= 86_400}
            if len(self.runs) >= 256:
                self.runs.pop(next(iter(self.runs)))
            self.runs[token] = Run(session_id, correlation_id, now)
        return {"run_id": token, "session_id": session_id}

    def events(self, token, last_event_id):
        run = self.get_run(token)
        response = self.open(
            f"/stream/{run.session_id}", run.correlation_id,
            stream=True, last_event_id=last_event_id,
        )
        if response.headers.get_content_type() != "text/event-stream":
            response.close()
            raise EurekaError("Eureka 未返回 SSE 事件流。")
        return response

    def stop(self, token):
        run = self.get_run(token)
        result = self.json_request(
            "/interrupt", run.correlation_id,
            {"session_id": run.session_id, "action": "cancel"},
        )
        return {"status": result.get("status"), "local_cancelled": result.get("local_cancelled") is True}
