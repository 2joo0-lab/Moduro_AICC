"""별도 Python 환경(`tts_worker/.venv`)의 음성 합성 프로세스를 요청 간 재사용한다."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import subprocess
import wave
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import HTTPException, Request

from app.core.settings import load_voice_settings

logger = logging.getLogger("uvicorn.error")
TTS_DIR = Path(__file__).resolve().parents[2] / "tts_worker"
GREETING_TEXT = "안녕하세요. 모두에게 힘이 되는 '모두로'의 AI 상담원입니다. 무엇을 도와드릴까요?"


class SpeechWorker:
    def __init__(self):
        self.process = None
        self.lock = asyncio.Lock()

    def _python_path(self) -> Path:
        return TTS_DIR / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    def is_available(self) -> bool:
        return self._python_path().is_file() and (TTS_DIR / "worker.py").is_file()

    def _start(self):
        python = self._python_path()
        worker_env = {**os.environ, **load_voice_settings().to_tts_worker_env()}
        return subprocess.Popen(
            [str(python), "-u", str(TTS_DIR / "worker.py")],
            cwd=TTS_DIR, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            env=worker_env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    @staticmethod
    def _send(process, text: str, streaming: bool = True) -> None:
        process.stdin.write((json.dumps({"text": text, "streaming": streaming}) + "\n").encode("utf-8"))
        process.stdin.flush()

    @staticmethod
    async def _message(process, deadline, request):
        read = asyncio.create_task(asyncio.to_thread(process.stdout.readline))
        try:
            while True:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise TimeoutError
                done, _ = await asyncio.wait({read}, timeout=min(1, remaining))
                if done:
                    message = json.loads(read.result())
                    if not isinstance(message, dict) or "error" in message:
                        raise ValueError("invalid TTS worker response")
                    return message
                if request is not None and await request.is_disconnected():
                    raise HTTPException(409, "음성 재생 요청이 취소됐습니다.")
        finally:
            read.cancel()

    def close(self):
        process, self.process = self.process, None
        if process is not None:
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdin.close()
            process.stdout.close()

    async def warmup(self) -> None:
        try:
            async with self.stream("네.", request=None, streaming=False) as (_, frames):
                async for _ in frames:
                    pass
        except HTTPException:
            logger.warning("답변 음성 예열 실패. 다음 음성 요청에서 다시 시도합니다.")
        else:
            logger.info("답변 음성 예열 완료")

    @asynccontextmanager
    async def stream(self, text: str, request: Request | None, streaming: bool):
        async with self.lock:
            if request is not None and await request.is_disconnected():
                raise HTTPException(409, "음성 재생 요청이 취소됐습니다.")
            complete = False
            deadline = asyncio.get_running_loop().time() + max(300, len(text) * 3)
            try:
                if self.process is None or self.process.poll() is not None:
                    self.close()
                    self.process = self._start()
                process = self.process
                await asyncio.to_thread(self._send, process, text, streaming)
                header = await self._message(process, deadline, request)
                rate = header.get("sample_rate")
                if type(rate) is not int or not 8000 <= rate <= 192000:
                    raise ValueError("invalid TTS sample rate")

                # 첫 프레임까지 확인해야 합성 실패를 HTTP 오류로 전달할 수 있다.
                first = await self._message(process, deadline, request)
                first_pcm = self._pcm(first)

                async def audio():
                    nonlocal complete
                    yield first_pcm
                    while True:
                        # 스트리밍 응답이 시작되면 Starlette가 연결 해제를 감시한다.
                        message = await self._message(process, deadline, None if streaming else request)
                        if message.get("done") is True:
                            complete = True
                            return
                        yield self._pcm(message)

                yield rate, audio()
            except (OSError, ValueError, TypeError, KeyError, TimeoutError) as exc:
                logger.warning("음성 합성 프로세스 오류 type=%s", type(exc).__name__)
                raise HTTPException(503, "음성 합성 서비스를 사용할 수 없습니다.") from None
            finally:
                if not complete:
                    self.close()

    @staticmethod
    def _pcm(message):
        pcm = base64.b64decode(message["pcm"], validate=True)
        if not pcm or len(pcm) % 2:
            raise ValueError("invalid 16-bit PCM frame")
        return pcm


# 문구·참조 음성·LoRA 어댑터가 바뀌면 값이 달라져 인사말을 다시 합성하고, 브라우저 캐시도 새 파일을 받는다.
def _greeting_fingerprint(text: str) -> str:
    digest = hashlib.sha256(text.encode("utf-8"))
    adapter = TTS_DIR / "adapters" / "callcenter"
    ref_dir = TTS_DIR / "ref"
    ref_wav = ref_dir / "ref.wav" if (ref_dir / "ref.wav").is_file() else TTS_DIR.parent / "ref.wav"
    ref_txt = ref_dir / "ref.txt" if (ref_dir / "ref.txt").is_file() else TTS_DIR.parent / "ref.txt"
    for path in (
        ref_wav,
        ref_txt,
        adapter / "lora_config.json",
        TTS_DIR / "worker.py",
    ):
        digest.update(path.read_bytes() if path.is_file() else b"")
    weights = adapter / "lora_weights.safetensors"
    if weights.is_file():
        digest.update(f"{weights.stat().st_size}:{weights.stat().st_mtime_ns}".encode())
    return digest.hexdigest()[:12]


# 첫 화면 인사말을 한 번만 합성해 정적 WAV로 저장하고 파일 이름을 반환한다 (실패하면 None, 화면은 글자만 표시).
async def prepare_greeting_audio(worker: SpeechWorker, directory: Path, text: str = GREETING_TEXT) -> str | None:
    name = f"greeting-{_greeting_fingerprint(text)}.wav"
    path = directory / name
    if not path.is_file():
        try:
            async with worker.stream(text, request=None, streaming=False) as (rate, frames):
                pcm = b"".join([frame async for frame in frames])
            directory.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            with wave.open(str(temporary), "wb") as wav:
                wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                wav.writeframes(pcm)
            os.replace(temporary, path)
        except (HTTPException, OSError) as exc:
            logger.warning("인사말 음성 합성 실패 type=%s. 첫 화면 인사말은 글자로만 표시합니다.", type(exc).__name__)
            return None
        logger.info("인사말 음성 생성 완료: %s", name)
    for old in directory.glob("greeting-*.wav"):
        if old != path:
            with suppress(OSError):
                old.unlink()
    return name
