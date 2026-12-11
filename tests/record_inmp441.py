#!/usr/bin/env python3
"""Record 6s of raw 16 kHz 16-bit mono PCM directly from EarShot's INMP441 over USB serial."""
import base64
import sys
import time
import wave
import serial

def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else "test-audio/positives/whistle_mary_inmp441.wav"
    port = sys.argv[2] if len(sys.argv) > 2 else "/dev/ttyACM1"

    s = serial.Serial(port, 115200, timeout=0.5, dsrdtr=False, rtscts=False)
    time.sleep(0.2)
    s.reset_input_buffer()
    s.write(b"R\n")
    s.flush()
    print(f"Recording 10s from {port} -> {out_path} ...", flush=True)

    pcm_chunks = []
    t0 = time.time()
    while time.time() - t0 < 16.0:
        line = s.readline().decode(errors="ignore").strip()
        if not line:
            continue
        if line == "PCM:END":
            break
        if line.startswith("PCM:") and line != "PCM:BEGIN":
            try:
                pcm_chunks.append(base64.b64decode(line[4:]))
            except Exception:
                pass
    s.close()

    raw = b"".join(pcm_chunks)
    with wave.open(out_path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(raw)
    dur = len(raw) / 2 / 16000.0
    print(f"Saved {len(pcm_chunks)} frames ({dur:.2f}s, {len(raw)} bytes) to {out_path}", flush=True)

if __name__ == "__main__":
    main()
