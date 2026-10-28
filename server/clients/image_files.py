"""Images sent to models: which format a file is in, from how it starts."""


def image_type(image: bytes) -> str:
    """An image's media type: PNG, JPEG or WebP, which every image API takes."""
    if image.startswith(b"\x89PNG"):
        return "image/png"
    if image.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if image[:4] == b"RIFF" and image[8:12] == b"WEBP":
        return "image/webp"
    raise ValueError("Models are sent PNG, JPEG and WebP images; one of the images is none of them")
