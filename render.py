import os
import pathlib
import subprocess
import time

import bpy

print(
    "SCENE_READY_SECONDS",
    round(time.time() - float(os.environ["SCENE_START"]), 3),
    flush=True,
)
s = bpy.context.scene
s.render.engine = "CYCLES"
if os.environ["DEVICE"] == "CPU":
    s.cycles.device = "CPU"
    print("CPU mode", flush=True)
else:
    p = bpy.context.preferences.addons["cycles"].preferences
    for kind in ["OPTIX"] if os.environ["DEVICE"] == "G4" else ["OPTIX", "CUDA"]:
        p.compute_device_type = kind
        p.refresh_devices()
        for d in p.devices:
            d.use = d.type == kind
        if any(d.use for d in p.devices):
            print("GPU", kind, [d.name for d in p.devices if d.use], flush=True)
            break
    else:
        raise RuntimeError("No Cycles GPU")
    s.cycles.device = "GPU"
    if kind == "OPTIX" and s.cycles.use_denoising:
        s.cycles.denoiser = "OPTIX"
        print("DENOISER", s.cycles.denoiser, flush=True)
    s.render.use_persistent_data = True
s.render.image_settings.file_format = "PNG"
s.render.image_settings.color_mode = "RGB"
s.render.resolution_x, s.render.resolution_y, s.render.resolution_percentage = (
    1920,
    1080,
    100,
)
s.render.fps, s.render.fps_base = 30, 1
s.render.use_file_extension = True
s.render.image_settings.compression = 10


def finish(pending):
    if pending is None:
        return
    frame, proc = pending
    status = proc.wait()
    if status:
        raise RuntimeError(f"Upload failed for frame {frame}, exit {status}")
    print("CHECKPOINT", frame, flush=True)


# One child process can upload while Blender renders the next frame.
pending = None
try:
    for frame in range(int(os.environ["FIRST"]), int(os.environ["LAST"]) + 1):
        path = pathlib.Path("/tmp/frames") / f"{frame:06}.png"
        if path.exists():
            continue
        start = time.monotonic()
        s.frame_set(frame)
        s.render.filepath = str(path)
        ready = time.monotonic()
        bpy.ops.render.render(write_still=True)
        print(
            "FRAME",
            frame,
            "scene_update_s",
            round(ready - start, 3),
            "render_and_save_s",
            round(time.monotonic() - ready, 3),
            flush=True,
        )
        finish(pending)
        pending = None
        pending = (
            frame,
            subprocess.Popen(
                [
                    "python3",
                    "/tmp/work/io_gcs.py",
                    "put",
                    str(path),
                    "frames/" + path.name,
                ]
            ),
        )
finally:
    finish(pending)
