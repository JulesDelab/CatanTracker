"""Local recording access with explicit estimated frame timing."""

from dataclasses import dataclass
from hashlib import sha256
import math
from pathlib import Path

from ..dataset.catalog import add_frame, finite_nonnegative, sha256 as file_hash
from ..reporting.artifacts import atomic_write


TIME_BASIS = "estimated_frame_index_over_fps; not exact VFR/event timing"
VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}


@dataclass(frozen=True)
class VideoFrame:
    image: bytes
    size: tuple
    index: int
    fps: float
    offset: float
    recording_sha256: str

    def metadata(self):
        return {"index": self.index, "fps": self.fps, "source_offset": self.offset,
                "recording_seconds": self.index / self.fps,
                "source_seconds": self.offset + self.index / self.fps, "time_basis": TIME_BASIS,
                "recording_sha256": self.recording_sha256, "image_sha256": sha256(self.image).hexdigest(),
                "size": self.size}


class Recording:
    def __init__(self, path, offset=0, digest=None):
        self.path = Path(path).resolve(strict=True)
        self.offset = finite_nonnegative(offset)
        self.digest = digest or file_hash(self.path)

    def __enter__(self):
        import cv2

        self.cv = cv2
        self.cap = cv2.VideoCapture(str(self.path))
        try:
            if not self.cap.isOpened():
                raise RuntimeError("Cannot decode local video.")
            self.fps = self.cap.get(cv2.CAP_PROP_FPS)
            count = self.cap.get(cv2.CAP_PROP_FRAME_COUNT)
            if not math.isfinite(self.fps) or self.fps <= 0 or not math.isfinite(count) or count < 1:
                raise RuntimeError("An estimated frame count and frame rate are required.")
            self.count = int(count)
        except BaseException:
            self.cap.release()
            raise
        return self

    def __exit__(self, *exc):
        self.cap.release()

    def frame(self, index):
        if type(index) is not int or not 0 <= index < self.count:
            raise ValueError("Frame index is outside the recording.")
        cv = self.cv
        if int(self.cap.get(cv.CAP_PROP_POS_FRAMES)) != index:
            self.cap.set(cv.CAP_PROP_POS_FRAMES, index)
        frame = self.read()
        if frame is None or frame.index != index:
            raise RuntimeError(f"Could not decode frame {index}.")
        return frame

    def read(self, *, jpeg=False):
        cv = self.cv
        ok, pixels = self.cap.read()
        if not ok:
            return None
        actual = max(0, int(self.cap.get(cv.CAP_PROP_POS_FRAMES)) - 1)
        ok, data = cv.imencode(".jpg" if jpeg else ".png", pixels)
        if not ok:
            raise RuntimeError("Could not encode the decoded frame.")
        return VideoFrame(data.tobytes(), (pixels.shape[1], pixels.shape[0]), actual,
                          self.fps, self.offset, self.digest)


def register_frame(db, media, frame, folder, crop=None):
    pixels = frame.image
    width, height = frame.size
    if crop is not None:
        from io import BytesIO
        from PIL import Image

        if (not isinstance(crop, (tuple, list)) or len(crop) != 4
                or any(type(n) is not int for n in crop)):
            raise ValueError("Use four integer crop coordinates.")
        left, top, right, bottom = crop
        if not (0 <= left < right <= width and 0 <= top < bottom <= height):
            raise ValueError("The crop must lie inside the decoded frame.")
        with Image.open(BytesIO(pixels)) as source:
            output = BytesIO()
            source.crop(crop).save(output, format="PNG")
        pixels = output.getvalue()
        width, height = right - left, bottom - top
    meta = frame.metadata()
    key = f"media_{media['id']:05d}_frame_{frame.index:09d}"
    if crop is not None:
        key += "_" + "_".join(map(str, crop))
    path = Path(folder) / f"{key}.png"
    if path.exists():
        if sha256(pixels).hexdigest() != file_hash(path):
            raise ValueError("The registered frame differs from the current decode.")
    else:
        atomic_write(path, pixels)
    return add_frame(db, media["source_id"], path, meta["source_seconds"], media["id"], TIME_BASIS,
                     width, height, decoded_frame=frame.index, crop_xyxy=crop)


def sample_video(db, args, output_dir):
    away = finite_nonnegative(args.every_seconds)
    if not away or args.limit <= 0:
        raise ValueError("Sampling interval and frame limit must be positive")
    start = finite_nonnegative(args.start_seconds)
    end = finite_nonnegative(args.end_seconds) if args.end_seconds is not None else None
    if end is not None and end <= start:
        raise ValueError("End time must follow start time")
    media = db.execute("SELECT * FROM media WHERE id=?", (args.media,)).fetchone()
    if not media:
        raise ValueError("Unknown media")
    if file_hash(media["path"]) != media["sha256"]:
        raise ValueError("Media changed since registration")
    ids = []
    with Recording(media["path"], media["source_start_seconds"], media["sha256"]) as recording:
        for index in range(args.limit):
            target = start + index * away
            if end is not None and target >= end:
                break
            recording.cap.set(recording.cv.CAP_PROP_POS_MSEC, target * 1000)
            frame = recording.read(jpeg=True)
            if frame is None:
                break
            path = Path(output_dir) / f"media_{args.media:05d}_frame_{frame.index:09d}.jpg"
            if not path.exists():
                atomic_write(path, frame.image)
            frame_id = add_frame(db, media["source_id"], path, frame.offset + frame.index / frame.fps, args.media,
                                 TIME_BASIS, *frame.size, decoded_frame=frame.index)
            if frame_id not in ids:
                ids.append(frame_id)
    return {"frame_ids": ids, "count": len(ids), "review": "unreviewed", "labels": "unlabelled",
            "timing": "Approximate. Retain continuous video for episode and roll/board timing evaluation."}
