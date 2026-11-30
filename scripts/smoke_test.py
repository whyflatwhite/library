"""Проверка работающего релиза: служебный адрес, версия и основной пользовательский сценарий.

Использование:
    python scripts/smoke_test.py --base-url http://127.0.0.1:8081 --expect-version sha-1a2b3c4
Код выхода 0 - релиз работает, 1 - проверка не пройдена. Нужна только стандартная библиотека.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Optional, Sequence

# request(метод, путь, тело) -> (код ответа, разобранный JSON)
Request = Callable[[str, str, Optional[dict[str, Any]]], tuple[int, Any]]


class SmokeError(Exception):
    """Проверка релиза не пройдена."""


def _decode(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        return raw.decode("utf-8", errors="replace")


def http_request(base_url: str) -> Request:
    if not base_url.startswith(("http://", "https://")):
        raise SmokeError("адрес должен начинаться с http:// или https://")

    def request(method: str, path: str, body: Optional[dict[str, Any]] = None) -> tuple[int, Any]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            base_url.rstrip("/") + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            # reason: URL строится из адреса, который передал оператор; схема проверена выше
            with urllib.request.urlopen(req, timeout=10) as response:  # nosec B310
                return response.status, _decode(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, _decode(exc.read())
        except (urllib.error.URLError, OSError) as exc:
            raise SmokeError(f"нет ответа на {method} {path}: {exc}") from exc

    return request


def wait_for_health(request: Request, timeout: float = 30.0, pause: float = 2.0) -> None:
    """Служебный адрес /health должен ответить ok (приложению дается время на запуск)."""
    deadline = time.monotonic() + timeout
    last = "нет ответа"
    while True:
        try:
            status, body = request("GET", "/health", None)
            if status == 200 and isinstance(body, dict) and body.get("status") == "ok":
                return
            last = f"код {status}, ответ {body}"
        except SmokeError as exc:
            last = str(exc)
        if time.monotonic() >= deadline:
            raise SmokeError(f"/health недоступен: {last}")
        time.sleep(pause)


def check_version(request: Request, expected: Optional[str]) -> str:
    """Работающая версия должна совпадать с развернутым тегом."""
    status, body = request("GET", "/version", None)
    if status != 200 or not isinstance(body, dict) or "version" not in body:
        raise SmokeError(f"/version вернул код {status}: {body}")
    if expected and body["version"] != expected:
        raise SmokeError(f"работает версия {body['version']}, а ожидалась {expected}")
    return str(body["version"])


def _post(request: Request, path: str, body: Optional[dict[str, Any]]) -> Any:
    status, data = request("POST", path, body)
    if status not in (200, 201):
        raise SmokeError(f"POST {path}: код {status}, ответ {data}")
    return data


def _check_copy_status(request: Request, copy_id: int, expected: str) -> None:
    status, copies = request("GET", "/copies", None)
    if status != 200 or not isinstance(copies, list):
        raise SmokeError(f"GET /copies: код {status}, ответ {copies}")
    found = [c for c in copies if c.get("id") == copy_id]
    if not found or found[0].get("status") != expected:
        raise SmokeError(f"экземпляр {copy_id} должен иметь статус {expected}, найдено: {found}")


def check_scenario(request: Request, marker: str) -> None:
    """Основной сценарий: завести книгу и экземпляр, выдать, проверить статус, принять возврат."""
    author = _post(request, "/authors", {"full_name": f"Smoke {marker}"})
    book = _post(request, "/books", {"title": f"Smoke book {marker}", "author_id": author["id"]})
    branch = _post(request, "/branches", {"name": f"Smoke {marker}", "address": None})
    copy_ = _post(
        request,
        "/copies",
        {"inventory_number": f"SMOKE-{marker}", "book_id": book["id"], "branch_id": branch["id"]},
    )
    loan = _post(request, "/loans", {"copy_id": copy_["id"], "borrower_name": "smoke-test"})
    _check_copy_status(request, copy_["id"], "issued")
    _post(request, f"/loans/{loan['id']}/return", None)
    _check_copy_status(request, copy_["id"], "available")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Проверка работающего релиза")
    parser.add_argument("--base-url", required=True, help="например http://127.0.0.1:8081")
    parser.add_argument("--expect-version", help="тег, который должен вернуть /version")
    parser.add_argument("--wait", type=float, default=30.0, help="сколько секунд ждать /health")
    args = parser.parse_args(argv)
    try:
        request = http_request(args.base_url)
        wait_for_health(request, timeout=args.wait)
        print("OK: /health отвечает")
        print(f"OK: /version = {check_version(request, args.expect_version)}")
        check_scenario(request, str(int(time.time())))
        print("OK: основной сценарий (книга, экземпляр, выдача, возврат) работает")
    except SmokeError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
