"""Read individual image pages in memory without expanding the entire TIFF."""

from __future__ import annotations

import io

from PIL import Image, ImageOps


class RasterError(ValueError):
    """An upload error that is safe to show without exposing decoder internals."""


def inspect_raster(raw: bytes, *, max_dim: int, max_pages: int, max_memory_mb: int) -> int:
    """Check all directory entries up to the page limit, including non-first frame sizes."""
    try:
        with Image.open(io.BytesIO(raw)) as source:
            if source.format != "TIFF" and getattr(source, "is_animated", False):
                raise RasterError("Gambar animasi tidak didukung. Unggah PDF atau TIFF untuk beberapa halaman.")

            count = 0
            pixels = 0
            while True:
                width, height = source.size
                count += 1
                if count > max_pages:
                    raise RasterError(f"Jumlah halaman TIFF melebihi batas {max_pages}.")
                if min(width, height) < 16 or max(width, height) > max_dim:
                    raise RasterError(f"Dimensi gambar halaman {count} ({width}x{height}) di luar batas aman (16..{max_dim} px)")
                if source.format != "TIFF":
                    source.verify()
                    return count

                # The extraction stage can retain the BGR arrays of multiple pages.
                pixels += width * height
                if pixels * 3 > max_memory_mb * 1024 * 1024:
                    raise RasterError("Ukuran gambar TIFF melebihi memori pemrosesan. Bagi berkas menjadi beberapa bagian.")
                try:
                    source.seek(count)
                except EOFError:
                    return count
    except RasterError:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise RasterError("Gambar rusak atau tidak valid.") from exc


def read_rgb_page(raw: bytes, index: int) -> Image.Image:
    """Return a detached RGB frame. OCR and source preview use the same page index."""
    if index < 0:
        raise IndexError("Invalid image page")
    with Image.open(io.BytesIO(raw)) as source:
        try:
            source.seek(index)
        except EOFError as exc:
            raise IndexError("Image page out of range") from exc
        ImageOps.exif_transpose(source, in_place=True)
        if source.mode.startswith("I;16"):
            # Direct RGB conversion clips 16-bit grayscale above 255 to white.
            gray = source.convert("I").point(lambda value: value * (1 / 257) + 0.5).convert("L")
            return gray.convert("RGB")
        if "A" in source.getbands() or "transparency" in source.info:
            rgba = source.convert("RGBA")
            page = Image.new("RGB", rgba.size, "white")
            page.paste(rgba, mask=rgba.getchannel("A"))
            return page
        return source.convert("RGB")
