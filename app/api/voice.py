"""16 kHz 모노 PCM을 Silero VAD로 구간 분리한 뒤 한 발화를 전사한다."""
import asyncio
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

router = APIRouter()
logger = logging.getLogger('uvicorn.error')

SAMPLE_RATE = 16000
FRAME_SAMPLES = 512
WAIT_SECONDS = 12
SPEECH_SECONDS = 30


class VoiceInputError(Exception):
    pass


def _new_detector():
    from silero_vad import VADIterator, load_silero_vad

    # 추론 상태는 모델 내부에도 저장되므로 마이크 연결마다 별도 인스턴스를 쓴다.
    return VADIterator(load_silero_vad(), sampling_rate=SAMPLE_RATE,
                       min_silence_duration_ms=700, speech_pad_ms=160)


def _samples(pcm):
    import numpy as np

    return np.frombuffer(pcm, dtype='<i2').astype(np.float32) / 32768.0


async def _read_utterance(socket, detector):
    pcm = bytearray()
    start = None
    async with asyncio.timeout(WAIT_SECONDS + SPEECH_SECONDS + 5):
        while True:
            message = await asyncio.wait_for(socket.receive(), timeout=WAIT_SECONDS)
            if message['type'] == 'websocket.disconnect':
                raise WebSocketDisconnect(message.get('code', 1000))
            frame = message.get('bytes')
            if frame is None or len(frame) != FRAME_SAMPLES * 2:
                raise VoiceInputError('마이크 음성 형식을 확인해 주세요.')
            pcm.extend(frame)
            position = len(pcm) // 2
            event = await run_in_threadpool(detector, _samples(frame))
            if event and 'start' in event:
                start = event['start']
            if event and 'end' in event and start is not None:
                return _samples(pcm[start * 2:event['end'] * 2])
            if start is None and position >= WAIT_SECONDS * SAMPLE_RATE:
                raise VoiceInputError('말소리가 감지되지 않았습니다. 다시 시도해 주세요.')
            if start is not None and position - start >= SPEECH_SECONDS * SAMPLE_RATE:
                return _samples(pcm[start * 2:(start + SPEECH_SECONDS * SAMPLE_RATE) * 2])


@router.websocket('/voice')
async def voice(socket: WebSocket):
    await socket.accept()
    try:
        try:
            detector = await run_in_threadpool(_new_detector)
            await socket.send_json({'type': 'ready'})
            samples = await _read_utterance(socket, detector)
            await socket.send_json({'type': 'processing'})
            from app.services.transcription import transcribe

            text = (await run_in_threadpool(transcribe, samples)).strip()
            if not text:
                raise VoiceInputError('음성을 인식하지 못했습니다. 다시 말씀해 주세요.')
            await socket.send_json({'type': 'result', 'text': text})
        except (VoiceInputError, TimeoutError) as exc:
            message = str(exc) if isinstance(exc, VoiceInputError) else '마이크 입력 시간이 초과되었습니다.'
            await socket.send_json({'type': 'error', 'message': message})
        except WebSocketDisconnect:
            return
        except Exception as exc:
            logger.warning('음성 입력 처리 오류 type=%s', type(exc).__name__)
            await socket.send_json({'type': 'error', 'message': '음성 인식 모델을 사용할 수 없습니다. 잠시 후 다시 시도해 주세요.'})
        await socket.close()
    except WebSocketDisconnect:
        pass
