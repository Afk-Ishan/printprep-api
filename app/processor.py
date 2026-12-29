import io
from typing import Literal

import numpy as np
from PIL import Image

Mode = Literal["clean_knockout", "mono_black", "mono_white"]


def process_print_asset(
    raw_bytes: bytes,
    mode: Mode = "mono_white",
    target_width_in: float = 10.0,
    target_dpi: int = 300,
    lum_threshold: int = 210,
    alpha_cutoff: int = 128,
) -> tuple[bytes, dict]:
    with Image.open(io.BytesIO(raw_bytes)) as opened:
        img = opened.convert("RGBA")
    orig_w, orig_h = img.size
    arr = np.array(img, dtype=np.uint8)

    a = arr[:, :, 3]
    has_transparency = bool((a < 250).sum() > (0.01 * a.size))
    if has_transparency:
        fg_mask = a >= alpha_cutoff
    else:
        rgb = arr[:, :, :3]
        h, w = rgb.shape[:2]
        border_rgb = np.concatenate(
            [rgb[0, :], rgb[-1, :], rgb[:, 0], rgb[:, -1]], axis=0
        ).astype(np.float32)
        bg_rgb = np.median(border_rgb, axis=0)
        border_dist = np.linalg.norm(border_rgb - bg_rgb, axis=1)
        d_med = float(np.median(border_dist))
        d_sigma = 1.4826 * float(np.median(np.abs(border_dist - d_med)))
        cutoff = max(255 - lum_threshold, d_med + 6.0 * d_sigma)
        fg_mask = np.empty((h, w), dtype=bool)
        for y0 in range(0, h, 256):
            chunk = rgb[y0 : y0 + 256].astype(np.float32) - bg_rgb
            fg_mask[y0 : y0 + 256] = np.linalg.norm(chunk, axis=2) > cutoff
        pad = np.pad(fg_mask, 1)
        nbrs = np.zeros((h, w), dtype=np.uint8)
        for dy in range(3):
            for dx in range(3):
                nbrs += pad[dy : dy + h, dx : dx + w]
        fg_mask &= nbrs >= 2
        del pad, nbrs
        r = 7
        p = np.pad(fg_mask, r).astype(np.uint8)
        v = np.zeros((h, w + 2 * r), dtype=np.uint8)
        for dy in range(2 * r + 1):
            v += p[dy : dy + h]
        del p
        win = np.zeros((h, w), dtype=np.uint8)
        for dx in range(2 * r + 1):
            win += v[:, dx : dx + w]
        del v
        fg_mask &= win >= 15

    out = np.zeros_like(arr)
    if mode == "mono_black":
        out[fg_mask] = [0, 0, 0, 255]
    elif mode == "mono_white":
        out[fg_mask] = [255, 255, 255, 255]
    else:
        out[fg_mask] = arr[fg_mask]

    out_img = Image.fromarray(out, mode="RGBA")
    bbox = out_img.getbbox()
    if bbox is None:
        return b"", {
            "status": "EMPTY_OUTPUT",
            "mode": mode,
            "original_size": f"{orig_w}x{orig_h}",
            "output_size": "0x0",
            "target_dpi": target_dpi,
            "required_width_px": int(target_width_in * target_dpi),
            "recommended_max_width_in": 0.0,
            "recommended_max_height_in": 0.0,
            "transparent_pct": 100.0,
        }

    out_img = out_img.crop(bbox)
    out_w, out_h = out_img.size

    out_arr = np.array(out_img)
    alpha_zero = (out_arr[:, :, 3] == 0).sum()
    transparent_pct = round(float(alpha_zero / out_arr[:, :, 3].size * 100), 2)
    max_w_in = round(out_w / target_dpi, 2)
    max_h_in = round(out_h / target_dpi, 2)
    required_px = int(target_width_in * target_dpi)
    status = "PASS" if out_w >= required_px else "LOW_RES"

    buf = io.BytesIO()
    out_img.save(buf, format="PNG", dpi=(target_dpi, target_dpi))

    report = {
        "status": status,
        "mode": mode,
        "original_size": f"{orig_w}x{orig_h}",
        "output_size": f"{out_w}x{out_h}",
        "target_dpi": target_dpi,
        "required_width_px": required_px,
        "recommended_max_width_in": max_w_in,
        "recommended_max_height_in": max_h_in,
        "transparent_pct": transparent_pct,
    }
    return buf.getvalue(), report