import math
import re
import zlib
from collections import Counter

SPARSE_DIM = 1 << 20
MIN_TOKEN = 2
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
CAMEL = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z0-9]+")


def code_tokens(text: str) -> list[str]:
    tokens: list[str] = []
    for word in WORD.findall(text or ""):
        lowered = word.lower()
        tokens.append(lowered)
        parts = [p.lower() for piece in word.split("_") for p in CAMEL.findall(piece)]
        if len(parts) > 1:
            tokens.extend(parts)
    return [t for t in tokens if len(t) >= MIN_TOKEN]


def _index(token: str) -> int:
    return zlib.crc32(token.encode("utf-8")) % SPARSE_DIM


def sparse_vector(text: str) -> dict:
    counts = Counter(_index(t) for t in code_tokens(text))
    indices = sorted(counts)
    return {"indices": indices, "values": [round(1.0 + math.log(counts[i]), 4) for i in indices]}
