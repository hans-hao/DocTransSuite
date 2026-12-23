import re
from pathlib import Path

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
    split_paragraph,
    translate_with_retry,
)
from ui_style import GLOBAL_QSS, app_icon


def read_text_smart(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gbk", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def split_txt_into_blocks(text: str) -> list[str]:
    paragraphs = [
        paragraph.strip()
        for paragraph in re.split(r"\n\s*\n", text)
        if paragraph.strip()
    ]

    blocks = []
    for paragraph in paragraphs:
        lines = [
            ln.strip()
            for ln in paragraph.splitlines()
            if ln.strip()
        ]
        for line in lines:
            blocks.extend(split_paragraph(line))
    return blocks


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
        temp_path = None

        try:
            output_path = safe_output_path(self.input_path, "_zh.txt")
            temp_path = output_path.with_name(
                f"{output_path.name}.tmp"
            )

            source_text = read_text_smart(self.input_path)
            blocks = split_txt_into_blocks(source_text)

            if not blocks:
                self.failed.emit("TXT 文件中没有可翻译的文字。")
                return

            total = len(blocks)
            self.progress.emit(
                f"共分成 {total} 个翻译块，"
                f"每块上限 {MAX_CHARS} 字符。"
            )
            self.progress_value.emit(0)

            translated_blocks = []

            for index, block in enumerate(blocks, start=1):
                if self._cancel_requested:
                    self.cancelled.emit()
                    return

                self.progress.emit(
                    f"正在翻译第 {index}/{total} 块……"
                )

                try:
                    result = translate_with_retry(
                        block,
                        max_retries=MAX_RETRIES,
                    )
                except Exception as exc:
                    self.failed.emit(
                        f"第 {index} 块翻译失败：{exc}"
                    )
                    return

                if self._cancel_requested:
                    self.cancelled.emit()
                    return

                translated_blocks.append(result)
                self.progress_value.emit(
                    int(index * 100 / total)
                )

            self.progress.emit("正在写入临时文件……")

            output_text = "\n\n".join(translated_blocks)
            temp_path.write_text(output_text, encoding="utf-8")

            checked = temp_path.read_text(encoding="utf-8").strip()
            if not checked:
                raise RuntimeError("临时输出文件校验失败：内容为空。")

            if output_path.exists():
                output_path.unlink()

            temp_path.replace(output_path)
            temp_path = None

            self.progress.emit("翻译完成，临时文件已替换为最终文件。")
            self.succeeded.emit(str(output_path))

        except Exception as exc:
            self.failed.emit(str(exc))

        finally:
            if temp_path is not None and temp_path.exists():
                try:
                    temp_path.unlink()
                except Exception:
                    pass


class MainWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("TXT 翻译")
        self.resize(760, 620)
        self.setStyleSheet(GLOBAL_QSS)
        self.setWindowIcon(app_icon())

        self.selected_path: Path | None = None
        self.worker: TranslateWorker | None = None

        title = QLabel("TXT 英译中")
        title.setObjectName("TitleLabel")
        subtitle = QLabel("选择英文 TXT，自动输出 _zh.txt")
        subtitle.setObjectName("SubTitleLabel")

        self.file_label = QLabel("尚未选择文件")
        self.file_label.setObjectName("FileLabel")
        self.file_label.setWordWrap(True)

        self.choose_button = QPushButton("选择 TXT 文件")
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
            "选择英文 TXT",
            "",
            "文本文件 (*.txt)",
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
            blocks = split_txt_into_blocks(read_text_smart(path))
            if not blocks:
                QMessageBox.warning(
                    self,
                    "没有可翻译内容",
                    "这个 TXT 文件中没有可翻译的文字。",
                )
                return
        except Exception as exc:
            QMessageBox.critical(self, "读取失败", str(exc))
            return

        self.selected_path = path
        self.file_label.setText(f"已选择：{path}")
        self.set_running_state(False)
        self.log(f"已选择文件：{path}")
        self.log(f"预计分成 {len(blocks)} 个翻译块。")

    def start_translation(self) -> None:
        if self.selected_path is None:
            return

        ok, msg = check_ollama_alive()
        if not ok:
            QMessageBox.critical(self, "Ollama 未就绪", msg)
            self.log(f"预检失败：{msg}")
            return

        output_path = safe_output_path(self.selected_path, "_zh.txt")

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