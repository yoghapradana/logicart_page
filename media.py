"""Check and clean uploaded photos and videos before they are stored.

Why the limits: Vercel rejects request bodies over about 4.5 MB, so an upload
through the admin must stay under MAX_UPLOAD_BYTES. For longer videos, put the
video on YouTube or Vimeo and paste the link instead.

What is accepted is decided by the file's own bytes, not by its name or the
type the browser claims:
    photos  JPEG, PNG, WebP. They are decoded and re-encoded, which drops
            hidden data (GPS location, camera details) and caps the size at
            MAX_IMAGE_SIDE pixels. A file that only pretends to be an image
            fails to decode and is refused.
    videos  MP4, WebM. Stored as they are.
Everything else (SVG, HTML, GIF, PDF, ...) is refused.
"""
import io
import logging

from PIL import Image, ImageOps

log = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 4_000_000
MAX_IMAGE_SIDE = 2000
MAX_IMAGE_PIXELS = 40_000_000  # refuse "decompression bombs": tiny files that expand to huge images

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

IMAGE_HELP = "Use a JPG, PNG or WebP photo."
VIDEO_HELP = "Use a JPG, PNG or WebP photo, or an MP4 or WebM video."


class UploadError(ValueError):
    """The upload was refused. str(error) is safe to show to the admin."""


def sniff(data):
    """Return "jpg", "png", "webp", "mp4", "webm", or None, judging by the first bytes."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:8] == b"ftyp":
        return "mp4"
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return "webm"
    return None


def process_upload(data, *, allow_video):
    """Validate one uploaded file. Returns (bytes_to_store, extension). Raises UploadError."""
    if not data:
        raise UploadError("The file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise UploadError(
            f"The file is larger than {MAX_UPLOAD_BYTES // 1_000_000} MB."
            + (" For longer videos, paste a YouTube or Vimeo link instead." if allow_video else "")
        )

    kind = sniff(data)
    if kind in ("jpg", "png", "webp"):
        return _clean_image(data, kind), kind
    if kind in ("mp4", "webm"):
        if not allow_video:
            raise UploadError("Videos are not allowed here. " + IMAGE_HELP)
        return data, kind
    raise UploadError("That file type is not supported. " + (VIDEO_HELP if allow_video else IMAGE_HELP))


def _clean_image(data, kind):
    try:
        with Image.open(io.BytesIO(data)) as opened:
            if opened.width * opened.height > MAX_IMAGE_PIXELS:  # checked before decoding any pixels
                raise UploadError("That image has too many pixels. Use a smaller photo.")
            opened.load()
            image = ImageOps.exif_transpose(opened)  # apply the camera's rotation, then forget the metadata
            image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.Resampling.LANCZOS)

            out = io.BytesIO()
            if kind == "jpg":
                image.convert("RGB").save(out, "JPEG", quality=85, optimize=True)
            elif kind == "png":
                if image.mode not in ("RGB", "RGBA", "L", "LA"):
                    image = image.convert("RGBA" if "transparency" in image.info or "A" in image.mode else "RGB")
                image.save(out, "PNG", optimize=True)
            else:
                image.save(out, "WEBP", quality=85)
    except UploadError:
        raise
    except Exception:
        log.warning("Rejected an image that could not be decoded", exc_info=True)
        raise UploadError("That image could not be read. Try saving it again as a JPG or PNG.") from None

    cleaned = out.getvalue()
    if len(cleaned) > MAX_UPLOAD_BYTES:
        raise UploadError("The image is still too large after resizing. Try a smaller one.")
    return cleaned