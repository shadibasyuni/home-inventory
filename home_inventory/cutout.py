"""Puts a clothing photo on a plain white square. Runs on this device: the photo isn't sent anywhere.

The work happens in a separate short-lived process, so its memory is given back as soon as it finishes."""
import io, os, subprocess, sys, threading
from pathlib import Path

MODEL = Path(os.environ.get("INVENTORY_MODEL", "/app/models/silueta.onnx"))
SIDE, PAD = 900, 0.07
_one_at_a_time = threading.Lock()


def make(jpeg):
    from db import Invalid
    if not MODEL.is_file():
        raise Invalid("The background remover isn't installed. Reinstall or rebuild the app to add it.")
    if not _one_at_a_time.acquire(timeout=60):
        raise Invalid("Another photo is still being done. Try again in a moment.")
    try:
        r = subprocess.run([sys.executable, __file__], input=jpeg, capture_output=True, timeout=90)
    except subprocess.TimeoutExpired:
        raise Invalid("That took too long. Your original photo is unchanged.")
    finally:
        _one_at_a_time.release()
    if r.returncode == 3:
        raise Invalid("Couldn't tell the item from the background. Try a photo on a plain, contrasting surface.")
    if r.returncode or not r.stdout:
        print("Background removal failed:", r.returncode, r.stderr.decode(errors="replace")[-300:], flush=True)
        raise Invalid("The background couldn't be removed. Your original photo is unchanged.")
    return r.stdout


def _work(raw):
    import numpy as np
    import onnxruntime as ort
    from PIL import Image, ImageDraw, ImageFilter
    im = Image.open(io.BytesIO(raw), formats=["JPEG"]).convert("RGB")
    im.thumbnail((1200, 1200))
    a = np.asarray(im.resize((320, 320), Image.Resampling.LANCZOS), np.float32)
    a = (a / max(float(a.max()), 1.0) - (0.485, 0.456, 0.406)) / (0.229, 0.224, 0.225)
    o = ort.SessionOptions()
    o.enable_cpu_mem_arena = False
    o.log_severity_level = 3
    s = ort.InferenceSession(str(MODEL), o, providers=["CPUExecutionProvider"])
    m = s.run(None, {s.get_inputs()[0].name: a.transpose(2, 0, 1)[None].astype(np.float32)})[0][0, 0]
    if float(m.max()) < 0.5:
        return None
    m = np.clip((m - m.min()) / (m.max() - m.min()), 0, 1)
    solid = _main_parts(m > 0.5, np)
    if not 0.02 < solid.mean() < 0.97:
        return None
    # Pale stripes can read as background: fill any gap the remover was unsure of that is fully inside the item.
    outside = Image.fromarray((~solid).astype("uint8") * 255).convert("L")
    outside = Image.fromarray(np.pad(np.asarray(outside), 1, constant_values=255))
    ImageDraw.floodfill(outside, (0, 0), 128)
    holes = np.asarray(outside)[1:-1, 1:-1] == 255
    m = np.where(holes & (m > 0.12), 1.0, m)
    near = np.asarray(Image.fromarray(solid.astype("uint8") * 255).filter(ImageFilter.MaxFilter(7))) > 0
    m = np.where(near | holes, np.clip((m - 0.3) / 0.45, 0, 1), 0)
    mask = Image.fromarray((m * 255).astype("uint8")).resize(im.size, Image.Resampling.BICUBIC)
    box = mask.point(lambda v: 255 if v > 100 else 0).getbbox()
    im, mask = im.crop(box), mask.crop(box)
    k = SIDE * (1 - 2 * PAD) / max(im.size)
    size = tuple(max(1, round(v * k)) for v in im.size)
    im, mask = im.resize(size, Image.Resampling.LANCZOS), mask.resize(size, Image.Resampling.LANCZOS)
    page = Image.new("RGB", (SIDE, SIDE), "white")
    page.paste(im, ((SIDE - size[0]) // 2, (SIDE - size[1]) // 2), mask)
    out = io.BytesIO()
    page.save(out, "JPEG", quality=88)
    return out.getvalue()


def _main_parts(on, np):
    """Keeps the biggest shape and anything at least a fifth of its size (a second shoe), and drops specks."""
    label, sizes = np.zeros(on.shape, np.int32), [0]
    h, w = on.shape
    for y, x in zip(*np.nonzero(on)):
        if label[y, x]:
            continue
        n, todo, count = len(sizes), [(y, x)], 0
        label[y, x] = n
        while todo:
            b, c = todo.pop()
            count += 1
            for p, q in ((b + 1, c), (b - 1, c), (b, c + 1), (b, c - 1)):
                if 0 <= p < h and 0 <= q < w and on[p, q] and not label[p, q]:
                    label[p, q] = n
                    todo.append((p, q))
        sizes.append(count)
    keep = [n for n, c in enumerate(sizes) if n and c >= max(sizes) / 5]
    return np.isin(label, keep)


if __name__ == "__main__":
    result = _work(sys.stdin.buffer.read())
    if not result:
        sys.exit(3)
    sys.stdout.buffer.write(result)
