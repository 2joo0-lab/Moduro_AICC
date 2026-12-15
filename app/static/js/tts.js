import { speechConfig } from "./speech-config.js";

const limit = speechConfig.chunkChars;
const playbackGain = 2; // 통화 음성만 약 +6 dB
const sentenceEnd = /^.+?(?:[.!?。！？…](?=\s)|\n+)/s;
const initialBufferSeconds = 0.4;

// 한 답변 안에서 완성된 문장만 순서대로 합성하고, 도착하는 PCM을 바로 재생한다.
export function createSpeech(context, onStart, onFinish) {
    const request = new AbortController();
    const sources = new Set();
    let queue = Promise.resolve();
    let sent = 0;
    let nextTime = 0;
    let complete = false;

    function stop() {
        request.abort();
        for (const source of sources) {
            source.onended = null;
            source.stop();
            source.disconnect();
        }
        sources.clear();
    }

    function play(bytes, rate) {
        const count = bytes.byteLength / 2;
        const input = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
        const buffer = context.createBuffer(1, count, rate);
        const output = buffer.getChannelData(0);
        for (let i = 0; i < count; i++) {
            const sample = input.getInt16(i * 2, true) / 32768 * playbackGain;
            // 큰 소리만 부드럽게 제한해 증폭 후에도 파형이 잘리지 않게 한다.
            const level = Math.abs(sample);
            output[i] = level <= 0.8 ? sample
                : Math.sign(sample) * (0.8 + 0.2 * Math.tanh((level - 0.8) / 0.2));
        }

        schedule(buffer);
    }

    function schedule(buffer) {
        const source = context.createBufferSource();
        source.buffer = buffer;
        source.connect(context.destination);
        sources.add(source);
        source.onended = () => {
            sources.delete(source);
            source.disconnect();
            if (complete && !sources.size) onFinish();
        };
        if (!nextTime) onStart();
        // 재생 장치와 모델의 샘플레이트가 달라도 Web Audio가 변환해 준다.
        const start = nextTime > context.currentTime ? nextTime : context.currentTime + 0.035;
        source.start(start);
        nextTime = start + buffer.duration;
    }

    async function synthesize(text) {
        if (request.signal.aborted) return;
        if (context.state !== "running") throw new Error("Audio playback unavailable");
        const response = await fetch("/tts", {
            method: "POST",
            headers: {"Content-Type": "application/json", "Accept": "audio/x-pcm"},
            body: JSON.stringify({text}),
            signal: request.signal,
        });
        const rate = Number(response.headers.get("X-Sample-Rate"));
        if (!response.ok || !response.body || response.headers.get("Content-Type") !== "audio/x-pcm" ||
            !Number.isInteger(rate) || rate < 8000 || rate > 192000) {
            await response.body?.cancel();
            throw new Error("Invalid TTS response");
        }

        let carry = null;
        let chunks = [];
        let size = 0;
        let total = 0;
        let firstAt;
        let firstBytes = 0;
        let started = false;

        function flush() {
            if (!size) return;
            const buffer = new Uint8Array(size);
            let offset = 0;
            for (const chunk of chunks) {
                buffer.set(chunk, offset);
                offset += chunk.length;
            }
            chunks = [];
            size = 0;
            play(buffer, rate);
            started = true;
        }
        for await (let bytes of response.body) {
            if (request.signal.aborted) return;
            if (!bytes.length) continue;
            // HTTP 조각 경계가 16비트 샘플 중간에 올 수 있다.
            if (carry !== null) {
                const joined = new Uint8Array(bytes.length + 1);
                joined[0] = carry;
                joined.set(bytes, 1);
                bytes = joined;
            }
            carry = bytes.length % 2 ? bytes.at(-1) : null;
            if (carry !== null) bytes = bytes.subarray(0, bytes.length - 1);
            if (!bytes.length) continue;
            chunks.push(bytes);
            size += bytes.length;
            total += bytes.length;
            const now = performance.now();
            if (firstAt === undefined) {
                firstAt = now;
                firstBytes = total;
            }
            const duration = size / (2 * rate);
            const elapsed = (now - firstAt) / 1000;
            const generated = (total - firstBytes) / (2 * rate);
            const running = nextTime > context.currentTime;
            // Start early only when separate arrivals show synthesis can keep up.
            // On slower machines, finish this sentence before playing it.
            if ((started && running) ||
                (!started && duration >= initialBufferSeconds && elapsed >= 0.08 && generated >= elapsed * 1.15)) {
                flush();
            }
        }
        if (!total || carry !== null) throw new Error("Incomplete PCM stream");
        if (!request.signal.aborted) flush();
    }

    function fail(error) {
        if (request.signal.aborted) return;
        stop();
        onFinish(error);
    }

    function push(answer, final, preResponse = false) {
        if (request.signal.aborted) return;
        let pending = answer.slice(sent);
        if (preResponse) {
            // 짧은 선응답도 즉시 합성한다. 본답변은 같은 재생 시간표와 취소 신호를 쓴다.
            sent = answer.length;
            const text = pending.trim();
            if (text) {
                queue = queue.then(() => synthesize(text)).catch(() => {
                    // 선응답 합성만 실패한 경우 본답변은 계속 읽는다.
                    if (!request.signal.aborted) console.warn("선응답 음성 합성을 건너뜁니다.");
                });
            }
            return;
        }
        while (pending) {
            // 이미 완성된 짧은 답변과 서버가 미리 합성한 인사말은 한 번에 요청한다.
            const boundary = final && pending.length <= limit
                ? null : pending.slice(0, limit + 1).match(sentenceEnd);
            if (!boundary && !final && pending.length < limit) break;
            let end = Math.min(boundary?.[0].length ?? pending.length, limit);
            if (!boundary && pending.length > limit) {
                const space = pending.lastIndexOf(" ", limit);
                if (space > 0) end = space;
            }
            const text = pending.slice(0, end).trim();
            sent += end;
            pending = pending.slice(end);
            if (text && /[\p{L}\p{N}]/u.test(text)) {
                queue = queue.then(() => synthesize(text)).catch(fail);
            }
        }
        if (final) {
            queue.then(() => {
                if (request.signal.aborted) return;
                complete = true;
                if (!sources.size) onFinish();
            });
        }
    }

    async function greet() {
        try {
            const response = await fetch("/greeting.wav", {signal: request.signal});
            if (response.ok) {
                const buffer = await context.decodeAudioData(await response.arrayBuffer());
                if (!request.signal.aborted) schedule(buffer);
            }
        } catch {
            // The first utterance can still start immediately if greeting audio is unavailable.
        } finally {
            complete = true;
            if (!request.signal.aborted && !sources.size) onFinish();
        }
    }

    return {push, stop, greet};
}

