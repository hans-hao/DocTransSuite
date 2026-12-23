import csv
import json
import re
from pathlib import Path

import pymupdf
import requests
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

from pdf_ocr_engine import PdfOcrEngine
from pdf_layout import build_layouts

try:
    from translator_core import (
        MAX_CHARS,
        SYSTEM_PROMPT,
        load_cache,
        save_cache,
        sha1,
        translate_with_retry,
    )
except Exception:
    translate_with_retry = None
    SYSTEM_PROMPT = ""
    MAX_CHARS = 1200

    def sha1(text: str) -> str:
        import hashlib
        return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]

    def load_cache(cache_path: Path):
        if cache_path.is_file():
            try:
                return json.loads(cache_path.read_text("utf-8"))
            except Exception:
                return {}
        return {}

    def save_cache(cache_path: Path, data):
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


# ===================== 内部常量正则 =====================
PAGE_NO_RE = re.compile(r"^\d+(\s*[-–—.]\s*\d+)*$")
DOC_CODE_RE = re.compile(
    r"\b(ATP|ADP|MCTP|MCWP|MCRP|AR|JP|TC|FM)\b",
    re.IGNORECASE,
)
SENT_END = ".!?:;\"')]。！？：；"
CONTINUE_WORDS = (
    "to ", "and ", "or ", "of ", "in ", "the ", "for ", "with ",
    "a ", "an ", "that ", "which ", "as ", "by ", "on ", "at ",
    "from ", "their ", "its ", "this ", "these ", "those ", "is ",
    "are ", "was ", "were ", "may ", "can ",
)

# 缓存写盘计数器：每 10 块写一次，降低 IO 频率但不影响译文
_SEGMENT_COUNTER = 0


def is_page_number(text: str) -> bool:
    return bool(PAGE_NO_RE.match(text.strip()))


def is_doc_code(text: str) -> bool:
    return bool(DOC_CODE_RE.search(text))


def clean_punct(text: str) -> str:
    return text.strip().strip("+|·•-—–,;: 　").strip()


# --------------------------
# 【预留接口：术语库整套函数，默认关闭，后期启用】
# --------------------------
def load_glossary(glossary_path: Path):
    if not glossary_path.exists():
        return []
    raw = json.loads(glossary_path.read_text("utf-8"))
    items = []
    for row in raw:
        en = row.get("en", "").strip()
        zh = row.get("zh", "").strip()
        note = row.get("note", "").strip()
        if en and zh:
            items.append({"en": en, "zh": zh, "note": note})
    return items


def term_pattern(term: str):
    parts = re.split(r"[\s\-]+", term)
    return r"[\s\-]*".join(re.escape(p) for p in parts if p)


def select_relevant_glossary(text: str, glossary, limit: int):
    hits = []
    for item in glossary:
        en = item["en"]
        if re.search(term_pattern(en), text, re.IGNORECASE):
            hits.append((len(en), item))
    hits.sort(reverse=True)
    return [it for _, it in hits[:limit]]


def build_system_prompt_with_glossary(relevant_terms):
    term_block = "\n".join(
        f"- {it['en']} => {it['zh']} 【{it['note']}】"
        for it in relevant_terms
    )
    prompt = f"""你是专业技术/军事文档翻译专家，将英文翻译成通顺规范简体中文。
翻译参考术语：
{term_block if term_block else "- 当前段落无指定参考术语，使用行业通用译法"}

硬性约束：
1. 只输出译文正文，不要解释、不要输出英文原文。
2. 保留段落编号(3-xx.)、出版物编号ATP/ADP/JP、各类缩写UO、C2、BCT、DSCA等。
3. 保留原文列表符号•，不把多条要点揉合成大段。
4. 译文语句通顺，符合中文公文文风，禁止生硬逐字直译。
5. 长句合理拆分为中文习惯句式，不编造信息，不漏译语义。
"""
    return prompt


def check_terminology_warning(orig_text: str, trans_text: str, glossary):
    warn_list = []
    for item in glossary:
        en_term = item["en"]
        zh_std = item["zh"]
        if re.search(term_pattern(en_term), orig_text, re.IGNORECASE):
            if zh_std not in trans_text:
                warn_list.append({
                    "en_term": en_term,
                    "zh_standard": zh_std,
                    "source_text": orig_text[:120],
                })
    return warn_list


def export_proofread_csv(out_csv_path: Path, proof_records):
    with open(out_csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["en_term", "zh_standard", "source_text"],
        )
        writer.writeheader()
        writer.writerows(proof_records)


# --------------------------
# Prompt：强化军事版（当前生效）
# --------------------------
def build_simple_prompt() -> str:
    return SYSTEM_PROMPT


def split_chunks(text: str, max_chars: int):
    sentences = re.split(r"(?<=[.!?;:])\s+", text)
    chunks = []
    current = ""
    for sent in sentences:
        sent = sent.strip()
        if not sent:
            continue
        if len(current) + len(sent) + 1 <= max_chars:
            current = f"{current} {sent}".strip()
            continue
        if current:
            chunks.append(current)
            current = ""
        while len(sent) > max_chars:
            chunks.append(sent[:max_chars])
            sent = sent[max_chars:]
        current = sent
    if current:
        chunks.append(current)
    return chunks


