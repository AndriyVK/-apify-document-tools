"""QR codes on bent paper: receipts are crumpled, and usual decoders expect a flat code. The three corner marks are found,
then a grid of modules is laid over the code and bent until the modules stand in the middle of its cells. The straightened
code goes to the usual decoder, whose error correction refuses a wrong reading."""
from __future__ import annotations

import itertools
import time

import cv2
import numpy as np
import zxingcpp
from PIL import Image

# control points along a side of the grid and the weight of its smoothness: one paper is folded, another is rolled
LONG_SIDE = 3600
SURE = 0.27         # agreement of the fixed parts of a code before the grid is bent; print that is no code has less
SHAPES = ((6, 0.002), (7, 0.006), (5, 0.006), (7, 0.03), (4, 0.0), (6, 0.015), (9, 0.015))
ALIGN = {2: (6, 18), 3: (6, 22), 4: (6, 26), 5: (6, 30), 6: (6, 34), 7: (6, 22, 38), 8: (6, 24, 42), 9: (6, 26, 46), 10: (6, 28, 50),
         11: (6, 30, 54), 12: (6, 32, 58), 13: (6, 34, 62), 14: (6, 26, 46, 66), 15: (6, 26, 48, 70), 16: (6, 26, 50, 74),
         17: (6, 30, 54, 78), 18: (6, 30, 56, 82), 19: (6, 30, 58, 86), 20: (6, 34, 62, 90)}


