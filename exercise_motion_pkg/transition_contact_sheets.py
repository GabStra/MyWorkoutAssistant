"""Transport verified transition exposures as numbered contact sheets."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

TRANSITION_EXPOSURES_PER_SHEET = 9


def _read_pinned(path, digest):
    data = Path(path).read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"Evidence bytes changed: {path}")
    return data


def _transition_sheets(decoded, plan, directory):
    keys = ("ordinal", "ptsTicks", "localTicks", "localSeconds")
    if ([tuple(row[k] for k in keys) for row in decoded]
            != [tuple(row[k] for k in keys) for row in plan["selected"]]
            or not decoded
            or any(row["planSha256"] != plan["planSha256"]
                   or row["sourceVideoSha256"] != plan["sourceVideoSha256"] for row in decoded)):
        raise ValueError("Transition exposures differ from verified plan")
    directory.mkdir(parents=True, exist_ok=True)
    paths, exposures = [], []
    width, height, label = 448, 252, 32
    font = ImageFont.load_default(size=24)
    for start in range(0, len(decoded), TRANSITION_EXPOSURES_PER_SHEET):
        group = decoded[start:start + TRANSITION_EXPOSURES_PER_SHEET]
        columns = min(3, len(group))
        canvas = Image.new("RGB", (columns * width, ((len(group) + columns - 1) // columns)
                                   * (height + label)), "#161616")
        pen = ImageDraw.Draw(canvas)
        tiles = []
        for i, row in enumerate(group):
            x, y = (i % columns) * width, (i // columns) * (height + label)
            data = _read_pinned(row["imagePath"], row["imageSha256"])
            with Image.open(BytesIO(data)) as original:
                tile = ImageOps.contain(original.convert("RGB"), (width, height),
                                        Image.Resampling.LANCZOS)
            left, top = x + (width - tile.width) // 2, y + label + (height - tile.height) // 2
            canvas.paste(tile, (left, top))
            pen.text((x + 8, y + 1), f"Tile {i + 1}  /  Frame {row['ordinal']}",
                     font=font, fill="white")
            tiles.append((left, top, left + tile.width, top + tile.height))
        buffer = BytesIO()
        canvas.save(buffer, "JPEG", quality=90, subsampling=0)
        data = buffer.getvalue()
        digest = sha256(data).hexdigest()
        path = directory / f"transition-{start:03d}-{digest[:16]}.jpg"
        path.write_bytes(data)
        paths.append(path)
        # Hash RGB pixels of the actual transported lossy JPEG crop, not the
        # pre-encoding bitmap or the original full-resolution PNG.
        with Image.open(BytesIO(data)) as transported:
            for i, (row, box) in enumerate(zip(group, tiles, strict=True)):
                exposures.append({
                    **row, "id": f"transition:{row['ordinal']}", "sampling": "transition",
                    "tileNumber": i + 1, "timestampSeconds": row["localSeconds"],
                    "sheetSha256": digest, "tileImageBox": box,
                    "tileRgbSha256": sha256(transported.crop(box).tobytes()).hexdigest(),
                })
    return paths, exposures


def _bind_transition(anchors, exposures, images, binder):
    # Existing binder verifies sheet hashes and derives 1-based attachment indexes.
    bound = binder([*anchors, *exposures], images)
    for frame in bound[len(anchors):]:
        data = _read_pinned(images[frame["image"] - 1], frame["sheetSha256"])
        with Image.open(BytesIO(data)) as sheet:
            if sha256(sheet.crop(frame["tileImageBox"]).tobytes()).hexdigest() != frame["tileRgbSha256"]:
                raise ValueError("Transition tile differs from bound sheet")
    return bound
