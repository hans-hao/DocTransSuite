from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

import numpy as np
import pymupdf
from rapidocr_onnxruntime import RapidOCR

DEFAULT_DPI = 200
HIGH_DPI = 300
LOW_CONFIDENCE_THRESHOLD = 0.75

_OCR_INSTANCE: RapidOCR | None = None


def _get_ocr() -> RapidOCR:
    global _OCR_INSTANCE
    if _OCR_INSTANCE is None:
        _OCR_INSTANCE = RapidOCR()
    return _OCR_INSTANCE


@dataclass
class OcrLine:
    text: str
    confidence: float
    bbox: tuple[float, float, float, float]
    quad: list[tuple[float, float]]
    dpi: int


@dataclass
class PageOcrResult:
    page_index: int
    dpi_used: int
    lines: list[OcrLine] = field(default_factory=list)
    average_confidence: float = 0.0
    low_confidence: bool = False
    retried_high_dpi: bool = False


class PdfOcrEngine:
    def __init__(
        self,
        default_dpi: int = DEFAULT_DPI,
        high_dpi: int = HIGH_DPI,
        low_confidence_threshold: float = LOW_CONFIDENCE_THRESHOLD,
    ) -> None:
        self.default_dpi = default_dpi
        self.high_dpi = high_dpi
        self.low_confidence_threshold = low_confidence_threshold
        self._ocr = _get_ocr()

    def _render_page_to_array(
        self,
        page: pymupdf.Page,
        dpi: int,
    ) -> np.ndarray:
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        arr = np.frombuffer(
            pix.samples,
            dtype=np.uint8,
        ).reshape(pix.height, pix.width, 3)
        return arr

    def _pixel_quad_to_pdf(
        self,
        page: pymupdf.Page,
        pixel_quad: list[list[float]] | np.ndarray,
        dpi: int,
    ) -> list[tuple[float, float]]:
        scale = 72.0 / dpi
        points: list[tuple[float, float]] = []
        for x, y in pixel_quad:
            rect_point = pymupdf.Point(
                float(x) * scale,
                float(y) * scale,
            )
            final_point = rect_point * page.derotation_matrix
            points.append((final_point.x, final_point.y))
        return points

    def _run_ocr_on_image(
        self,
        page: pymupdf.Page,
        image: np.ndarray,
        dpi: int,
    ) -> list[OcrLine]:
        result, _elapse = self._ocr(image)

        lines: list[OcrLine] = []
        if not result:
            return lines

        for item in result:
            box, text, score = item
            text = (text or "").strip()
            if not text:
                continue

            quad = self._pixel_quad_to_pdf(page, box, dpi)
            xs = [p[0] for p in quad]
            ys = [p[1] for p in quad]
            bbox = (min(xs), min(ys), max(xs), max(ys))

            try:
                confidence = float(score)
            except (TypeError, ValueError):
                confidence = 0.0

            lines.append(
                OcrLine(
                    text=text,
                    confidence=confidence,
                    bbox=bbox,
                    quad=quad,
                    dpi=dpi,
                )
            )

        return lines

    def recognize_page(
        self,
        page: pymupdf.Page,
        progress: Callable[[str], None] | None = None,
    ) -> PageOcrResult:
        image = self._render_page_to_array(page, self.default_dpi)
        lines = self._run_ocr_on_image(page, image, self.default_dpi)
        del image

        avg = 0.0
        low = False
        retried = False

        if lines:
            avg = sum(line.confidence for line in lines) / len(lines)
            low = avg < self.low_confidence_threshold

        if low or not lines:
            if progress:
                progress(
                    f"第 {page.number + 1} 页默认 DPI="
                    f"{self.default_dpi} 结果不理想，尝试 "
                    f"{self.high_dpi} DPI……"
                )

            high_image = self._render_page_to_array(page, self.high_dpi)
            high_lines = self._run_ocr_on_image(
                page, high_image, self.high_dpi
            )
            del high_image

            retried = True

            if high_lines:
                high_avg = sum(
                    line.confidence for line in high_lines
                ) / len(high_lines)
                if high_avg >= avg or not lines:
                    lines = high_lines
                    avg = high_avg
                    low = high_avg < self.low_confidence_threshold
                else:
                    low = avg < self.low_confidence_threshold
            else:
                low = True

        return PageOcrResult(
            page_index=page.number,
            dpi_used=lines[0].dpi if lines else self.default_dpi,
            lines=lines,
            average_confidence=avg,
            low_confidence=low,
            retried_high_dpi=retried,
        )

    def iter_recognize_pdf(
        self,
        pdf_path: Path,
        progress: Callable[[str], None] | None = None,
    ) -> Iterator[PageOcrResult]:
        path = Path(pdf_path)
        if not path.is_file():
            raise FileNotFoundError(f"找不到 PDF：{path}")

        doc = pymupdf.open(path)
        try:
            if doc.needs_pass:
                raise RuntimeError(
                    "PDF 需要打开密码；请先解除打开密码，"
                    "权限限制不能绕过。"
                )

            for page in doc:
                if progress:
                    progress(
                        f"正在 OCR 第 {page.number + 1}/{len(doc)} 页"
                    )
                yield self.recognize_page(page, progress)
        finally:
            doc.close()

    def recognize_pdf(
        self,
        pdf_path: Path,
        progress: Callable[[str], None] | None = None,
    ) -> list[PageOcrResult]:
        return list(self.iter_recognize_pdf(pdf_path, progress))