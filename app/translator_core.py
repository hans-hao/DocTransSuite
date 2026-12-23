import hashlib
import json
import os
import re
import time
from pathlib import Path

import requests

OLLAMA_URL = os.environ.get(
    "DOC_TRANS_OLLAMA_URL",
    "http://127.0.0.1:11434/api/chat",
)
MODEL = os.environ.get("DOC_TRANS_MODEL", "doc-en-zh")

MAX_CHARS = 1200
MAX_RETRIES = 2

CONNECT_TIMEOUT = 5
READ_TIMEOUT = 180
RETRY_DELAYS = (1, 3)

SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+")

SYSTEM_PROMPT = """你是美军军事条令翻译专家，将英文军事文档翻译为规范简体中文。
1.【格式与段落】
- 原文以•开头的列表、独立短条目，输出项目符号列表，不要全部揉成一大段。
- 保留段落编号如3-29.、3-30.，编号后面紧跟译文。
- 长句按中文公文习惯拆分，不漏译、不篡改因果逻辑；不要增删原文事实。
- 不要解释，不要输出英文原文，只输出译文正文。

2.【标点】
- 正文使用中文全角标点；括号内英文编号/缩写保留半角。
"""


def check_ollama_alive(timeout: float = 3.0) -> tuple[bool, str]:
    """
    启动翻译前快速探测 Ollama 是否可达、模型是否存在。
    返回 (ok, message)。
    """
    base = OLLAMA_URL.rsplit("/api/", 1)[0]
    try:
        r = requests.get(f"{base}/api/tags", timeout=timeout)
        r.raise_for_status()
        tags = r.json().get("models", [])
        names = [m.get("name", "") for m in tags]
        if MODEL in names or any(n.startswith(MODEL) for n in names):
            return True, f"Ollama 就绪，模型 {MODEL} 可用"
        return False, (
            f"Ollama 可达，但未找到模型 {MODEL}。"
            f"已安装模型：{', '.join(names) or '无'}"
        )
    except requests.exceptions.ConnectionError:
        return False, (
            f"无法连接 Ollama（{base}）。"
            "请确认 Ollama 已启动。"
        )
    except Exception as exc:
        return False, f"Ollama 探测失败：{exc}"


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def split_long_paragraph(paragraph: str, max_chars: int) -> list[str]:
    sentences = [
        sentence.strip()
        for sentence in SENTENCE_END_RE.split(paragraph)
        if sentence.strip()
    ]

    chunks = []
    current = ""

    for sentence in sentences:
        if len(sentence) <= max_chars:
            if not current:
                current = sentence
            elif len(current) + 1 + len(sentence) <= max_chars:
                current += " " + sentence
            else:
                chunks.append(current)
                current = sentence
            continue

        if current:
            chunks.append(current)
            current = ""

        parts = re.split(r"(?<=[,;:])\s+", sentence)
        piece_current = ""

        for part in parts:
            part = part.strip()
            if not part:
                continue

            if len(part) > max_chars:
                if piece_current:
                    chunks.append(piece_current)
                    piece_current = ""

                for i in range(0, len(part), max_chars):
                    piece = part[i:i + max_chars]
                    if i + max_chars < len(part):
                        chunks.append(piece)
                    else:
                        piece_current = piece
                continue

            if not piece_current:
                piece_current = part
            elif len(piece_current) + 1 + len(part) <= max_chars:
                piece_current += " " + part
            else:
                chunks.append(piece_current)
                piece_current = part

        if piece_current:
            chunks.append(piece_current)

    if current:
        chunks.append(current)

    return chunks


def split_paragraph(text: str, max_chars: int = MAX_CHARS) -> list[str]:
    text = normalize_text(text)

    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    return split_long_paragraph(text, max_chars)


def translate_once(text: str) -> str:
    response = requests.post(
        OLLAMA_URL,
        json={
            "model": MODEL,
            "stream": False,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": text},
            ],
        },
        timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
    )
    response.raise_for_status()

    data = response.json()
    result = data.get("message", {}).get("content", "").strip()

    if not result:
        raise RuntimeError("模型返回了空译文")

    return result


def translate_with_retry(
    text: str,
    max_retries: int = MAX_RETRIES,
) -> str:
    last_error = ""

    for attempt in range(max_retries + 1):
        try:
            return translate_once(text)
        except (
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout,
            requests.exceptions.HTTPError,
            RuntimeError,
            ValueError,
        ) as exc:
            last_error = str(exc) or exc.__class__.__name__

            if attempt < max_retries:
                delay = (
                    RETRY_DELAYS[attempt]
                    if attempt < len(RETRY_DELAYS)
                    else RETRY_DELAYS[-1]
                )
                time.sleep(delay)

    raise RuntimeError(f"翻译失败，已重试 {max_retries} 次：{last_error}")


def sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def load_cache(cache_path: Path) -> dict:
    if cache_path.is_file():
        try:
            return json.loads(cache_path.read_text("utf-8"))
        except Exception:
            return {}
    return {}


def save_cache(cache_path: Path, data: dict) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )