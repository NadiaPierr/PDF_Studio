"""Positions of recognized words. Kept free of the OCR libraries, so it can be tested alone."""

import cv2
import numpy as np


NARROW = set("iljtfrIJ1.,;:'!|()[]ιίϊΐΙ΄·- ")
WIDE = set("mwMWΜΩΦΨωώψφ%@—")


def turn_back(points, angle, width, height):
    """Move points from a page the reader turned upright back to the page as given.

    *angle* is counter-clockwise in degrees; *width* and *height* belong to the given page.
    """
    points = np.asarray(points, dtype=float)
    x, y = points[:, 0], points[:, 1]
    if angle == 90:
        x, y = width - y, x
    elif angle == 180:
        x, y = width - x, height - y
    elif angle == 270:
        x, y = y, height - x
    return np.stack([x, y], axis=1)


def expected_ends(words):
    """Estimate where each gap between words lies, as a part of the line's length."""
    def size(text):
        return sum(0.5 if c in NARROW else 1.5 if c in WIDE else 1.0 for c in text)

    total = size(" ".join(words))
    ends, position = [], 0.0
    for word in words[:-1]:
        position += size(word)
        ends.append((position + 0.25) / total)
        position += 0.5
    return ends


def split_line(strip, words):
    """Return the (start, end) of each word in the picture of one straight line.

    The gaps are chosen together: wide ones near their expected place, in reading order.
    """
    height, width = strip.shape[:2]
    gray = strip if strip.ndim == 2 else cv2.cvtColor(strip, cv2.COLOR_RGB2GRAY)
    paper = float(np.percentile(gray, 90))
    contrast = paper - float(gray.min())
    ink = (gray < paper - max(contrast * 0.4, 12)).sum(axis=0) > 0
    columns = np.flatnonzero(ink)
    if contrast < 20 or not len(columns):
        first, last = 0, width
        gaps = []
    else:
        first, last = int(columns[0]), int(columns[-1]) + 1
        steps = np.flatnonzero(np.diff(columns) > 1)
        gaps = [(int(columns[i]) + 1, int(columns[i + 1])) for i in steps]
    if len(words) == 1:
        return [(first, last)]

    targets = [first + part * (last - first) for part in expected_ends(words)]
    chosen = choose_gaps(gaps, targets, height)
    starts = [first, *(gap[1] for gap in chosen)]
    ends = [*(gap[0] for gap in chosen), last]
    return list(zip(starts, ends))


def choose_gaps(gaps, targets, height):
    """Pick one gap for every target, or cut at the targets when there are too few."""
    if len(gaps) < len(targets):
        return [(round(target), round(target)) for target in targets]
    middle = np.array([(start + end) / 2 for start, end in gaps])
    wide = np.array([min(end - start, height) for start, end in gaps]) / height
    best = None
    choices = []
    for target in targets:
        score = 3 * wide - 0.35 * np.abs(middle - target) / height
        if best is None:
            total = score
            choices.append(None)
        else:
            # The best result that ends before each gap, and where that was.
            order = np.maximum.accumulate(best)
            source = np.array([int(np.argmax(best[:i + 1])) for i in range(len(best))])
            total = np.full(len(gaps), -np.inf)
            total[1:] = score[1:] + order[:-1]
            choices.append(np.concatenate([[0], source[:-1]]))
        best = total
    at = int(np.argmax(best))
    picked = [at]
    for source in reversed(choices[1:]):
        at = int(source[at])
        picked.append(at)
    return [gaps[index] for index in reversed(picked)]


def word_quads(image, polygon, text):
    """Return (word, four corners) for a line of text, following its slant."""
    words = text.split()
    if not words:
        return []
    corners = np.asarray(polygon, dtype=np.float32)
    if len(corners) != 4:
        corners = cv2.boxPoints(cv2.minAreaRect(corners))
        corners = corners[np.argsort(corners[:, 0])]
        left, right = (side[np.argsort(side[:, 1])] for side in (corners[:2], corners[2:]))
        corners = np.array([left[0], right[0], right[1], left[1]], dtype=np.float32)
    width = max(int(round(np.linalg.norm(corners[1] - corners[0]))), 1)
    height = max(int(round(np.linalg.norm(corners[3] - corners[0]))), 1)
    flat = np.array([[0, 0], [width, 0], [width, height], [0, height]], dtype=np.float32)
    strip = cv2.warpPerspective(image, cv2.getPerspectiveTransform(corners, flat),
                                (width, height), borderMode=cv2.BORDER_REPLICATE)
    top, bottom = corners[1] - corners[0], corners[2] - corners[3]
    result = []
    for word, (start, end) in zip(words, split_line(strip, words)):
        a, b = start / width, max(end, start + 1) / width
        result.append((word, [
            (corners[0] + a * top).tolist(), (corners[0] + b * top).tolist(),
            (corners[3] + b * bottom).tolist(), (corners[3] + a * bottom).tolist(),
        ]))
    return result
