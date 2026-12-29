"""actions/screen_processor.py — One picture of the screen or from the camera, ready to be shown to the model."""
from __future__ import annotations

import cv2

from core.platform import get_platform_adapter

LARGEST = (1280, 720)
QUALITY = 82


def screen_picture() -> tuple[bytes, str]:
    return get_platform_adapter().capture_screen(mode="fullscreen")


def _camera_number() -> int:
    """The camera chosen in the settings; the first one found if none was chosen, which is then remembered."""
    from memory.config_manager import load_api_keys, update_api_keys
    chosen = load_api_keys().get("camera_index")
    if chosen is not None:
        return int(chosen)
    from core.camera_devices import list_cameras
    cameras = list_cameras()
    if not cameras:
        raise RuntimeError("No camera was found.")
    number = int(cameras[0]["index"])
    update_api_keys({"camera_index": number})
    return number


def camera_picture() -> tuple[bytes, str]:
    """Shares the camera with hand gestures and the live view instead of opening it a second time."""
    from core.camera_manager import get_camera_manager
    cameras, me = get_camera_manager(), "one picture"
    number = _camera_number()
    try:
        cameras.acquire(me, camera_index=number, width=640, height=480, fps=30)
        _, frame, _ = cameras.wait_for_frame(timeout=5.0, min_frame_id=0, copy=True, consumer_name=me)
        if frame is None:
            raise RuntimeError(cameras.get_state()[1] or f"Camera {number} gives no picture.")
    finally:
        cameras.release(me)
    shrink = min(1.0, LARGEST[0] / frame.shape[1], LARGEST[1] / frame.shape[0])
    if shrink < 1:
        frame = cv2.resize(frame, None, fx=shrink, fy=shrink, interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, QUALITY])
    if not ok:
        raise RuntimeError("The camera picture could not be saved.")
    return data.tobytes(), "image/jpeg"
