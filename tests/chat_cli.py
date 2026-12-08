"""터미널에서 `/chat` SSE API와 실시간 대화 테스트를 진행하는 CLI 도구.

사용 방법 (서버를 띄운 상태에서 다른 터미널 탭에서 실행):
- uv run python tests/chat_cli.py
- 종료: q, exit 또는 Ctrl+C
"""

from __future__ import annotations

import json
import os
import sys

import httpx

DEFAULT_URL = os.getenv("CHAT_API_URL", "http://127.0.0.1:8000/chat")


# 단일 질문을 SSE `/chat`으로 전송하고 실시간으로 응답 출력
def send_message(client: httpx.Client, url: str, message: str) -> None:
    event_name = ""
    print("봇> ", end="", flush=True)
    with client.stream("POST", url, json={"message": message}) as resp:
        if resp.status_code != 200:
            body = resp.read().decode("utf-8", errors="replace")
            print(f"[HTTP {resp.status_code}] {body}")
            return

        for line in resp.iter_lines():
            if not line:
                continue
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
                continue
            if not line.startswith("data:"):
                continue

            payload = json.loads(line.split(":", 1)[1].strip())
            if event_name == "delta":
                print(payload.get("text", ""), end="", flush=True)
            elif event_name == "error":
                err = payload.get("error", {})
                print(f"\n[오류] {err.get('code')}: {err.get('message')}")
            elif event_name == "done":
                ms = payload.get("latency_ms", 0)
                print(f"\n    (완료 · {ms / 1000:.2f}초)")


# 대화형 입력 루프 실행
def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL
    print(f"복지 챗봇 터미널 테스트 ({url})")
    print("질문을 입력하세요. 종료하려면 q 또는 exit 입력\n")

    with httpx.Client(timeout=120.0) as client:
        while True:
            try:
                user_text = input("나> ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\n종료합니다.")
                break

            if not user_text:
                continue
            if user_text.lower() in {"q", "quit", "exit"}:
                print("종료합니다.")
                break

            try:
                send_message(client, url, user_text)
                print()
            except httpx.ConnectError:
                print(f"\n[연결 실패] 서버가 켜져 있는지 확인하세요: {url}\n")
            except Exception as exc:
                print(f"\n[오류] {type(exc).__name__}: {exc}\n")


if __name__ == "__main__":
    main()
