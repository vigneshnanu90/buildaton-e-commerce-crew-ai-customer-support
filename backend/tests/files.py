"""Small real files for upload tests: the backend decodes images (upload_service.clean), so fake bytes
behind a valid signature are refused."""

import io

from PIL import Image


def image(fmt: str = "PNG", size: tuple[int, int] = (4, 4), exif: bytes | None = None) -> bytes:
    out = io.BytesIO()
    img = Image.new("RGB", size, (200, 40, 40))
    if exif is not None:
        img.save(out, fmt, exif=exif)
    else:
        img.save(out, fmt)
    return out.getvalue()


PNG = image("PNG")
JPG = image("JPEG")
PDF = b"%PDF-1.4\n%fake but signed\n"
