import logging
import posixpath
import re
import zipfile
from pathlib import Path

from lxml import etree
from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from translator_core import (
    MAX_CHARS,
    MAX_RETRIES,
    check_ollama_alive,
    normalize_text,
    split_paragraph,
    translate_with_retry,
)
from ui_style import GLOBAL_QSS, app_icon

logger = logging.getLogger(__name__)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

NOTE_SKIP_TYPES = {
    "separator",
    "continuationSeparator",
    "continuationNotice",
}

FOOTNOTES = "word/footnotes.xml"
ENDNOTES = "word/endnotes.xml"
DOCUMENT_XML = "word/document.xml"
DOCUMENT_RELS = "word/_rels/document.xml.rels"


def w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


def normalize_paragraph(text: str) -> str:
    return normalize_text(text)


def paragraph_text(p) -> str:
    return "".join(t.text or "" for t in p.findall(f".//{w('t')}"))


def is_pure_page_number_paragraph(p) -> bool:
    text = normalize_paragraph(paragraph_text(p))
    if not text:
        return True

    without_digits = re.sub(r"\d+", "", text)
    stripped = re.sub(r"[\s\-–—_/·.,:;]", "", without_digits)
    return stripped == ""


def has_page_number_field(p) -> bool:
    instr = " ".join(
        node.text or ""
        for node in p.findall(f".//{w('instrText')}")
    ).upper()

    return "PAGE" in instr


def set_paragraph_text_keep_inline(p, translated: str) -> None:
    ts = p.findall(f".//{w('t')}")

    if not ts:
        run = etree.SubElement(p, w("r"))
        t = etree.SubElement(run, w("t"))
        t.text = translated
        t.set(XML_SPACE, "preserve")
        return

    ts[0].text = translated
    ts[0].set(XML_SPACE, "preserve")
    for t in ts[1:]:
        t.text = ""


def can_translate_hf_paragraph(p) -> bool:
    if is_pure_page_number_paragraph(p):
        return False
    if has_page_number_field(p):
        return False
    return True


def parse_xml_bytes(data: bytes):
    return etree.fromstring(data)


def serialize_xml(root) -> bytes:
    return etree.tostring(
        root,
        xml_declaration=True,
        encoding="UTF-8",
        standalone=True,
    )


def resolve_zip_target(base_dir: str, target: str) -> str:
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))

    return posixpath.normpath(
        posixpath.join(base_dir.rstrip("/"), target)
    )


def safe_output_path(input_path: Path, suffix: str) -> Path:
    candidate = input_path.with_name(input_path.stem + suffix)
    try:
        candidate.parent.mkdir(parents=True, exist_ok=True)
        probe = candidate.parent / ".write_test"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
        return candidate
    except Exception:
        fallback_dir = Path.home() / "Documents" / "DocTransSuite"
        fallback_dir.mkdir(parents=True, exist_ok=True)
        return fallback_dir / (input_path.stem + suffix)


def collect_document_paragraphs(root):
    body = root.find(w("body"))
    paragraphs = []
    skipped = 0

    def add_p(p):
        if normalize_paragraph(paragraph_text(p)):
            paragraphs.append(p)

    for child in body:
        if child.tag == w("p"):
            add_p(child)

        elif child.tag == w("tbl"):
            merged = False
            for tc in child.findall(f".//{w('tc')}"):
                tc_pr = tc.find(w("tcPr"))
                if tc_pr is not None:
                    if tc_pr.find(w("gridSpan")) is not None:
                        merged = True
                    if tc_pr.find(w("vMerge")) is not None:
                        merged = True

            nested = bool(child.findall(f".//{w('tbl')}"))

            if merged or nested:
                skipped += 1
                continue

            for tc in child.findall(f".//{w('tc')}"):
                for p in tc.findall(w("p")):
                    add_p(p)

    return paragraphs, skipped


def find_header_footer_parts(z):
    if DOCUMENT_RELS not in z.namelist():
        return []

    root = parse_xml_bytes(z.read(DOCUMENT_RELS))
    result = []

    for rel in root:
        rel_type = rel.get("Type", "") or ""
        target = rel.get("Target", "") or ""

        if not (
            rel_type.endswith("/header")
            or rel_type.endswith("/footer")
        ):
            continue

        part = resolve_zip_target("word", target)
        if part in z.namelist():
            result.append(part)
        else:
            logger.warning(
                "页眉页脚关系指向不存在的部件: %s", part
            )

    return sorted(set(result))


def collect_header_footer_paragraphs(root):
    paragraphs = []
    skipped_page = 0
    skipped_complex = 0

    for p in root.findall(f".//{w('p')}"):
        if not normalize_paragraph(paragraph_text(p)):
            continue

        if is_pure_page_number_paragraph(p):
            skipped_page += 1
            continue

        if has_page_number_field(p):
            skipped_complex += 1
            continue

        paragraphs.append(p)

    return paragraphs, skipped_page, skipped_complex


