"""Local OpenCV operations for the lab's still-image playground."""

from dataclasses import dataclass
from functools import lru_cache, partial
from math import isfinite
import re
from time import perf_counter

import cv2
import numpy as np

from ...board.layout.terrain import read_hex_layout
from ...board.registration import prepare_reference, register_board
from ...board.snapshot import projected_tile_width
from ...frame.locator import locate_board
from ...frame.images import image_size


@dataclass(eq=False, frozen=True)
class Photo:
    data: bytes
    pixels: np.ndarray


def decode_photo(data):
    size = image_size(data)
    pixels = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if pixels is None or list(pixels.shape[1::-1]) != size:
        raise ValueError("Could not decode the photo in OpenCV.")
    return Photo(data, pixels)


@lru_cache(maxsize=8)
def board_layout(photo):
    _, bounds = locate_board(photo.data)
    layout = read_hex_layout(photo.data, bounds)
    if layout["status"] != "aligned":
        raise ValueError("The board crop could not be found. Try Full image or use a clearer overhead photo.")
    return layout


def crop_bounds(photo, view):
    h, w = photo.pixels.shape[:2]
    if view == "full":
        return 0, 0, w, h
    layout = board_layout(photo)
    return geometry_bounds(photo, layout["intersections"], layout["edges"])


def geometry_bounds(photo, intersections, edges):
    h, w = photo.pixels.shape[:2]
    vertices = np.asarray(list(intersections.values()))
    padding = round(projected_tile_width(edges) * .19)
    left, top = np.maximum(0, np.floor(vertices.min(axis=0)).astype(int) - padding)
    right, bottom = np.minimum((w, h), np.ceil(vertices.max(axis=0)).astype(int) + padding + 1)
    return int(left), int(top), int(right), int(bottom)


def crop(photo, view):
    left, top, right, bottom = crop_bounds(photo, view)
    return photo.pixels[top:bottom, left:right]


@lru_cache(maxsize=3)
def align_reference(source, reference, view):
    if view == "full" or source is reference:
        if reference.pixels.shape != source.pixels.shape:
            raise ValueError("Full-image comparison needs two images with the same pixel dimensions.")
        return crop(reference, view), None, crop_bounds(source, view)

    ref_layout = board_layout(reference)
    features = prepare_reference(cv2.cvtColor(reference.pixels, cv2.COLOR_BGR2RGB), ref_layout)
    transform, geometry, _ = register_board(cv2.cvtColor(source.pixels, cv2.COLOR_BGR2RGB), features)
    if transform is None:
        raise ValueError("Alignment unavailable. Choose another view of the same board.")
    left, top, right, bottom = geometry_bounds(source, geometry[1], geometry[2])
    to_crop = np.array([[1, 0, -left], [0, 1, -top], [0, 0, 1]])
    matrix = to_crop @ transform.matrix
    size = right-left, bottom-top
    warped = cv2.warpPerspective(reference.pixels, matrix, size)
    valid = cv2.warpPerspective(np.full(reference.pixels.shape[:2], 255, np.uint8), matrix, size)
    return warped, valid == 255, (left, top, right, bottom)


def limit(value, name, low, high):
    if type(value) not in (int, float) or not low <= value <= high or not isfinite(value):
        raise ValueError(f"{name} must be between {low} and {high}.")
    return value


def kernel_size(value, name, maximum):
    if type(value) is not int or not 1 <= value <= maximum or value % 2 == 0:
        raise ValueError(f"{name} must be an odd integer between 1 and {maximum}.")
    return value


