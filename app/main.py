import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app_docx import MainWindow as DocxWindow
from app_pdf import MainWindow as PdfWindow
from app_qt import MainWindow as TxtWindow
from ui_style import GLOBAL_QSS, app_icon


class EntryWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DocTransSuite")
        self.resize(420, 340)
        self.setStyleSheet(GLOBAL_QSS)
        self.setWindowIcon(app_icon())

        self.txt_window: TxtWindow | None = None
        self.docx_window: DocxWindow | None = None
        self.pdf_window: PdfWindow | None = None

        title = QLabel("DocTransSuite")
        title.setObjectName("TitleLabel")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        subtitle = QLabel("本地英译中 · TXT / DOCX / PDF")
        subtitle.setObjectName("SubTitleLabel")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.txt_button = QPushButton("TXT 翻译")
        self.docx_button = QPushButton("DOCX 翻译")
        self.pdf_button = QPushButton("PDF 翻译")

        for btn in (self.txt_button, self.docx_button, self.pdf_button):
            btn.setMinimumHeight(44)
            btn.setObjectName("PrimaryButton")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 32, 32, 32)
        layout.setSpacing(14)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addSpacing(8)
        layout.addWidget(self.txt_button)
        layout.addWidget(self.docx_button)
        layout.addWidget(self.pdf_button)
        layout.addStretch()

        self.txt_button.clicked.connect(self.open_txt)
        self.docx_button.clicked.connect(self.open_docx)
        self.pdf_button.clicked.connect(self.open_pdf)

    def open_txt(self) -> None:
        if self.txt_window is None:
            self.txt_window = TxtWindow()
        self.txt_window.show()
        self.txt_window.raise_()
        self.txt_window.activateWindow()

    def open_docx(self) -> None:
        if self.docx_window is None:
            self.docx_window = DocxWindow()
        self.docx_window.show()
        self.docx_window.raise_()
        self.docx_window.activateWindow()

    def open_pdf(self) -> None:
        if self.pdf_window is None:
            self.pdf_window = PdfWindow()
        self.pdf_window.show()
        self.pdf_window.raise_()
        self.pdf_window.activateWindow()


if __name__ == "__main__":
    app = QApplication(sys.argv)

    icon = app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    window = EntryWindow()
    window.show()
    sys.exit(app.exec())