def is_note_separator(element) -> bool:
    return element.get(w("type")) in NOTE_SKIP_TYPES


def collect_note_paragraphs(root, kind: str):
    paragraphs = []

    for note in root.findall(w(kind)):
        if is_note_separator(note):
            continue

        for p in note.findall(w("p")):
            if normalize_paragraph(paragraph_text(p)):
                paragraphs.append(p)

    return paragraphs


def collect_all_note_tasks(input_path: Path):
    items = []
    counts = {"footnote": 0, "endnote": 0}

    with zipfile.ZipFile(input_path, "r") as z:
        for file_name, kind in (
            (FOOTNOTES, "footnote"),
            (ENDNOTES, "endnote"),
        ):
            if file_name not in z.namelist():
                continue

            root = parse_xml_bytes(z.read(file_name))
            for index, p in enumerate(
                collect_note_paragraphs(root, kind)
            ):
                text = normalize_paragraph(paragraph_text(p))
                items.append({
                    "file": file_name,
                    "kind": kind,
                    "index": index,
                    "p": p,
                    "text": text,
                })
                counts[kind] += 1

    return items, counts


def build_output(
    input_path: Path,
    output_path: Path,
    document_xml: bytes,
    header_footer_updates: dict,
    note_updates: dict,
) -> None:
    final_temp = output_path.with_name(output_path.name + ".final")

    try:
        with zipfile.ZipFile(input_path, "r") as zin:
            with zipfile.ZipFile(
                final_temp, "w", zipfile.ZIP_DEFLATED
            ) as zout:
                for item in zin.infolist():
                    data = zin.read(item.filename)

                    if item.filename == DOCUMENT_XML:
                        data = document_xml
                    elif item.filename in header_footer_updates:
                        data = header_footer_updates[item.filename]
                    elif item.filename in note_updates:
                        data = note_updates[item.filename]

                    zout.writestr(item, data)

        if output_path.exists():
            output_path.unlink()

        final_temp.replace(output_path)
    except PermissionError as exc:
        raise RuntimeError(
            f"无法写入输出目录：{output_path.parent}，"
            "请将文件复制到可写目录再翻译。"
        ) from exc
    finally:
        if final_temp.exists():
            try:
                final_temp.unlink()
            except Exception:
                pass


