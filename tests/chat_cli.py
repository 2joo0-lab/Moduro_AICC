"""터미널에서 복지 챗봇과 실시간 대화 테스트를 진행하는 CLI 도구.

사용 방법:
1. HTTP SSE 모드 (서버를 띄운 상태에서 실행):
   uv run python tests/chat_cli.py
2. 로컬 멀티턴 CallState 모드 (서버 없이 터미널 1개로 누적 상태 + PostgreSQL 직접 테스트):
   uv run python tests/chat_cli.py --local
   - /state : 현재 누적 CallState(슬롯·잠금·분노·대기열 등) 출력
   - /reset : 새 대화(CallState 초기화) 시작
   - q / exit : 종료
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_URL = os.getenv("CHAT_API_URL", "http://127.0.0.1:8000/chat")


# 단일 질문을 HTTP SSE `/chat`으로 전송하고 실시간으로 응답 출력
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


# HTTP SSE 기본 모드 실행
def run_http_mode(url: str) -> None:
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


# 로컬 Runtime + CallState 기반 멀티턴 대화 모드 실행 (서버 불필요)
async def _run_local_multiturn() -> None:
    from app.core.runtime import Runtime
    from app.schemas.call_state import CallState

    runtime = Runtime()
    call_state = CallState()
    print("복지 챗봇 로컬 멀티턴 테스트 (PostgreSQL + CallState 누적)")
    print("명령어: /state (누적 상태 보기) | /reset (새 대화 시작) | q (종료)\n")

    try:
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
            if user_text == "/reset":
                call_state = CallState()
                print("    [초기화] 새 대화를 시작합니다.\n")
                continue
            if user_text == "/state":
                summary = {
                    "turn_id": call_state.turn_id,
                    "tier1_locked": call_state.tier1_locked,
                    "pending_safety_check": call_state.pending_safety_check,
                    "anger_count": call_state.anger_count,
                    "clarify_count": call_state.clarify_count,
                    "tier2_repeat_counts": call_state.tier2_repeat_counts,
                    "slots": call_state.compact_slots(),
                    "slot_states": call_state.slot_states,
                    "pending_intents": call_state.pending_intents,
                    "already_told": call_state.already_told,
                }
                print("    [CallState]", json.dumps(summary, ensure_ascii=False, indent=2), "\n")
                continue

            print("봇> ", end="", flush=True)
            async for raw_ev in runtime.agent.ask(user_text, call_state=call_state):
                event_name = ""
                data_obj: dict = {}
                for line in raw_ev.strip().splitlines():
                    if line.startswith("event:"):
                        event_name = line.split(":", 1)[1].strip()
                    elif line.startswith("data:"):
                        data_obj = json.loads(line.split(":", 1)[1].strip())
                if event_name == "delta":
                    print(data_obj.get("text", ""), end="", flush=True)
                elif event_name == "error":
                    err = data_obj.get("error", {})
                    print(f"\n[오류] {err.get('code')}: {err.get('message')}")
                elif event_name == "done":
                    ms = data_obj.get("latency_ms", 0)
                    print(
                        f"\n    (완료 · {ms / 1000:.2f}초 | 턴={call_state.turn_id} "
                        f"| 잠금={call_state.tier1_locked} | 분노={call_state.anger_count} "
                        f"| 재질문={call_state.clarify_count} | 슬롯={call_state.compact_slots()})\n"
                    )
    finally:
        runtime.close()


# 실행 모드 선택 (--local: 로컬 멀티턴 CallState, 기본: HTTP SSE)
def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if "--local" in sys.argv:
        asyncio.run(_run_local_multiturn())
        return

    url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL
    run_http_mode(url)


if __name__ == "__main__":
    main()