def call_ollama(
    ollama_cfg: dict,
    system_prompt: str,
    user_text: str,
    retries: int = 3,
):
    url = ollama_cfg["url"]
    model = ollama_cfg["model"]
    temperature = ollama_cfg["temperature"]
    num_predict = ollama_cfg["num_predict"]
    last_err = None
    for _ in range(1, retries + 1):
        try:
            full_prompt = (
                system_prompt + "\n【英文原文】\n" + user_text
            )
            resp = requests.post(
                url,
                json={
                    "model": model,
                    "prompt": full_prompt,
                    "stream": False,
                    "options": {
                        "temperature": temperature,
                        "num_predict": num_predict,
                    },
                },
                timeout=ollama_cfg["timeout"],
            )
            resp.raise_for_status()
            content = (resp.json().get("response") or "").strip()
            if content:
                return content
            last_err = RuntimeError("模型返回空")
        except Exception as e:
            last_err = e
    raise RuntimeError(f"Ollama调用失败 {last_err}")


def translate_segment(
    raw_text: str,
    cache,
    cache_path: Path,
    ollama_cfg: dict,
    max_chars: int,
):
    global _SEGMENT_COUNTER

    raw_text = " ".join(raw_text.split()).strip()
    if not raw_text:
        return ""
    key = "h:" + sha1(raw_text)
    if key in cache:
        return cache[key]

    sys_prompt = build_simple_prompt()
    chunks = split_chunks(raw_text, max_chars)
    out_parts = []
    try:
        for ck in chunks:
            zh_part = call_ollama(ollama_cfg, sys_prompt, ck)
            out_parts.append(zh_part)
    except Exception:
        # Ollama /api/generate 失败时降级到 translator_core 的 /api/chat
        if translate_with_retry is not None:
            out_parts = [translate_with_retry(raw_text)]
        else:
            raise

    zh_result = clean_punct("".join(out_parts))

    if not zh_result and translate_with_retry is not None:
        zh_result = translate_with_retry(raw_text).strip()
    zh_result = clean_punct(zh_result)
    cache[key] = zh_result

    _SEGMENT_COUNTER += 1
    if _SEGMENT_COUNTER % 10 == 0:
        save_cache(cache_path, cache)

    return zh_result


# ============ 通用跨块断句合并 ============
def is_open_ended(text: str) -> bool:
    s = text.rstrip()
    if not s:
        return False
    return s[-1] not in SENT_END


def continues_next(text: str) -> bool:
    s = text.lstrip()
    if not s:
        return False
    if re.match(r"^[a-z,;)]", s):
        return True
    return s.startswith(CONTINUE_WORDS)


def join_text(left: str, right: str) -> str:
    left = left.rstrip()
    right = right.lstrip()
    if left.endswith("-"):
        return left + right
    return f"{left} {right}"


def build_translation_units(layouts):
    flat = []
    for layout in layouts:
        for blk in layout.blocks:
            flat.append((layout.page_index, blk))
    units = []
    i = 0
    while i < len(flat):
        page_idx, blk = flat[i]
        if blk.skip_translation or blk.kind != "body":
            units.append({
                "page": page_idx,
                "kind": blk.kind,
                "text": blk.text.strip(),
                "ids": [blk.block_id],
                "skip": blk.skip_translation,
            })
            i += 1
            continue
        cur_text = blk.text.strip()
        ids = [blk.block_id]
        j = i + 1
        while j < len(flat):
            _, nxt_blk = flat[j]
            if nxt_blk.skip_translation or nxt_blk.kind != "body":
                break
            nxt_txt = nxt_blk.text.strip()
            if is_open_ended(cur_text) and continues_next(nxt_txt):
                cur_text = join_text(cur_text, nxt_txt)
                ids.append(nxt_blk.block_id)
                j += 1
                continue
            break
        units.append({
            "page": page_idx,
            "kind": "body",
            "text": cur_text,
            "ids": ids,
            "skip": False,
        })
        i = j
    return units


def set_run_font(run, size: Pt, bold: bool = False):
    run.font.size = size
    run.font.bold = bold
    run.font.name = "Times New Roman"
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")


def add_page_number_field(paragraph, size: Pt):
    run = paragraph.add_run()
    set_run_font(run, size)
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), " PAGE ")
    paragraph._p.append(field)