def _marks(gray: np.ndarray) -> list[tuple[float, float, float]]:
    """Corner marks: (x, y, side). A dark square in a light ring in a dark ring."""
    found = []
    for block, soft in ((61, 1.0), (61, 2.0), (121, 1.2)):
        if block >= min(gray.shape):
            continue
        view = cv2.GaussianBlur(gray, (0, 0), soft)          # the grain of a photo makes thousands of false contours
        dark = cv2.adaptiveThreshold(view, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, block, 8)
        contours, tree = cv2.findContours(dark, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
        if tree is None:
            continue
        parent = tree[0][:, 3]
        cores = np.nonzero(parent >= 0)[0]
        cores = cores[parent[parent[cores]] >= 0]            # only what lies two levels deep
        for core in cores:
            c = cv2.contourArea(contours[core])
            if c <= 12:
                continue
            hole, i = parent[core], parent[parent[core]]
            a, b = cv2.contourArea(contours[i]), cv2.contourArea(contours[hole])
            if 1.2 < a / max(b, 1) < 3.2 and 1.6 < b / c < 5:
                (x, y), (w, h), _ = cv2.minAreaRect(contours[i])
                (u, v), _, _ = cv2.minAreaRect(contours[core])
                if 0.6 < w / max(h, 1) < 1.7 and abs(x - u) + abs(y - v) < 0.25 * max(w, h) and a > 0.6 * w * h:
                    if not any(abs(x - p) + abs(y - q) < s / 2 for p, q, s in found):
                        found.append((x, y, (w * h) ** 0.5))
    return found


def _codes(marks) -> list[tuple]:
    """Three marks that make a right angle with even sides: (top left, top right, bottom left), the best first."""
    out = []
    for trio in itertools.combinations(marks[:40], 3):
        sizes = [m[2] for m in trio]
        if max(sizes) > 1.5 * min(sizes):
            continue
        for k in range(3):
            o, a, b = trio[k], trio[(k + 1) % 3], trio[(k + 2) % 3]
            va, vb = np.subtract(a[:2], o[:2]), np.subtract(b[:2], o[:2])
            la, lb = np.hypot(*va), np.hypot(*vb)
            if min(la, lb) < 1.8 * max(sizes) or max(la, lb) > 1.35 * min(la, lb) or max(la, lb) > 26 * min(sizes):
                continue
            cos = abs(float(va @ vb)) / (la * lb)
            if cos < 0.25:
                if va[0] * vb[1] - va[1] * vb[0] < 0:
                    a, b = b, a
                out.append((cos + abs(la / lb - 1) + max(sizes) / min(sizes) - 1, o, a, b))
    return sorted(out, key=lambda c: c[0])


def _known(version: int) -> np.ndarray:
    """What is printed in every code of this size: 1 dark, -1 light, 0 depends on the data."""
    n = 17 + 4 * version
    grid = np.zeros((n, n))
    ring = np.fromfunction(lambda r, c: np.maximum(abs(r - 3), abs(c - 3)), (7, 7))
    mark = np.where((ring == 3) | (ring <= 1), 1, -1)
    for r, c in ((0, 0), (0, n - 7), (n - 7, 0)):
        grid[max(r - 1, 0):r + 8, max(c - 1, 0):c + 8] = -1
        grid[r:r + 7, c:c + 7] = mark
    line = np.where(np.arange(8, n - 8) % 2 == 0, 1, -1)
    grid[6, 8:n - 8] = grid[8:n - 8, 6] = line
    small = np.where(np.fromfunction(lambda r, c: np.maximum(abs(r - 2), abs(c - 2)), (5, 5)) == 1, -1, 1)
    for r in ALIGN.get(version, ()):
        for c in ALIGN[version]:
            if not ((r < 9 and c < 9) or (r < 9 and c > n - 10) or (r > n - 10 and c < 9)):
                grid[r - 2:r + 3, c - 2:c + 3] = small
    return grid


class _Sheet:
    def __init__(self, ink: np.ndarray, known: np.ndarray, corners: np.ndarray, knots: int = 6, smooth: float = 0.002):
        # a light frame of one module stands around every code: it holds the edges of the grid
        n, k = len(known), knots
        self.smooth = smooth
        self.ink, self.n, self.known = ink, n + 2, np.pad(known, 1, constant_values=-1)
        at = (np.arange(-1, n + 1) + 0.5) / n * (k - 1)
        low = np.clip(at.astype(int), 0, k - 2)
        line, rows = np.zeros((n + 2, k)), np.arange(n + 2)
        line[rows, low] = 1 - (at - low)
        line[rows, low + 1] = at - low
        self.basis = np.einsum('ri,cj->rcij', line, line).reshape((n + 2) ** 2, k * k)     # module -> control points
        t = np.linspace(0, 1, k)
        v, u = np.meshgrid(t, t, indexing='ij')
        tl, tr, br, bl = corners
        self.points = ((1 - u)[..., None] * (1 - v)[..., None] * tl + u[..., None] * (1 - v)[..., None] * tr
                       + u[..., None] * v[..., None] * br + (1 - u)[..., None] * v[..., None] * bl).reshape(k * k, 2)
        self.weight = np.where(self.known.ravel() != 0, 3.0, 1.0)
        self.sides = []         # neighbours of a control point across it: paper bends smoothly
        for i in range(k * k):
            r, c = divmod(i, k)
            pairs = [(r - 1, c, r + 1, c), (r, c - 1, r, c + 1), (r + 1, c, r + 2, c), (r - 1, c, r - 2, c), (r, c + 1, r, c + 2), (r, c - 1, r, c - 2)]
            self.sides.append([(j, p * k + q, u * k + v) for j, (p, q, u, v) in enumerate(pairs) if 0 <= p < k and 0 <= q < k and 0 <= u < k and 0 <= v < k])

    def read(self, xy: np.ndarray) -> np.ndarray:
        return cv2.remap(self.ink, xy[..., 0].astype(np.float32), xy[..., 1].astype(np.float32), cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_CONSTANT, borderValue=0.0)

    def value(self, seen: np.ndarray) -> np.ndarray:
        """How well every module sits: agrees with what must be there, or is surely dark or light."""
        known = self.known.ravel()
        return np.where(known != 0, 3.0 * seen * known, np.abs(seen))

    def bend(self, i: int, at: np.ndarray, step: float) -> np.ndarray:
        """How sharply the grid breaks at control point `i` standing at each of the places `at`, in modules."""
        out = np.zeros(len(at))
        for j, a, b in self.sides[i]:
            a, b = self.points[a], self.points[b]
            d = a + b - 2 * at if j < 2 else at + b - 2 * a
            out += (d ** 2).sum(1) / step ** 2
        return out

    def follow(self, other: '_Sheet') -> None:
        """Takes the shape of a grid with fewer control points."""
        few, many = (round(len(s.points) ** 0.5) for s in (other, self))
        at = np.linspace(0, 1, many) * (few - 1)
        low = np.minimum(at.astype(int), few - 2)
        line, rows = np.zeros((many, few)), np.arange(many)
        line[rows, low] = 1 - (at - low)
        line[rows, low + 1] = at - low
        self.points = np.einsum('ri,cj,ijd->rcd', line, line, other.points.reshape(few, few, 2)).reshape(-1, 2)

    def fit(self, step: float, sizes: tuple = (1.0, 0.6, 0.35, 0.2)) -> None:
        """Moves the control points one by one while the modules sit better."""
        moves = [(dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]
        near = [np.nonzero(self.basis[:, i])[0] for i in range(len(self.points))]
        for size in sizes:
            for _ in range(4):
                moved = False
                for i, cells in enumerate(near):
                    base = self.basis[cells] @ self.points
                    pull = self.basis[cells, i][:, None]
                    trial = np.stack([base] + [base + pull * np.array(m) * size * step for m in moves])
                    known = self.known.ravel()[cells]
                    seen = self.read(trial)
                    gain = np.where(known != 0, 3.0 * seen * known, np.abs(seen)).sum(1)
                    places = self.points[i] + np.array([(0, 0)] + moves) * size * step
                    gain -= self.smooth * len(cells) * self.bend(i, places, step)
                    gain[1:] -= 1e-3 * len(cells)
                    best = int(gain.argmax())
                    if best:
                        self.points[i] += np.array(moves[best - 1]) * size * step
                        moved = True
                if not moved:
                    break

    def matrix(self) -> tuple[np.ndarray, float]:
        seen = self.read((self.basis @ self.points)[None])[0]
        return (seen > 0).reshape(self.n, self.n)[1:-1, 1:-1], float(self.value(seen).sum() / self.weight.sum())


def _decode(cells: np.ndarray) -> str | None:
    known_ok = np.pad(np.where(cells, 0, 255).astype(np.uint8), 4, constant_values=255)
    img = Image.fromarray(known_ok).resize((len(known_ok) * 4,) * 2, Image.NEAREST)
    for code in zxingcpp.read_barcodes(img, formats=zxingcpp.BarcodeFormat.QRCode, is_pure=False):
        return code.text
    return None


def _sizes(gray: np.ndarray, o, a, b, guessed: int) -> list[tuple]:
    """Possible sizes of the code with its corners, the best first: (score, known parts, corners, module, picture, sharper picture)."""
    side = (o[2] + a[2] + b[2]) / 3 / 7                      # a module in pixels
    o, a, b = (np.array(m[:2], float) for m in (o, a, b))
    across, down = np.hypot(*(a - o)) / side + 7, np.hypot(*(b - o)) / side + 7
    guess = ((across + down) / 2 - 17) / 4
    if not 0.4 < guess < 20.6:
        return []
    plain = _ink(gray, side)
    softer, sharper = (cv2.GaussianBlur(plain, (0, 0), max(side * k, 0.5)) for k in (0.28, 0.15))
    tries = []
    for version in range(max(1, round(guess) - 2), min(20, round(guess) + 2) + 1):
        known = _known(version)
        corners, score = _place(softer, known, o, a, b, guessed)
        tries.append((score, known, corners, side, softer, sharper))
    return sorted(tries, key=lambda t: -t[0])


def _straighten(tries: list[tuple], until: float) -> str | None:
    for score, known, corners, side, softer, sharper in tries:
        if score < SURE or score < 0.75 * tries[0][0]:
            break
        for ink in (softer, sharper):
            total, first = 0, _Sheet(ink, known, corners, 4, 0.004)
            first.fit(side, (1.6, 1.0, 0.6, 0.35, 0.2))      # the large bends, then the folds
            for knots, smooth in SHAPES:
                if time.monotonic() > until:
                    return None
                sheet = _Sheet(ink, known, corners, knots, smooth)
                sheet.follow(first)
                sheet.fit(side)
                seen = sheet.read((sheet.basis @ sheet.points)[None])[0].reshape(sheet.n, sheet.n)[1:-1, 1:-1]
                if (seen * known).sum() / np.count_nonzero(known) < 0.3:
                    break
                total = total + seen
                for view in (seen, total):                   # this grid, then all the grids together
                    if text := _decode(np.where(known != 0, known > 0, view > 0)):
                        return text
    return None


def _ink(gray: np.ndarray, side: float) -> np.ndarray:
    """1 dark, -1 light, whatever the light and the shadows of the photo."""
    ink = gray.astype(np.float32)
    size = max(int(side * 9) | 1, 15)
    low, high = cv2.erode(ink, np.ones((size, size))), cv2.dilate(ink, np.ones((size, size)))
    low, high = (cv2.GaussianBlur(x, (0, 0), size / 3) for x in (low, high))
    return np.clip((low + high - 2 * ink) / np.maximum(high - low, 12), -1, 1)


def _place(ink: np.ndarray, known: np.ndarray, o, a, b, guessed: int) -> tuple[np.ndarray, float]:
    """The four corners of the code at which its fixed parts agree best with the picture."""
    n = len(known)
    r, c = np.nonzero(known)
    u, v = (c + 0.5) / n, (r + 0.5) / n
    mix = np.stack([(1 - u) * (1 - v), u * (1 - v), u * v, (1 - u) * v], 1)          # module -> corners
    want = known[r, c]
    x, y = (a - o) / (n - 7), (b - o) / (n - 7)
    shifts = [(p, q) for p in range(-3, 4) for q in range(-3, 4)] if guessed else [(0, 0)]
    def look(shifts, bends) -> tuple:
        options = []
        for p, q in shifts:
            move = p * x + q * y
            right = (a + move * (guessed == 1) - o) / (n - 7)
            down = (b + move * (guessed == 2) - o) / (n - 7)
            tl = o - 3.5 * right - 3.5 * down
            for dx, dy in bends:         # the corner without a mark: perspective, bends
                options.append(((p, q), (dx, dy), (tl, tl + n * right, tl + (n + dx) * right + (n + dy) * down, tl + n * down)))
        best = (-1.0, None)
        for k in range(0, len(options), 2000):
            part = np.array([o[2] for o in options[k:k + 2000]])
            at = np.einsum('mc,hcd->hmd', mix, part).astype(np.float32)
            seen = cv2.remap(ink, at[..., 0], at[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0.0)
            score = (seen * want).mean(1)
            if score.max() > best[0]:
                best = (float(score.max()), options[k + int(score.argmax())])
        return best

    around = list(itertools.product((-1, 0, 1), repeat=2))
    coarse = look(shifts, list(itertools.product((-4, -2, 0, 2, 4) if guessed else range(-6, 7), repeat=2)))
    if guessed:
        (p, q), (dx, dy), _ = coarse[1]
        coarse = max(coarse, look([(p + i / 2, q + j / 2) for i, j in around], [(dx + i, dy + j) for i, j in around]), key=lambda c: c[0])
    return np.array(coarse[1][2]), coarse[0]


def _pairs(marks) -> list[tuple]:
    """Two marks and the place where the third must be: a faded or torn corner. The last item: 1 the right one is guessed, 2 the lower."""
    out = []
    for p, q in itertools.combinations(marks[:20], 2):
        if max(p[2], q[2]) > 1.3 * min(p[2], q[2]):
            continue
        d = np.subtract(q[:2], p[:2])
        if not 1.8 * p[2] < np.hypot(*d) < 26 * p[2]:
            continue
        for o, e, v in ((p, q, d), (q, p, -d)):
            size = (p[2] + q[2]) / 2
            out.append((0, o, (o[0] + v[1], o[1] - v[0], size), e, 1))          # `e` is below `o`
            out.append((0, o, e, (o[0] - v[1], o[1] + v[0], size), 2))          # `e` is to the right of `o`
    return out


def read_bent(img: Image.Image, seen: list[list[int]] = (), seconds: float = 4.0) -> list[dict]:
    """[{type, text, bbox}] of codes that the usual decoder has not read. `seen`: boxes of the codes it has."""
    until = time.monotonic() + seconds
    shrink = max(1.0, max(img.size) / LONG_SIDE)
    gray = np.asarray(img.convert('L') if shrink == 1 else img.convert('L').resize((round(img.width / shrink), round(img.height / shrink)), Image.LANCZOS))
    seen = [[v / shrink for v in box] for box in seen]
    marks = [m for m in _marks(gray) if not any(x - 5 <= m[0] <= x + w + 5 and y - 5 <= m[1] <= y + h + 5 for x, y, w, h in seen)]
    out, used = [], []
    full = [(*c, 0) for c in _codes(marks)[:6]]
    inside = {m for c in full for m in c[1:4]}
    for _, o, a, b, _ in full:
        if not any(m in used for m in (o, a, b)) and (hit := _read_at(gray, [(o, a, b, 0)], until)):
            used += [o, a, b]
            out.append(hit)
    rest = [m for m in marks if m not in inside or m not in used]
    if not out and 2 <= len(rest) <= 6 and (hit := _read_at(gray, [c[1:] for c in _pairs(rest)][:24], until)):
        out.append(hit)                                      # one corner of the code is torn, faded or folded
    return [{**c, 'bbox': [round(v * shrink) for v in c['bbox']]} for c in out]


def _read_at(gray: np.ndarray, places: list[tuple], until: float) -> dict | None:
    """The code whose corner marks stand at one of the places."""
    tries = []
    for o, a, b, guessed in places:
        d = (a[0] + b[0] - o[0], a[1] + b[1] - o[1])
        pad = 1.2 * max(o[2], a[2], b[2])
        xs, ys = [o[0], a[0], b[0], d[0]], [o[1], a[1], b[1], d[1]]
        if min(xs) < 0 or min(ys) < 0 or max(xs) > gray.shape[1] or max(ys) > gray.shape[0] or time.monotonic() > until:
            continue
        x0, y0 = max(int(min(xs) - pad), 0), max(int(min(ys) - pad), 0)
        x1, y1 = min(int(max(xs) + pad), gray.shape[1]), min(int(max(ys) + pad), gray.shape[0])
        part = gray[y0:y1, x0:x1]
        zoom = min(max(1.0, 8 / (o[2] / 7)), 4.0)            # small modules: more room for the grid
        if zoom > 1:
            part = cv2.resize(part, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)
        moved = [((m[0] - x0) * zoom, (m[1] - y0) * zoom, m[2] * zoom) for m in (o, a, b)]
        half = o[2] / 2
        box = [round(min(xs) - half), round(min(ys) - half), round(max(xs) - min(xs) + 2 * half), round(max(ys) - min(ys) + 2 * half)]
        tries.append((_sizes(part, *moved, guessed), box))
    for sizes, box in sorted((t for t in tries if t[0]), key=lambda t: -t[0][0][0])[:2]:
        if text := _straighten(sizes, until):
            return {'type': 'QR Code', 'text': text, 'bbox': box}
    return None
