# ui_style.py
# 全局 QSS 样式，三个子窗口 + 入口窗口共用

GLOBAL_QSS = """
QWidget {
    background-color: #f5f6f8;
    color: #1f2328;
    font-family: "Microsoft YaHei", "Segoe UI", "PingFang SC", sans-serif;
    font-size: 13px;
}

QLabel#TitleLabel {
    font-size: 18px;
    font-weight: 600;
    color: #1f2328;
    padding: 4px 0;
}

QLabel#SubTitleLabel {
    font-size: 12px;
    color: #6b7280;
}

QLabel#FileLabel {
    background-color: #ffffff;
    border: 1px solid #d0d7de;
    border-radius: 6px;
    padding: 8px 10px;
    color: #374151;
}

QPushButton {
    background-color: #ffffff;
    border: 1px solid #d0d7de;
    border-radius: 6px;
    padding: 8px 16px;
    color: #1f2328;
}

QPushButton:hover {
    background-color: #f0f3f6;
    border-color: #9ca3af;
}

QPushButton:pressed {
    background-color: #e5e7eb;
}

QPushButton:disabled {
    background-color: #f3f4f6;
    color: #9ca3af;
    border-color: #e5e7eb;
}

QPushButton#PrimaryButton {
    background-color: #2563eb;
    border-color: #2563eb;
    color: #ffffff;
    font-weight: 600;
}

QPushButton#PrimaryButton:hover {
    background-color: #1d4ed8;
    border-color: #1d4ed8;
}

QPushButton#PrimaryButton:disabled {
    background-color: #93c5fd;
    border-color: #93c5fd;
    color: #ffffff;
}

QPushButton#DangerButton {
    background-color: #ffffff;
    border-color: #fca5a5;
    color: #b91c1c;
}

QPushButton#DangerButton:hover {
    background-color: #fef2f2;
    border-color: #ef4444;
}

QPushButton#DangerButton:disabled {
    background-color: #f3f4f6;
    border-color: #e5e7eb;
    color: #9ca3af;
}

QTextEdit {
    background-color: #ffffff;
    border: 1px solid #d0d7de;
    border-radius: 6px;
    padding: 8px;
    font-family: Consolas, "Courier New", monospace;
    font-size: 12px;
    color: #374151;
}

QProgressBar {
    background-color: #e5e7eb;
    border: none;
    border-radius: 4px;
    height: 8px;
    text-align: center;
    color: transparent;
}

QProgressBar::chunk {
    background-color: #2563eb;
    border-radius: 4px;
}

QGroupBox {
    background-color: #ffffff;
    border: 1px solid #d0d7de;
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 12px;
    font-weight: 600;
    color: #374151;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #6b7280;
}

QLineEdit {
    background-color: #ffffff;
    border: 1px solid #d0d7de;
    border-radius: 6px;
    padding: 6px 8px;
    color: #1f2328;
}

QLineEdit:focus {
    border-color: #2563eb;
}

QComboBox {
    background-color: #ffffff;
    border: 1px solid #d0d7de;
    border-radius: 6px;
    padding: 6px 8px;
    color: #1f2328;
}

QComboBox:focus {
    border-color: #2563eb;
}
"""
import sys
from pathlib import Path

from PySide6.QtGui import QIcon


def app_icon() -> QIcon:
    """
    兼容两种运行方式：
    1. 直接 python app/main.py
    2. PyInstaller 打包后 sys._MEIPASS
    """
    base = getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)
    icon_path = Path(base) / "assets" / "app.ico"
    if icon_path.exists():
        return QIcon(str(icon_path))
    return QIcon()