def collect_header_footer(
    layouts,
    cache,
    cache_path: Path,
    ollama_cfg: dict,
    max_chars: int,
):
    header_parts = []
    footer_date_parts = []
    footer_code_parts = []
    for layout in layouts:
        for blk in layout.blocks:
            if not blk.skip_translation:
                continue
            txt = " ".join(blk.text.split()).strip()
            if not txt:
                continue
            if blk.kind == "header":
                if txt not in header_parts:
                    header_parts.append(txt)
            elif blk.kind == "footer":
                if is_page_number(txt):
                    continue
                if is_doc_code(txt):
                    if txt not in footer_code_parts:
                        footer_code_parts.append(txt)
                    continue
                if txt not in footer_date_parts:
                    footer_date_parts.append(txt)
    header_zh = (
        translate_segment(
            header_parts[0], cache, cache_path, ollama_cfg, max_chars
        )
        if header_parts
        else ""
    )
    footer_zh_list = [
        translate_segment(p, cache, cache_path, ollama_cfg, max_chars)
        for p in footer_date_parts
    ]
    footer_final = "   ·   ".join(
        x for x in footer_zh_list + footer_code_parts if x
    )
    return header_zh, footer_final


def translate_pdf_to_docx(
    pdf_path: Path,
    out_docx_path: Path,
    cache_path: Path,
    ollama_cfg: dict,
    word_style_cfg: dict,
    max_chars: int = MAX_CHARS,
    allow_overwrite: bool = True,
    progress=None,
) -> tuple[int, int]:
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF文件不存在: {pdf_path}")
    if out_docx_path.exists() and not allow_overwrite:
        raise FileExistsError(
            f"输出文件已存在，禁止覆盖: {out_docx_path}"
        )

    cache = load_cache(cache_path)

    engine = PdfOcrEngine()
    # 把 progress 透传给 OCR，OCR 每页会打日志
    ocr_result = engine.recognize_pdf(pdf_path, progress=progress)
    doc_pdf = pymupdf.open(str(pdf_path))
    pages_data = []
    try:
        for res in ocr_result:
            pg = doc_pdf[res.page_index]
            pages_data.append((res, pg.rect.width, pg.rect.height))
    finally:
        doc_pdf.close()
    layouts = build_layouts(pages_data)

    if progress:
        progress("OCR 完成，开始翻译……")

    header_zh, footer_zh = collect_header_footer(
        layouts, cache, cache_path, ollama_cfg, max_chars
    )
    trans_units = build_translation_units(layouts)

    doc_entries = []
    total = len(trans_units)
    for idx, unit in enumerate(trans_units, start=1):
        if unit["skip"] or not unit["text"]:
            continue
        if progress and idx % 5 == 0:
            progress(f"翻译单元 {idx}/{total}……")
        zh_text = translate_segment(
            unit["text"], cache, cache_path, ollama_cfg, max_chars
        )
        doc_entries.append((unit["page"], unit["kind"], zh_text))

    if not doc_entries:
        raise RuntimeError("没有可翻译的有效文本单元")

    word = Document()
    sec = word.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(2.5)
    sec.bottom_margin = Cm(2.5)
    sec.left_margin = Cm(2.6)
    sec.right_margin = Cm(2.6)

    body_size = Pt(word_style_cfg["body_size"])
    body_indent_pt = Pt(word_style_cfg["body_indent_pt"])
    heading_size = Pt(word_style_cfg["heading_size"])
    hf_size = Pt(word_style_cfg["hf_size"])

    normal_style = word.styles["Normal"]
    normal_style.font.name = "Times New Roman"
    normal_style.font.size = body_size
    normal_style.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    normal_style.paragraph_format.line_spacing = 1.35
    normal_style.paragraph_format.space_after = Pt(6)

    if header_zh:
        hp = sec.header.paragraphs[0]
        hp.text = ""
        hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        set_run_font(hp.add_run(header_zh), hf_size)

    fp = sec.footer.paragraphs[0]
    fp.text = ""
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if footer_zh:
        set_run_font(fp.add_run(footer_zh + "   ·   "), hf_size)
    set_run_font(fp.add_run("第 "), hf_size)
    add_page_number_field(fp, hf_size)
    set_run_font(fp.add_run(" 页"), hf_size)

    current_pg = None
    written_count = 0
    for pg_idx, kind, zh_txt in doc_entries:
        if current_pg is not None and pg_idx != current_pg:
            word.add_page_break()
        current_pg = pg_idx
        txt = zh_txt.strip()
        if not txt:
            continue
        if kind == "heading":
            p = word.add_paragraph()
            p.paragraph_format.space_before = Pt(10)
            p.paragraph_format.space_after = Pt(6)
            p.paragraph_format.first_line_indent = Pt(0)
            set_run_font(p.add_run(txt), heading_size, bold=True)
        else:
            p = word.add_paragraph()
            p.paragraph_format.first_line_indent = body_indent_pt
            set_run_font(p.add_run(txt), body_size)
        written_count += 1

    word.save(str(out_docx_path))

    # 翻译全部结束后统一写一次缓存，保证落盘
    save_cache(cache_path, cache)

    if progress:
        progress("正在校验输出文件……")

    check_doc = Document(str(out_docx_path))
    non_empty_paras = [
        p.text.strip() for p in check_doc.paragraphs if p.text.strip()
    ]
    return written_count, len(non_empty_paras)