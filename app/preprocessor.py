from __future__ import annotations

import io
from dataclasses import dataclass
from typing import List, Tuple

import numpy as np
from PIL import Image


@dataclass
class SystemSlice:
    """One cropped staff system (line) from a sheet music image."""

    index: int  # 1-based system index
    y_top: int
    y_bottom: int
    staff_top: int
    staff_bottom: int
    width: int
    height: int
    png_bytes: bytes


@dataclass
class PreprocessedSheet:
    """Lossless full image + automatically detected per-line PNG slices."""

    full_png_bytes: bytes
    original_width: int
    original_height: int
    systems: List[SystemSlice]


def _encode_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=3)
    return buf.getvalue()


def _detect_staff_bands(gray: np.ndarray) -> List[Tuple[int, int]]:
    """Detect vertical (staff_top, staff_bottom) pixel spans of 5-line musical staves."""
    h, w = gray.shape
    if h < 40 or w < 80:
        return []

    # Dark pixels (staff lines are dark horizontal strokes)
    dark = gray < 185
    row_ratio = dark.mean(axis=1)

    # Try progressively slightly looser horizontal coverage thresholds if needed
    staff_rows = np.where(row_ratio >= 0.42)[0]
    if len(staff_rows) < 5:
        staff_rows = np.where(row_ratio >= 0.32)[0]
    if len(staff_rows) < 5:
        return []

    # Merge contiguous dark rows into single horizontal line centers
    line_centers: List[int] = []
    start = int(staff_rows[0])
    prev = start
    for r in staff_rows[1:]:
        r_int = int(r)
        if r_int <= prev + 2:
            prev = r_int
        else:
            line_centers.append((start + prev) // 2)
            start = r_int
            prev = r_int
    line_centers.append((start + prev) // 2)

    if len(line_centers) < 4:
        return []

    # Estimate inter-line spacing from small gaps between consecutive staff lines
    diffs = np.diff(line_centers)
    small_diffs = diffs[diffs <= max(20, int(h * 0.04))]
    if len(small_diffs) == 0:
        return []
    line_spacing = float(np.median(small_diffs))
    # Two lines belong to the same 5-line staff if their gap is <= 2.6x line_spacing
    max_intra_gap = max(line_spacing * 2.6, 12.0)

    clusters: List[List[int]] = [[line_centers[0]]]
    for yc in line_centers[1:]:
        if yc - clusters[-1][-1] <= max_intra_gap:
            clusters[-1].append(yc)
        else:
            clusters.append([yc])

    # Keep valid staff clusters (typically 5 lines; allow 4..6 for faint lines or ledger artifacts)
    bands: List[Tuple[int, int]] = []
    for cl in clusters:
        if 4 <= len(cl) <= 8:
            top_y = cl[0]
            bot_y = cl[-1]
            span = bot_y - top_y
            if span >= max(10, int(line_spacing * 2.5)):
                bands.append((top_y, bot_y))
    return bands


def preprocess_sheet_music(image_bytes: bytes, upscale_target_width: int = 1280) -> PreprocessedSheet:
    """Load sheet music image, detect staff systems, and slice each line into lossless PNG."""
    img = Image.open(io.BytesIO(image_bytes))
    # Convert to RGB so PNG output is clean and consistent
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    elif img.mode == "L":
        img = img.convert("RGB")

    orig_w, orig_h = img.size
    full_png = _encode_png(img)

    gray = np.asarray(img.convert("L"), dtype=np.uint8)
    bands = _detect_staff_bands(gray)

    systems: List[SystemSlice] = []
    if not bands:
        # Fallback: treat whole image as 1 system, upscaled cleanly if small
        out_img = img
        if orig_w < upscale_target_width:
            scale = min(2.0, upscale_target_width / float(orig_w))
            out_img = img.resize(
                (int(round(orig_w * scale)), int(round(orig_h * scale))),
                Image.Resampling.LANCZOS,
            )
        systems.append(
            SystemSlice(
                index=1,
                y_top=0,
                y_bottom=orig_h,
                staff_top=0,
                staff_bottom=orig_h,
                width=out_img.width,
                height=out_img.height,
                png_bytes=_encode_png(out_img),
            )
        )
        return PreprocessedSheet(
            full_png_bytes=full_png,
            original_width=orig_w,
            original_height=orig_h,
            systems=systems,
        )

    for idx, (s_top, s_bot) in enumerate(bands):
        staff_h = max(16, s_bot - s_top)
        # Generous padding so chord symbols, ties, stems, ledger lines, and lyrics are never clipped
        pad_top = max(int(staff_h * 1.45), 24)
        pad_bottom = max(int(staff_h * 1.75), 30)

        y_top = max(0, s_top - pad_top)
        y_bot = min(orig_h, s_bot + pad_bottom)

        # Prevent cropping into adjacent staff lines
        if idx > 0:
            prev_bot = bands[idx - 1][1]
            y_top = max(y_top, prev_bot + max(4, int(staff_h * 0.2)))
        if idx + 1 < len(bands):
            next_top = bands[idx + 1][0]
            y_bot = min(y_bot, next_top - max(4, int(staff_h * 0.25)))

        if y_bot <= y_top + 10:
            y_top = max(0, s_top - 15)
            y_bot = min(orig_h, s_bot + 15)

        crop = img.crop((0, y_top, orig_w, y_bot))

        # Upscale small crops cleanly (up to 2x) with LANCZOS to preserve crisp noteheads/flags
        if crop.width < upscale_target_width:
            scale = min(2.0, upscale_target_width / float(crop.width))
            crop = crop.resize(
                (int(round(crop.width * scale)), int(round(crop.height * scale))),
                Image.Resampling.LANCZOS,
            )

        systems.append(
            SystemSlice(
                index=idx + 1,
                y_top=y_top,
                y_bottom=y_bot,
                staff_top=s_top,
                staff_bottom=s_bot,
                width=crop.width,
                height=crop.height,
                png_bytes=_encode_png(crop),
            )
        )

    return PreprocessedSheet(
        full_png_bytes=full_png,
        original_width=orig_w,
        original_height=orig_h,
        systems=systems,
    )


def make_detail_zoom_png(system_png_bytes: bytes, scale: float = 1.5, max_width: int = 2400) -> bytes:
    """Create a higher-magnification detail PNG for targeted re-reading of uncertain/mismatched lines."""
    img = Image.open(io.BytesIO(system_png_bytes)).convert("RGB")
    new_w = min(max_width, int(round(img.width * scale)))
    if new_w <= img.width:
        return system_png_bytes
    ratio = new_w / float(img.width)
    new_h = int(round(img.height * ratio))
    zoomed = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    return _encode_png(zoomed)


def stitch_pages_vertically(pages_bytes: List[bytes], gap: int = 24) -> bytes:
    """Combine multiple sheet music pages vertically into a single lossless PNG for preview/caching."""
    if len(pages_bytes) == 1:
        return pages_bytes[0]
    imgs = [Image.open(io.BytesIO(b)).convert("RGB") for b in pages_bytes]
    target_w = min(1400, max(im.width for im in imgs))
    resized: List[Image.Image] = []
    for im in imgs:
        if im.width != target_w:
            new_h = max(1, int(round(im.height * (target_w / float(im.width)))))
            resized.append(im.resize((target_w, new_h), Image.Resampling.LANCZOS))
        else:
            resized.append(im)
    total_h = sum(im.height for im in resized) + gap * (len(resized) - 1)
    canvas = Image.new("RGB", (target_w, total_h), (255, 255, 255))
    y = 0
    for im in resized:
        canvas.paste(im, (0, y))
        y += im.height + gap
    return _encode_png(canvas)
