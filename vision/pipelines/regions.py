"""Locate the blue-bordered board and red dice tray in an overhead frame."""

from io import BytesIO

from ..board.pixels import components
from .zones import boxes_overlap


def has_blue_corners(image, bounds):
    left, top, right, bottom = bounds
    corner_width = max(1, round((right - left) / 5))
    corner_height = max(1, round((bottom - top) / 5))
    minimum_blue = corner_width * corner_height * 0.6
    for x in (left, right - corner_width):
        for y in (top, bottom - corner_height):
            pixels = image.crop((x, y, x + corner_width, y + corner_height)).tobytes()
            blue = sum(b >= r + 10 and b >= g + 6
                       for r, g, b in zip(pixels[0::3], pixels[1::3], pixels[2::3]))
            if blue < minimum_blue:
                return False
    return True


def search_image(image_bytes):
    from PIL import Image, ImageOps

    with Image.open(BytesIO(image_bytes)) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    size = list(image.size)
    image.thumbnail((500, 500), Image.Resampling.BILINEAR)
    return size, image


def color_mask(size, pixels, matches):
    from PIL import Image, ImageFilter

    active = bytes(255 if matches(r, g, b) else 0
                   for r, g, b in zip(pixels[0::3], pixels[1::3], pixels[2::3]))
    mask = Image.frombytes("L", size, active)
    # Bridge small seams between border pieces or interruptions in the rim.
    return mask.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))


def frame_box(bounds, search_size, frame_size, margin=0):
    left, top, right, bottom = bounds
    width, height = search_size
    scale_x, scale_y = frame_size[0] / width, frame_size[1] / height
    return [
        round(max(0, left - margin) * scale_x),
        round(max(0, top - margin) * scale_y),
        round(min(width, right + margin) * scale_x),
        round(min(height, bottom + margin) * scale_y),
    ]


def enclosed_pixels(mask):
    from PIL import ImageDraw, ImageOps

    # Pad the component crop so the flood starts outside even a solid outline.
    outline = ImageOps.expand(mask, border=1)
    ImageDraw.floodfill(outline, (0, 0), 128)
    return ImageOps.crop(outline, 1).point([255] + [0] * 255)


def board_water_bounds(water, land):
    from PIL import ImageChops

    width, height = water.size
    min_side = min(width, height) * 0.12
    best_box = None
    best_interior = 0
    for bounds, area in components(water.tobytes(), width, height):
        left, top, right, bottom = bounds
        # A component running off the frame can be the blue tabletop or the
        # entire overhead panel of a broadcast. Look for the land tiles instead.
        if left == 0 or top == 0 or right == width or bottom == height:
            continue
        box_width, box_height = right - left, bottom - top
        box_area = box_width * box_height
        if min(box_width, box_height) < min_side or not 0.75 <= box_width / box_height <= 1.33:
            continue
        if not 0.06 <= area / box_area <= 0.60:
            continue
        interior = enclosed_pixels(water.crop(bounds))
        interior_area = interior.histogram()[255]
        # Keep the crop tight enough that the tiles occupy much of its area.
        if interior_area <= best_interior or interior_area < box_area * 0.40:
            continue
        land_area = ImageChops.multiply(interior, land.crop(bounds)).histogram()[255]
        if land_area >= interior_area * 0.30:
            best_box, best_interior = bounds, interior_area
    return best_box


def blue_table_bounds(image, land):
    width, height = image.size

    best_box = None
    best_area = 0
    min_side = min(width, height) * 0.12
    for bounds, area in components(land.tobytes(), width, height):
        left, top, right, bottom = bounds
        box_width, box_height = right - left, bottom - top
        if area <= best_area or min(box_width, box_height) < min_side:
            continue
        if not (0.8 <= box_width / box_height <= 1.3 and 0.48 <= area / (box_width * box_height) <= 0.84):
            continue
        if has_blue_corners(image, bounds):
            best_box, best_area = bounds, area
    return best_box


def find_board(image, size, diagnostics):
    pixels = image.tobytes()
    land = color_mask(image.size, pixels, lambda r, g, b: r > b + 10 and g > b + 6)
    water = color_mask(image.size, pixels, lambda r, g, b: b >= r + 20 and b >= g + 12)
    bounds = board_water_bounds(water, land)
    if diagnostics is not None:
        diagnostics["mask"] = water if bounds is not None else land
    if bounds is not None:
        return frame_box(bounds, image.size, size, margin=1)

    # A blue tabletop can merge with the border in broadcast footage.
    bounds = blue_table_bounds(image, land)
    if bounds is None:
        return None
    left, top, right, bottom = bounds
    margin = round(max(right - left, bottom - top) * 0.025)
    return frame_box(bounds, image.size, size, margin)


def find_tray(image, size, board_bounds, diagnostics):
    from PIL import Image, ImageChops

    red = color_mask(image.size, image.tobytes(),
                     lambda r, g, b: r >= 60 and r >= 1.45 * g and r >= 1.35 * b)
    if diagnostics is not None:
        diagnostics["tray_mask"] = red

    width, height = image.size
    min_side = min(width, height) * 0.08
    best_box = None
    best_score = (False, 0)
    for bounds, area in components(red.tobytes(), width, height):
        left, top, right, bottom = bounds
        box_width, box_height = right - left, bottom - top
        box_area = box_width * box_height
        if min(box_width, box_height) < min_side or not 0.48 <= box_width / box_height <= 2.1:
            continue
        if left == 0 or top == 0 or right == width or bottom == height or area < box_area * 0.06:
            continue
        candidate = frame_box(bounds, image.size, size, margin=1)
        if board_bounds is not None and boxes_overlap(candidate, board_bounds):
            continue

        outline = red.crop(bounds)
        interior = enclosed_pixels(outline)
        silhouette = ImageChops.lighter(outline, interior)
        filled_area = silhouette.histogram()[255]
        # A square tray turned 45 degrees fills only half its axis-aligned box.
        if filled_area < box_area * 0.46:
            continue
        rotated = silhouette.transpose(Image.Transpose.ROTATE_180)
        if ImageChops.multiply(silhouette, rotated).histogram()[255] < filled_area * 0.85:
            continue
        # Prefer a visible rim, then the candidate with the largest footprint.
        score = (interior.histogram()[255] >= box_area * 0.18, filled_area)
        if score > best_score:
            best_box, best_score = candidate, score
    return best_box


def locate_board(image_bytes, *, diagnostics=None):
    """Return the frame size and a board box in original pixels, or a missing box."""
    size, image = search_image(image_bytes)
    return size, find_board(image, size, diagnostics)


def locate_tray(image_bytes, *, board_bounds=None, diagnostics=None):
    """Return the frame size and a tray box in original pixels, or a missing box."""
    size, image = search_image(image_bytes)
    return size, find_tray(image, size, board_bounds, diagnostics)


def locate_regions(image_bytes, *, diagnostics=None):
    """Find both regions from one decoded frame, with None for either missing box."""
    size, image = search_image(image_bytes)
    board = find_board(image, size, diagnostics)
    tray = find_tray(image, size, board, diagnostics)
    return size, {"board": board, "tray": tray}
