import os
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from pdf_translate import translate_pdf_to_docx
from translator_core import MAX_CHARS, check_ollama_alive
from ui_style import GLOBAL_QSS, app_icon

DEFAULT_OLLAMA_CFG = {
    "url": os.environ.get(
        "DOC_TRANS_OLLAMA_GENERATE_URL",
        "http://127.0.0.1:11434/api/generate",
    ),
    "model": os.environ.get("DOC_TRANS_MODEL", "doc-en-zh"),
    "temperature": 0.1,
    "num_predict": 4096,
    "timeout": 300,
}

WORD_STYLE_CFG = {
    "body_size": 10.5,
    "body_indent_pt": 21.0,
    "heading_size": 11.5,
    "hf_size": 9.0,
}


def user_cache_path() -> Path:
    cache_dir = Path.home() / ".doctranssuite"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / "trans_cache.json"


def safe_output_path(input_path: Path, suffix: str) -> Path:
    """
    优先写在源文件旁边；如果目录不可写，回退到“文档”目录。
    """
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

    def __init__(self, input_path: Path, ollama_cfg: dict) -> None:
        super().__init__()
        self.input_path = input_path
        self.ollama_cfg = ollama_cfg
        self._cancel_requested = False

    def request_cancel(self) -> None:
        self._cancel_requested = True

    def run(self) -> None:
        try:
            output_path = safe_output_path(self.input_path, "_zh.docx")
            cache_path = user_cache_path()

            self.progress.emit("开始 OCR + 翻译，请耐心等待……")

            written, non_empty = translate_pdf_to_docx(
                pdf_path=self.input_path,
                out_docx_path=output_path,
                cache_path=cache_path,
                ollama_cfg=self.ollama_cfg,
                word_style_cfg=WORD_STYLE_CFG,
                max_chars=MAX_CHARS,
                allow_overwrite=True,
                progress=self.progress.emit,
            )

            if self._cancel_requested:
                self.cancelled.emit()
                return

            self.progress_value.emit(100)
            self.progress.emit(
                f"写入段落 {written}，非空段落 {non_empty}。"
            )
            self.succeeded.emit(str(output_path))

        except Exception as exc:
            self.failed.emit(str(exc))


class MainWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PDF 翻译")
        self.resize(760, 680)
        self.setStyleSheet(GLOBAL_QSS)
        self.setWindowIcon(app_icon())

        self.selected_path: Path | None = None
        self.worker: TranslateWorker | None = None

        title = QLabel("PDF 英译中")
        title.setObjectName("TitleLabel")
        subtitle = QLabel("OCR 识别版面 → 翻译 → 输出 _zh.docx")
        subtitle.setObjectName("SubTitleLabel")

        self.file_label = QLabel("尚未选择文件")
        self.file_label.setObjectName("FileLabel")
        self.file_label.setWordWrap(True)

        # ---- 高级设置：默认隐藏 ----
        self.advanced_toggle = QPushButton("显示高级设置")
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.setChecked(False)

        self.cfg_group = QGroupBox("Ollama 配置（高级）")
        cfg_layout = QVBoxLayout(self.cfg_group)

        url_row = QHBoxLayout()
        url_row.addWidget(QLabel("URL:"))
        self.url_edit = QLineEdit(DEFAULT_OLLAMA_CFG["url"])
        url_row.addWidget(self.url_edit, 1)

        model_row = QHBoxLayout()
        model_row.addWidget(QLabel("模型:"))
        self.model_edit = QLineEdit(DEFAULT_OLLAMA_CFG["model"])
        self.model_edit.setReadOnly(True)  # 模型名不可改
        model_row.addWidget(self.model_edit, 1)

        cfg_layout.addLayout(url_row)
        cfg_layout.addLayout(model_row)

        self.cfg_group.setVisible(False)  # 默认隐藏
        self.advanced_toggle.toggled.connect(self._toggle_advanced)

        # ---- 按钮 ----
        self.choose_button = QPushButton("选择 PDF 文件")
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
        self.log_view.setPlaceholderText("OCR 与翻译日志会显示在这里……")

        button_layout = QHBoxLayout()
        button_layout.addWidget(self.choose_button)
        button_layout.addWidget(self.start_button)
        button_layout.addWidget(self.cancel_button)
        button_layout.addStretch()

        bottom_layout = QHBoxLayout()
        bottom_layout.addWidget(self.advanced_toggle)
        bottom_layout.addStretch()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addWidget(self.file_label)
        layout.addWidget(self.cfg_group)
        layout.addLayout(button_layout)
        layout.addWidget(self.progress_bar)
        layout.addWidget(self.log_view, 1)
        layout.addLayout(bottom_layout)

        self.choose_button.clicked.connect(self.choose_file)
        self.start_button.clicked.connect(self.start_translation)
        self.cancel_button.clicked.connect(self.cancel_translation)

    def _toggle_advanced(self, checked: bool) -> None:
        self.cfg_group.setVisible(checked)
        self.advanced_toggle.setText(
            "隐藏高级设置" if checked else "显示高级设置"
        )
        self.url_edit.setEnabled(
            checked and (self.worker is None or not self.worker.isRunning())
        )

    def current_ollama_cfg(self) -> dict:
        cfg = dict(DEFAULT_OLLAMA_CFG)
        cfg["url"] = self.url_edit.text().strip() or cfg["url"]
        cfg["model"] = DEFAULT_OLLAMA_CFG["model"]
        return cfg

    def log(self, message: str) -> None:
        self.log_view.append(message)

    def set_running_state(self, running: bool) -> None:
        self.choose_button.setEnabled(not running)
        self.start_button.setEnabled(
            not running and self.selected_path is not None
        )
        self.cancel_button.setEnabled(running)
        self.advanced_toggle.setEnabled(not running)
        self.url_edit.setEnabled(not running and self.cfg_group.isVisible())
        if running:
            self.progress_bar.setValue(0)

    def choose_file(self) -> None:
        file_name, _ = QFileDialog.getOpenFileName(
            self,
            "选择英文 PDF",
            "",
            "PDF 文件 (*.pdf)",
        )
        if not file_name:
            return

        path = Path(file_name)
        if not path.is_file():
            QMessageBox.warning(
                self, "文件无效", "选择的路径不是有效文件。"
            )
            return

        self.selected_path = path
        self.file_label.setText(f"已选择：{path}")
        self.set_running_state(False)
        self.log(f"已选择文件：{path}")
        self.log("PDF 翻译会先 OCR 再翻译，耗时较长。")

    def start_translation(self) -> None:
        if self.selected_path is None:
            return

        ok, msg = check_ollama_alive()
        if not ok:
            QMessageBox.critical(self, "Ollama 未就绪", msg)
            self.log(f"预检失败：{msg}")
            return

        output_path = safe_output_path(self.selected_path, "_zh.docx")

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

        self.worker = TranslateWorker(
            self.selected_path,
            self.current_ollama_cfg(),
        )
        self.worker.progress.connect(self.log)
        self.worker.progress_value.connect(self.progress_bar.setValue)
        self.worker.succeeded.connect(self.on_success)
        self.worker.cancelled.connect(self.on_cancelled)
        self.worker.failed.connect(self.on_failed)
        self.worker.start()

    def cancel_translation(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            self.cancel_button.setEnabled(False)
            self.log("正在请求取消，当前阶段结束后停止……")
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
        self.log("翻译已取消。")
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