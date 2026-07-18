"""Object detection via OpenRouter vision models.

Takes a camera frame, asks a vision LLM what the main graspable object is,
and returns a grip decision (gentle / medium / firm) with a target force.

Stdlib only so it can run on QNX's python3 as well as a laptop.
"""

import base64
import json
import os
import re
import urllib.error
import urllib.request

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# free vision models, tried in order
MODELS = [
    os.environ.get("HANDSHAKE_MODEL", "google/gemma-4-31b-it:free"),
    "nvidia/nemotron-nano-12b-v2-vl:free",
]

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


def _api_key():
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        # fall back to a .env next to this file or in the repo root
        here = os.path.dirname(os.path.abspath(__file__))
        for env_path in (os.path.join(here, ".env"),
                         os.path.join(here, "..", ".env")):
            if os.path.exists(env_path):
                with open(env_path) as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith("OPENROUTER_API_KEY="):
                            key = line.split("=", 1)[1].strip().strip('"').strip("'")
                break
    if not key:
        raise DetectionError("OPENROUTER_API_KEY not set (env var or .env file)")
    return key


def _call_model(model, image_b64, key, timeout=15, mime="image/jpeg"):
    body = json.dumps({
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
        "max_tokens": 100,
    }).encode()

    req = urllib.request.Request(
        OPENROUTER_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/hand-shake",
            "X-Title": "hand.shake",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.load(resp)
    return data["choices"][0]["message"]["content"]


def _parse(text):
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


# whichever model succeeded most recently gets tried first, so a
# rate-limited model doesn't add a failed attempt to every request
_preferred = None


def detect(image_bytes):
    """Detect the graspable object in a jpeg frame and return a grip decision.

    Returns dict: {"object", "grip", "force_n", "reason", "model"}
    """
    global _preferred
    key = _api_key()
    mime = "image/png" if image_bytes[:4] == b"\x89PNG" else "image/jpeg"
    image_b64 = base64.b64encode(image_bytes).decode()

    order = list(MODELS)
    if _preferred in order:
        order.remove(_preferred)
        order.insert(0, _preferred)

    last_err = None
    for model in order:
        try:
            text = _call_model(model, image_b64, key, mime=mime)
            result = _parse(text)
            result["model"] = model
            _preferred = model
            return result
        except (urllib.error.URLError, urllib.error.HTTPError,
                DetectionError, KeyError, json.JSONDecodeError, TimeoutError) as e:
            last_err = e
    raise DetectionError(f"all models failed, last error: {last_err}")


if __name__ == "__main__":
    import sys
    import time

    if len(sys.argv) != 2:
        print("usage: python3 -m detection.detect <image.jpg>")
        sys.exit(1)
    with open(sys.argv[1], "rb") as f:
        frame = f.read()
    t0 = time.time()
    result = detect(frame)
    result["latency_s"] = round(time.time() - t0, 2)
    print(json.dumps(result, indent=2))