class TranslateWorker(QThread):
    progress = Signal(str)
    progress_value = Signal(int)
    succeeded = Signal(str)
    cancelled = Signal()
    failed = Signal(str)

    def __init__(self, input_path: Path) -> None:
        super().__init__()
        self.input_path = input_path
        self._cancel_requested = False

    def request_cancel(self) -> None:
        self._cancel_requested = True

    def run(self) -> None:
        try:
            output_path = safe_output_path(
                self.input_path, "_zh.docx"
            )

            with zipfile.ZipFile(self.input_path, "r") as z:
                if DOCUMENT_XML not in z.namelist():
                    self.failed.emit("原始文件缺少 word/document.xml")
                    return

                document_root = parse_xml_bytes(
                    z.read(DOCUMENT_XML)
                )

                hf_parts = find_header_footer_parts(z)
                hf_roots = {
                    part: parse_xml_bytes(z.read(part))
                    for part in hf_parts
                }

            body_paragraphs, skipped_tables = (
                collect_document_paragraphs(document_root)
            )

            hf_paragraphs = []
            skipped_page = 0
            skipped_complex = 0

            for part, root in hf_roots.items():
                ps, sp, sc = collect_header_footer_paragraphs(root)
                hf_paragraphs.extend(ps)
                skipped_page += sp
                skipped_complex += sc

            note_items, note_counts = collect_all_note_tasks(
                self.input_path
            )

            self.progress.emit(
                f"发现页眉页脚部件 {len(hf_parts)} 个："
                + ", ".join(hf_parts)
            )

            for _ in range(skipped_tables):
                self.progress.emit(
                    "有合并或嵌套表格，对应表格已跳过。"
                )

            if skipped_page:
                self.progress.emit(
                    f"{skipped_page} 个纯页码段落保留原样。"
                )

            if skipped_complex:
                self.progress.emit(
                    f"{skipped_complex} 个含页码域的页眉页脚段落暂不处理。"
                )

            if note_counts["footnote"]:
                self.progress.emit(
                    f"脚注段落 {note_counts['footnote']} 个待翻译。"
                )

            if note_counts["endnote"]:
                self.progress.emit(
                    f"尾注段落 {note_counts['endnote']} 个待翻译。"
                )

            tasks = []

            for p in body_paragraphs:
                for chunk in split_paragraph(
                    paragraph_text(p),
                    max_chars=MAX_CHARS,
                ):
                    tasks.append(("body", p, chunk))

            for p in hf_paragraphs:
                for chunk in split_paragraph(
                    paragraph_text(p),
                    max_chars=MAX_CHARS,
                ):
                    tasks.append(("hf", p, chunk))

            for item in note_items:
                tasks.append(("note", item, item["text"]))

            if not tasks:
                self.failed.emit("文档中没有可翻译的文字。")
                return

            total_tasks = len(tasks)
            self.progress.emit(
                f"正文 {len(body_paragraphs)} 段；"
                f"页眉页脚待译 {len(hf_paragraphs)} 段；"
                f"脚注尾注 {len(note_items)} 段。"
            )
            self.progress.emit(
                f"共分成 {total_tasks} 个翻译块。"
            )
            self.progress_value.emit(0)

            body_results = {}
            hf_results = {}
            note_result_map = {}

            for index, (kind, container, chunk) in enumerate(
                tasks, start=1
            ):
                if self._cancel_requested:
                    self.cancelled.emit()
                    return

                self.progress.emit(
                    f"正在翻译第 {index}/{total_tasks} 块……"
                )

                try:
                    result = translate_with_retry(
                        chunk,
                        max_retries=MAX_RETRIES,
                    )
                except Exception as exc:
                    self.failed.emit(
                        f"第 {index} 块重试后仍失败：{exc}"
                    )
                    return

                if self._cancel_requested:
                    self.cancelled.emit()
                    return

                if kind == "body":
                    body_results.setdefault(
                        id(container), []
                    ).append(result)
                elif kind == "hf":
                    hf_results.setdefault(
                        id(container), []
                    ).append(result)
                else:
                    note_result_map[
                        (container["file"], container["index"])
                    ] = result

                self.progress_value.emit(
                    int(index * 100 / total_tasks)
                )

            if self._cancel_requested:
                self.cancelled.emit()
                return

            for p in body_paragraphs:
                translated = "".join(
                    body_results.get(id(p), [])
                ).strip()
                if translated:
                    set_paragraph_text_keep_inline(p, translated)

            written_hf = 0
            for p in hf_paragraphs:
                translated = "".join(
                    hf_results.get(id(p), [])
                ).strip()

                if translated and can_translate_hf_paragraph(p):
                    set_paragraph_text_keep_inline(p, translated)
                    written_hf += 1

            self.progress.emit(
                f"页眉页脚实际写回 {written_hf} 段。"
            )

            for part, root in hf_roots.items():
                preview = [
                    paragraph_text(p)
                    for p in root.findall(f".//{w('p')}")
                ]
                self.progress.emit(
                    f"[页眉页脚最终检查] {part}: {preview[:3]}"
                )

            if len(note_result_map) != len(note_items):
                self.failed.emit(
                    f"脚注数量异常：原文 {len(note_items)}，"
                    f"译文 {len(note_result_map)}。"
                )
                return

            note_updates = {}

            with zipfile.ZipFile(self.input_path, "r") as z:
                for file_name, kind in (
                    (FOOTNOTES, "footnote"),
                    (ENDNOTES, "endnote"),
                ):
                    group = [
                        item
                        for item in note_items
                        if item["file"] == file_name
                    ]

                    if not group:
                        continue

                    root = parse_xml_bytes(z.read(file_name))
                    ps = collect_note_paragraphs(root, kind)

                    if len(ps) != len(group):
                        self.failed.emit(
                            f"{file_name} 写回数量不一致。"
                        )
                        return

                    for p, item in zip(ps, group):
                        result = note_result_map.get(
                            (item["file"], item["index"])
                        )
                        if result:
                            set_paragraph_text_keep_inline(p, result)

                    note_updates[file_name] = serialize_xml(root)

            header_footer_updates = {
                part: serialize_xml(root)
                for part, root in hf_roots.items()
            }

            self.progress.emit(
                "正在按原始 DOCX 结构组装最终文件……"
            )

            build_output(
                self.input_path,
                output_path,
                serialize_xml(document_root),
                header_footer_updates,
                note_updates,
            )

            self.progress.emit(
                "最终文件已写出，脚注引用、页码与原始部件保留。"
            )
            self.succeeded.emit(str(output_path))

        except Exception as exc:
            self.failed.emit(str(exc))


class MainWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DOCX 翻译")
        self.resize(760, 620)
        self.setStyleSheet(GLOBAL_QSS)
        self.setWindowIcon(app_icon())

        self.selected_path: Path | None = None
        self.worker: TranslateWorker | None = None

        title = QLabel("DOCX 英译中")
        title.setObjectName("TitleLabel")
        subtitle = QLabel("保留页眉、页脚、脚注、尾注结构，输出 _zh.docx")
        subtitle.setObjectName("SubTitleLabel")

        self.file_label = QLabel("尚未选择文件")
        self.file_label.setObjectName("FileLabel")
        self.file_label.setWordWrap(True)

        self.choose_button = QPushButton("选择 DOCX 文件")
        self.start_button = QPushButton("开始翻译")
        self.start_button.setObjectName("PrimaryButton")
        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("DangerButton")

        self.start_button.setEnabled(False)
        self.cancel_button.setEnabled(False)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)

        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("日志会显示在这里……")

        button_layout = QHBoxLayout()
        button_layout.addWidget(self.choose_button)
        button_layout.addWidget(self.start_button)
        button_layout.addWidget(self.cancel_button)
        button_layout.addStretch()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addWidget(self.file_label)
        layout.addLayout(button_layout)
        layout.addWidget(self.progress_bar)
        layout.addWidget(self.log_view, 1)

        self.choose_button.clicked.connect(self.choose_file)
        self.start_button.clicked.connect(self.start_translation)
        self.cancel_button.clicked.connect(self.cancel_translation)

    def log(self, message: str) -> None:
        self.log_view.append(message)

    def set_running_state(self, running: bool) -> None:
        self.choose_button.setEnabled(not running)
        self.start_button.setEnabled(
            not running and self.selected_path is not None
        )
        self.cancel_button.setEnabled(running)
        if running:
            self.progress_bar.setValue(0)

    def choose_file(self) -> None:
        file_name, _ = QFileDialog.getOpenFileName(
            self,
            "选择英文 DOCX",
            "",
            "Word 文档 (*.docx)",
        )
        if not file_name:
            return

        path = Path(file_name)
        if not path.is_file():
            QMessageBox.warning(
                self, "文件无效", "选择的路径不是有效文件。"
            )
            return

        try:
            with zipfile.ZipFile(path, "r") as z:
                document_root = parse_xml_bytes(
                    z.read(DOCUMENT_XML)
                )
                body, skipped = collect_document_paragraphs(
                    document_root
                )

                hf_parts = find_header_footer_parts(z)
                hf_count = 0

                for part in hf_parts:
                    root = parse_xml_bytes(z.read(part))
                    ps, _, _ = collect_header_footer_paragraphs(root)
                    hf_count += len(ps)

            notes, note_counts = collect_all_note_tasks(path)

            if not body and not hf_count and not notes:
                QMessageBox.warning(
                    self,
                    "没有可翻译内容",
                    "这个 Word 文档中没有可翻译的文字。",
                )
                return
        except Exception as exc:
            QMessageBox.critical(self, "读取失败", str(exc))
            return

        self.selected_path = path
        self.file_label.setText(f"已选择：{path}")
        self.set_running_state(False)

        self.log(f"已选择文件：正文 {len(body)} 段。")
        self.log(f"页眉页脚可译 {hf_count} 段。")
        self.log(
            f"脚注 {note_counts['footnote']} 个、"
            f"尾注 {note_counts['endnote']} 个。"
        )

        if skipped:
            self.log("含合并或嵌套表格，对应表格将跳过。")

    def start_translation(self) -> None:
        if self.selected_path is None:
            return

        ok, msg = check_ollama_alive()
        if not ok:
            QMessageBox.critical(self, "Ollama 未就绪", msg)
            self.log(f"预检失败：{msg}")
            return

        output_path = safe_output_path(
            self.selected_path, "_zh.docx"
        )

        if output_path.exists():
            answer = QMessageBox.question(
                self,
                "确认覆盖",
                f"目标文件已经存在：\n{output_path}\n\n是否覆盖？",
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.log("已取消，原有文件保留。")
                return

        self.set_running_state(True)
        self.log("启动后台翻译线程……")

        self.worker = TranslateWorker(self.selected_path)
        self.worker.progress.connect(self.log)
        self.worker.progress_value.connect(self.progress_bar.setValue)
        self.worker.succeeded.connect(self.on_success)
        self.worker.cancelled.connect(self.on_cancelled)
        self.worker.failed.connect(self.on_failed)
        self.worker.start()

    def cancel_translation(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            self.cancel_button.setEnabled(False)
            self.log("正在请求取消，当前翻译块结束后停止……")
            self.worker.request_cancel()

    def on_success(self, output_path: str) -> None:
        self.progress_bar.setValue(100)
        self.log(f"翻译完成：{output_path}")
        self.set_running_state(False)
        QMessageBox.information(
            self,
            "完成",
            f"翻译完成：\n{output_path}",
        )

    def on_cancelled(self) -> None:
        self.log("翻译已取消，未写出不完整结果。")
        self.set_running_state(False)

    def on_failed(self, error: str) -> None:
        self.log(f"失败：{error}")
        self.set_running_state(False)
        QMessageBox.critical(self, "翻译失败", error)


if __name__ == "__main__":
    app = QApplication([])
    window = MainWindow()
    window.show()
    app.exec()