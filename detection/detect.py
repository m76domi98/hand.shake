"""Object detection via OpenRouter vision models.

Takes a camera frame, asks a vision LLM what the main graspable object is,
and returns a grip decision (gentle / medium / firm) with a target force.

Stdlib only so it can run on QNX's python3 as well as a laptop.
"""

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"

# providers tried in order: (url, key name in env/.env, model, extra body)
# groq first: much faster inference than openrouter free models. qwen3.6 is
# a reasoning model so we suppress thinking to keep responses quick.
# a provider with no key configured is skipped.
PROVIDERS = [
    (GROQ_URL, "GROQ_API_KEY",
     os.environ.get("GROQ_MODEL", "qwen/qwen3.6-27b"),
     {"reasoning_effort": "none"}),
    (GEMINI_URL, "GEMINI_API_KEY", "gemini-flash-lite-latest", {}),
    (OPENROUTER_URL, "OPENROUTER_API_KEY", "google/gemma-4-31b-it:free", {}),
    (OPENROUTER_URL, "OPENROUTER_API_KEY", "nvidia/nemotron-nano-12b-v2-vl:free", {}),
]

# wall-clock cap per provider attempt; the free tiers sometimes dribble a
# response out over minutes, which a plain socket timeout never catches
DEADLINE_S = 12

# grip class -> target fingertip force in newtons
FORCE_TARGETS = {
    "gentle": 2.0,
    "medium": 6.0,
    "firm": 12.0,
}

PROMPT = """You are the vision system for an assistive glove for Parkinson's patients.
The glove regulates grip force so fragile things aren't crushed and heavy things aren't dropped.

Look at the image and identify the single most likely object the wearer is about to pick up
(usually the closest graspable object, near the center or near a hand if one is visible).

Classify the grip needed:
- "gentle": fragile or easily crushed (egg, paper cup, chips, berries, bread)
- "medium": everyday objects (mug, phone, apple, utensil, pill bottle)
- "firm": heavy or slippery objects (full water bottle, jar, can, hammer, milk jug)

Respond with ONLY a JSON object, no markdown, no extra text:
{"object": "<name>", "grip": "gentle|medium|firm", "reason": "<one short phrase>"}

If no graspable object is visible, use: {"object": "none", "grip": "medium", "reason": "nothing detected"}"""


class DetectionError(Exception):
    pass


_env_cache = None


def _get_key(name):
    """Read a key from the environment or a .env file (next to this file,
    or one level up). Returns None if not configured."""
    global _env_cache
    if os.environ.get(name):
        return os.environ[name]
    if _env_cache is None:
        _env_cache = {}
        here = os.path.dirname(os.path.abspath(__file__))
        for env_path in (os.path.join(here, ".env"),
                         os.path.join(here, "..", ".env")):
            if os.path.exists(env_path):
                with open(env_path) as f:
                    for line in f:
                        line = line.strip()
                        if "=" in line and not line.startswith("#"):
                            k, v = line.split("=", 1)
                            _env_cache[k.strip()] = v.strip().strip('"').strip("'")
                break
    return _env_cache.get(name)


def _call_model(url, model, image_b64, key, mime="image/jpeg", extra=None):
    payload = {
        "model": model,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": PROMPT},
                {"type": "image_url",
                 "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
            ],
        }],
        "temperature": 0.1,
        "max_tokens": 400,
    }
    payload.update(extra or {})
    body = json.dumps(payload).encode()

    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/hand-shake",
            "X-Title": "hand.shake",
            # groq's cloudflare blocks python-urllib's default agent (err 1010)
            "User-Agent": "handshake-glove/1.0",
        },
    )
    deadline = time.monotonic() + DEADLINE_S
    with urllib.request.urlopen(req, timeout=DEADLINE_S) as resp:
        chunks = []
        while True:
            if time.monotonic() > deadline:
                raise DetectionError(f"exceeded {DEADLINE_S}s deadline")
            chunk = resp.read(65536)
            if not chunk:
                break
            chunks.append(chunk)
    data = json.loads(b"".join(chunks))
    return data["choices"][0]["message"]["content"]


def _parse(text):
    # reasoning models may emit a <think> block despite being told not to
    text = re.sub(r"<think>.*?(</think>|$)", "", text, flags=re.DOTALL)
    # models sometimes wrap json in markdown fences despite instructions
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise DetectionError(f"no json in model output: {text!r}")
    out = json.loads(match.group(0))
    grip = out.get("grip", "medium")
    if grip not in FORCE_TARGETS:
        grip = "medium"
    return {
        "object": out.get("object", "unknown"),
        "grip": grip,
        "force_n": FORCE_TARGETS[grip],
        "reason": out.get("reason", ""),
    }


# whichever provider succeeded most recently gets tried first, so a
# rate-limited one doesn't add a failed attempt to every request
_preferred = None


def detect(image_bytes):
    """Detect the graspable object in a jpeg/png frame and return a grip
    decision.

    Returns dict: {"object", "grip", "force_n", "reason", "model"}
    """
    global _preferred
    mime = "image/png" if image_bytes[:4] == b"\x89PNG" else "image/jpeg"
    image_b64 = base64.b64encode(image_bytes).decode()

    order = [p for p in PROVIDERS if _get_key(p[1])]
    if not order:
        raise DetectionError("no api key configured (GROQ_API_KEY or "
                             "OPENROUTER_API_KEY in env or .env)")
    if _preferred in order:
        order.remove(_preferred)
        order.insert(0, _preferred)

    last_err = None
    for provider in order:
        url, key_name, model, extra = provider
        try:
            text = _call_model(url, model, image_b64, _get_key(key_name),
                               mime=mime, extra=extra)
            result = _parse(text)
            result["model"] = model
            _preferred = provider
            return result
        except (urllib.error.URLError, urllib.error.HTTPError,
                DetectionError, KeyError, json.JSONDecodeError, TimeoutError) as e:
            last_err = f"{model}: {e}"
    raise DetectionError(f"all providers failed, last error: {last_err}")


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        print("usage: python3 -m detection.detect <image.jpg>")
        sys.exit(1)
    with open(sys.argv[1], "rb") as f:
        frame = f.read()
    t0 = time.time()
    result = detect(frame)
    result["latency_s"] = round(time.time() - t0, 2)
    print(json.dumps(result, indent=2))