def select_filter(settings):
    method = settings.get("filter")
    if method == "none":
        return 1, None
    if method == "gaussian":
        size = kernel_size(settings.get("gaussianKernel"), "Gaussian kernel size", 51)
        sigma = float(limit(settings.get("sigma"), "Gaussian sigma", 0, 8))
        return (size if sigma else 1), partial(cv2.GaussianBlur, ksize=(size, size), sigmaX=sigma)
    if method == "median":
        size = kernel_size(settings.get("medianKernel"), "Median kernel size", 21)
        return size, partial(cv2.medianBlur, ksize=size)
    if method == "bilateral":
        size = kernel_size(settings.get("bilateralDiameter", 7), "Bilateral diameter", 21)
        sigma_color = float(limit(settings.get("bilateralColor", 25), "Bilateral color sigma", 1, 100))
        sigma_space = float(limit(settings.get("bilateralSpace", 5), "Bilateral space sigma", 1, 20))
        return size, partial(cv2.bilateralFilter, d=size, sigmaColor=sigma_color, sigmaSpace=sigma_space)
    raise ValueError("Choose a supported image filter.")


# BGR input to the color features used in the opening-photo experiment.
COLOR_AXES = np.array([[0, -1, 1], [-1, 1, 0], [1/6, 1/6, 1/6]], dtype=np.float32)


def color_mask(pixels, bgr, tolerance):
    differences = cv2.transform(pixels.astype(np.float32) - bgr, COLOR_AXES)
    distance_squared = np.einsum("ijk,ijk->ij", differences, differences)
    return cv2.inRange(distance_squared, 0, tolerance**2)


def change_mask(pixels, reference, valid, threshold):
    # Compensate for the median lighting change before thresholding.
    samples = pixels[::4, ::4].astype(np.int16) - reference[::4, ::4]
    if valid is not None:
        samples = samples[valid[::4, ::4]]
    else:
        samples = samples.reshape(-1, 3)
    shift = tuple(float(value) for value in np.median(samples, axis=0)) if len(samples) else (0., 0., 0.)
    corrected = cv2.add(reference, (*shift, 0.))
    difference = cv2.absdiff(pixels, corrected).max(axis=2)
    mask = cv2.inRange(difference, threshold, 255)
    if valid is not None:
        mask[~valid] = 0
    return mask


def run(source, reference, settings):
    start = perf_counter()
    view, mode = settings.get("view"), settings.get("mode")
    if view not in ("board", "full") or mode not in ("color", "change", "both"):
        raise ValueError("Choose a supported view and mask.")
    size, apply_filter = select_filter(settings)
    tolerance = float(limit(settings.get("tolerance"), "Color tolerance", 0, 100))
    threshold = int(limit(settings.get("change"), "Change threshold", 1, 255))
    color = settings.get("color")
    bgr = None
    if mode != "change":
        if not isinstance(color, str) or re.fullmatch(r"#[\da-fA-F]{6}", color, flags=re.ASCII) is None:
            raise ValueError("Choose a valid hex color.")
        bgr = np.array([int(color[i:i+2], 16) for i in (5, 3, 1)], dtype=np.float32)
    clean = settings.get("clean", False)
    if type(clean) is not bool:
        raise ValueError("Clean specks must be on or off.")
    aligned, valid = None, None
    if mode != "color":
        if reference is None:
            raise ValueError("Choose a reference image to compare changes.")
        aligned, valid, (left, top, right, bottom) = align_reference(source, reference, view)
        original = source.pixels[top:bottom, left:right]
    else:
        original = crop(source, view)
    filtered = apply_filter(original) if size > 1 else original
    mask = color_mask(filtered, bgr, tolerance) if bgr is not None else None
    if mode != "color":
        if size > 1:
            aligned = apply_filter(aligned)
            if valid is not None:
                footprint = np.ones((size, size), dtype=np.uint8)
                valid = cv2.erode(valid.astype(np.uint8), footprint).astype(bool)
        changed = change_mask(filtered, aligned, valid, threshold)
        mask = changed if mask is None else cv2.bitwise_and(mask, changed)
    if clean:
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    elapsed_ms = round((perf_counter() - start) * 1000)
    return filtered, mask, round(100 * cv2.countNonZero(mask) / mask.size, 2), elapsed_ms


def encode_png(pixels):
    ok, encoded = cv2.imencode(".png", pixels, [cv2.IMWRITE_PNG_COMPRESSION, 2])
    if not ok:
        raise ValueError("OpenCV could not encode the result.")
    return encoded.tobytes()
