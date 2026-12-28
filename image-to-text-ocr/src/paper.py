"""A sheet of paper lying on a table: cut out of the photo and straightened. Around a receipt Tesseract sees the grain of the
table and the shadows, and often gives up on the whole page."""
from __future__ import annotations

import re

import cv2
import numpy as np
from PIL import Image

from .contrast import LONG_SIDE, at_most, darker

WIDTH = 1000        # pixels for the width of the paper: letters of a receipt are then as high as Tesseract likes them


def find_paper(img: Image.Image) -> np.ndarray | None:
    """Corners of the largest light sheet: top left, top right, bottom right, bottom left. None when there is no sheet."""
    page = np.asarray(img.convert('L'))
    k = 600 / max(page.shape)
    small = cv2.resize(page, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    light = cv2.GaussianBlur(cv2.dilate(cv2.medianBlur(small, 5), np.ones((9, 9))), (0, 0), 4)
    level, _ = cv2.threshold(light, 0, 255, cv2.THRESH_OTSU)
    mask = cv2.morphologyEx((light > level).astype(np.uint8), cv2.MORPH_OPEN, np.ones((15, 15)))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    if count < 2:
        return None
    best = 1 + int(np.argmax(stats[1:, 4]))
    contours, _ = cv2.findContours((labels == best).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    hull = cv2.convexHull(max(contours, key=cv2.contourArea))
    box = cv2.minAreaRect(hull)
    if stats[best, 4] < 0.1 * mask.size or stats[best, 4] < 0.6 * box[1][0] * box[1][1]:
        return None
    corners = cv2.boxPoints(box)
    for step in (0.02, 0.03, 0.05, 0.08):
        shape = cv2.approxPolyDP(hull, step * cv2.arcLength(hull, True), True)
        if len(shape) == 4 and cv2.contourArea(shape) >= 0.85 * cv2.contourArea(hull):
            corners = shape[:, 0]
            break
    corners = corners.astype(np.float32) / k
    total, diff = corners.sum(1), corners[:, 0] - corners[:, 1]
    out = corners[[total.argmin(), diff.argmax(), total.argmax(), diff.argmin()]]
    return out if len({tuple(c) for c in out.tolist()}) == 4 else None


def flatten(img: Image.Image, corners: np.ndarray) -> tuple[Image.Image, np.ndarray]:
    """The sheet as if scanned, and the matrix that takes its points back to the photo."""
    side = lambda a, b: float(np.linalg.norm(corners[a] - corners[b]))      # noqa: E731
    wide, high = max(side(0, 1), side(3, 2)), max(side(0, 3), side(1, 2))
    w = WIDTH
    h = min(max(round(w * high / max(wide, 1)), 100), 4 * w)
    flat = np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32)
    sheet = cv2.warpPerspective(np.asarray(img.convert('L')), cv2.getPerspectiveTransform(corners, flat), (w, h),
                                flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return Image.fromarray(sheet), cv2.getPerspectiveTransform(flat, corners)


def back(data: dict, matrix: np.ndarray) -> dict:
    """Words found on the sheet with their places on the photo."""
    out = {k: list(v) for k, v in data.items()}
    for i in range(len(out['text'])):
        x, y, w, h = (out[k][i] for k in ('left', 'top', 'width', 'height'))
        pts = cv2.perspectiveTransform(np.array([[[x, y], [x + w, y], [x + w, y + h], [x, y + h]]], np.float32), matrix)[0]
        (x0, y0), (x1, y1) = pts.min(0), pts.max(0)
        out['left'][i], out['top'][i] = round(float(x0)), round(float(y0))
        out['width'][i], out['height'][i] = max(round(float(x1 - x0)), 1), max(round(float(y1 - y0)), 1)
    return out


def marked_area(page: Image.Image) -> tuple[int, int, int, int] | None:
    """The only small place of an almost empty page with something on it: a stamp, one word, a page number."""
    small = at_most(page, LONG_SIDE)
    marks = cv2.GaussianBlur(darker(small).astype(np.float32), (0, 0), 2)
    noise = 1.4826 * float(np.median(np.abs(marks - np.median(marks))))
    mask = (marks > max(10, 6 * noise)).astype(np.uint8)
    h, w = mask.shape
    mask[:h // 25] = mask[h - h // 25:] = 0
    mask[:, :w // 25] = mask[:, w - w // 25:] = 0
    mask = cv2.morphologyEx(cv2.dilate(mask, np.ones((9, 35))), cv2.MORPH_OPEN, np.ones((5, 5)))
    boxes = [b for b in cv2.connectedComponentsWithStats(mask)[2][1:] if b[4] >= 600]
    if not boxes:
        return None
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[0] + b[2] for b in boxes), max(b[1] + b[3] for b in boxes)
    if (x1 - x0) * (y1 - y0) > 0.3 * w * h:
        return None
    k = page.width / w
    return (max(int((x0 - 25) * k), 0), max(int((y0 - 25) * k), 0), min(int((x1 + 25) * k), page.width),
            min(int((y1 + 25) * k), page.height))


def sure_words(data: dict) -> int:
    """Words and numbers of three characters and more that Tesseract is sure of."""
    return sum(float(c) >= 70 and bool(re.search(r'[^\W_]{3,}', t or '')) for t, c in zip(data['text'], data['conf']))


def mean(data: dict) -> float | None:
    confs = [float(c) for t, c in zip(data['text'], data['conf']) if (t or '').strip() and float(c) >= 0]
    return sum(confs) / len(confs) if confs else None
