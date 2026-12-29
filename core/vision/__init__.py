"""
core/vision — Fast, privacy-safe active-window screen context ("Eyes") for Hexvert.
"""
from core.vision.screen_capture import (
    DEFAULT_JPEG_QUALITY,
    DEFAULT_MAX_DIM,
    capture_active_screen,
    compress_pil_image,
    is_blank_frame,
)

__all__ = [
    "DEFAULT_JPEG_QUALITY",
    "DEFAULT_MAX_DIM",
    "capture_active_screen",
    "compress_pil_image",
    "is_blank_frame",
]
