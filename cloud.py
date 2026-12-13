import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess as sp
import tempfile
import time
import uuid
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent

PROJECT = os.environ.get("RENDER_PROJECT", "").strip()
if PROJECT and not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", PROJECT):
    raise SystemExit("Invalid RENDER_PROJECT")
PROJECT = PROJECT or "offline-plan"
REGION = "us-central1"
SPOT = {
    "us-central1": ("bcf", 1.738, 0.08),
    "asia-southeast1": ("ab", 2.27804, 0.15),
    "asia-northeast1": ("b", 2.11344, 0.15),
}
BUCKET = PROJECT + "-g4-render-tmp"
LOCATION = "--location=" + REGION


def require_project():
    if PROJECT == "offline-plan":
        raise SystemExit("Set RENDER_PROJECT before any cloud operation")


os.environ["PATH"] += os.pathsep + str(Path.home() / "google-cloud-sdk/bin")


def gc(*args, timeout=120):
    require_project()
    exe = shutil.which("gcloud.cmd" if os.name == "nt" else "gcloud")
    if not exe:
        raise SystemExit("Install Google Cloud CLI and restart your terminal")
    env = dict(
        os.environ, CLOUDSDK_CORE_PROJECT=PROJECT, CLOUDSDK_CORE_DISABLE_PROMPTS="1"
    )
    return sp.check_output(
        [exe, *args],
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=timeout,
    ).strip()


def g4_limit(items, region):
    fallback = 0
    for item in items:
        dims = item.get("dimensions", {})
        if dims.get("gpu_family") != "NVIDIA_RTX_PRO_6000":
            continue
        value = int(item.get("details", {}).get("value", 0))
        if dims.get("region") == region:
            return value
        if "region" not in dims and region in item.get("applicableLocations", []):
            fallback = value
    return fallback


def spot_limit(rows, region):
    default = 0
    for row in rows:
        dims = row.get("dimensions", {})
        value = int(row.get("details", {}).get("value", 0))
        if dims.get("region") == region:
            return value
        if not dims and region in row.get("applicableLocations", []):
            default = value
    return default


def quota(gpu):
    if gpu == "G4-SPOT":
        if REGION not in SPOT:
            raise SystemExit("Unsupported G4 Spot region")
        info = json.loads(
            gc(
                "quotas",
                "info",
                "describe",
                "PREEMPTIBLE-NVIDIA-RTX-PRO-6000-GPUS-per-project-region",
                "--service=compute.googleapis.com",
                "--project=" + PROJECT,
                "--format=json",
            )
        )
        limit = spot_limit(info["dimensionsInfos"], REGION)
        print("RTX PRO 6000", REGION, "Spot limit", limit, flush=True)
        if limit < 1:
            raise SystemExit("G4 Spot quota not active")
        checks = [(("project-info", "describe"), "GPUS_ALL_REGIONS")]
    elif gpu == "G4":
        if REGION != "us-central1":
            raise SystemExit("G4 profile requires us-central1")
        data = json.loads(
            gc(
                "quotas",
                "info",
                "describe",
                "GPUS-PER-GPU-FAMILY-per-project-region",
                "--service=compute.googleapis.com",
                "--project=" + PROJECT,
                "--format=json",
            )
        )
        limit = g4_limit(data["dimensionsInfos"], REGION)
        print("RTX PRO 6000", REGION, "on-demand limit", limit, flush=True)
        if limit < 1:
            raise SystemExit("G4 quota not active")
        checks = [(("project-info", "describe"), "GPUS_ALL_REGIONS")]
    elif gpu == "CPU":
        checks = [(("regions", "describe", REGION), "CPUS")]
    else:
        checks = [
            (("project-info", "describe"), "GPUS_ALL_REGIONS"),
            (("regions", "describe", REGION), "NVIDIA_" + gpu + "_GPUS"),
        ]
    for args, metric in checks:
        items = json.loads(gc("compute", *args, "--format=json(quotas)"))["quotas"]
        q = next(i for i in items if i["metric"] == metric)
        print(q, flush=True)
        if q["limit"] - q["usage"] < (16 if gpu == "CPU" else 1):
            raise SystemExit("Insufficient quota")


def pack(folder, entry, out):
    if (
        not (folder / entry).is_file()
        or Path(entry).suffix not in (".py", ".blend")
        or Path(entry).is_absolute()
        or ".." in Path(entry).parts
    ):
        raise SystemExit("Invalid entry")
    if folder.is_symlink():
        raise SystemExit("Symlink refused")

    def add(z, src, name):
        if src.is_symlink():
            raise SystemExit("Symlink refused")
        info = zipfile.ZipInfo(name)
        info.create_system = 3
        info.external_attr = 0o100644 << 16
        with src.open("rb") as source, z.open(info, "w", force_zip64=True) as dest:
            shutil.copyfileobj(source, dest)

    with zipfile.ZipFile(out, "w") as z:
        for name in ("render.py", "worker.sh", "io_gcs.py"):
            add(z, ROOT / name, name)
        for f in sorted(
            folder.rglob("*"), key=lambda f: f.relative_to(folder).as_posix()
        ):
            rel = f.relative_to(folder)
            if f.is_symlink():
                raise SystemExit("Symlink refused")
            if any(i.startswith(".") for i in rel.parts) or "__pycache__" in rel.parts:
                continue
            if f.is_file():
                if f.suffix.lower() not in [
                    ".blend",
                    ".py",
                    ".mp4",
                    ".mov",
                    ".mkv",
                    ".png",
                    ".jpeg",
                    ".jpg",
                    ".webp",
                    ".exr",
                    ".hdr",
                    ".wav",
                    ".abc",
                    ".obj",
                    ".mtl",
                    ".fbx",
                    ".glb",
                    ".tif",
                    ".tiff",
                ]:
                    raise SystemExit("Unsupported file: " + str(rel))
                print("input", rel)
                add(z, f, "input/" + rel.as_posix())
        if "input/" + entry not in z.namelist():
            raise SystemExit("Excluded entry")


BOOT = """#!/bin/bash
set -euo pipefail
mkdir -p /tmp/work
cd /tmp/work
apt-get update -qq
apt-get install -y -qq curl python3 ca-certificates
token=$(curl -fsS -H 'Metadata-Flavor: Google' http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
curl -fsS --retry 3 -H "Authorization: Bearer $token" "https://storage.googleapis.com/$BUCKET/$RUN/input.zip" -o input.zip
unset token
echo "$SHA  input.zip" | sha256sum -c -
python3 -m zipfile -e input.zip .
exec bash worker.sh
"""


def config(a, run, sha):
    policy = {
        "machineType": "g2-standard-4",
        "provisioningModel": "STANDARD",
        "bootDisk": {"sizeGb": 50, "type": "pd-balanced"},
    }
    zones = "abc"
    if a.gpu == "T4":
        policy.update(
            machineType="n1-standard-4",
            accelerators=[{"type": "nvidia-tesla-t4", "count": 1}],
        )
        zones += "f"
    if a.gpu == "CPU":
        policy.update(machineType="e2-standard-16")
        zones = "abcf"
    if REGION == "us-east1":
        zones = "bcd"
    if REGION.startswith("asia-") and a.gpu != "G4-SPOT":
        raise SystemExit("Asia profile requires G4-SPOT")
    if a.gpu in ("G4", "G4-SPOT"):
        if REGION not in SPOT:
            raise SystemExit("Unsupported G4 region")
        zones = SPOT[REGION][0]
        if a.gpu == "G4-SPOT":
            policy["provisioningModel"] = "SPOT"
        policy.update(
            machineType="g4-standard-48",
            bootDisk={"sizeGb": 80, "type": "hyperdisk-balanced"},
        )
    if getattr(a, "zone", None):
        if a.zone not in zones:
            raise SystemExit("GPU unavailable in this zone")
        zones = a.zone
    variables = {
        "DEVICE": a.gpu.split("-")[0],
        "BUCKET": BUCKET,
        "RUN": run,
        "SHA": sha,
        "ENTRY": a.entry,
        "FIRST": str(a.first),
        "LAST": str(a.last),
    }
    spec = {
        "runnables": [{"script": {"text": BOOT}}],
        "environment": {"variables": variables},
        "computeResource": {
            "cpuMilli": {"G4-SPOT": 48000, "G4": 48000, "CPU": 16000}.get(a.gpu, 4000),
            "memoryMib": 160000 if a.gpu.startswith("G4") else 13000,
        },
        "maxRetryCount": a.retry,
        "maxRunDuration": str(a.minutes * 60) + "s",
    }
    allocation = {
        "instances": [{"policy": policy, "installGpuDrivers": a.gpu in ("T4", "L4")}],
        "location": {"allowedLocations": ["zones/" + REGION + "-" + i for i in zones]},
        "serviceAccount": {
            "email": "g4-render-worker@" + PROJECT + ".iam.gserviceaccount.com"
        },
    }
    return {
        "taskGroups": [{"taskCount": 1, "parallelism": 1, "taskSpec": spec}],
        "allocationPolicy": allocation,
        "logsPolicy": {"destination": "CLOUD_LOGGING"},
    }


def state(job):
    return gc(
        "batch",
        "jobs",
        "describe",
        job,
        LOCATION,
        "--format=value(status.state)",
        timeout=25,
    )


def cancel(job):
    gc("batch", "jobs", "delete", job, LOCATION, "--quiet")


def watch(job, run, deadline):
    try:
        while time.monotonic() < deadline:
            try:
                s = state(job)
                print(time.strftime("%H:%M:%S"), s, flush=True)
                if s == "SUCCEEDED":
                    break
                if s in ("FAILED", "DELETION_IN_PROGRESS", "CANCELLED"):
                    raise SystemExit("Job failed: " + job)
            except (sp.CalledProcessError, sp.TimeoutExpired):
                pass
            time.sleep(20)
        else:
            cancel(job)
            raise SystemExit("Deadline reached")
    except KeyboardInterrupt:
        cancel(job)
        raise
    gc("storage", "cp", f"gs://{BUCKET}/{run}/result.mp4", job + ".mp4", timeout=600)


def main():
    global REGION, LOCATION
    p = argparse.ArgumentParser()
    p.add_argument(
        "action",
        choices=["plan", "submit", "status", "logs", "download", "cancel", "quota"],
    )
    p.add_argument("job", nargs="?")
    p.add_argument("--folder", type=Path, default=ROOT / "demo")
    p.add_argument("--entry", default="scene.py")
    p.add_argument(
        "--gpu", choices=["L4", "T4", "CPU", "G4", "G4-SPOT"], default="G4-SPOT"
    )
    p.add_argument("--region", choices=[*SPOT, "us-east1"], default="us-central1")
    p.add_argument("--zone", choices=["a", "b", "c", "d", "f"])
    p.add_argument("--first", type=int, default=1)
    p.add_argument("--last", type=int, default=300)
    p.add_argument("--minutes", type=int, choices=range(1, 31))
    p.add_argument("--retry", type=int, choices=[0, 1], default=0)
    p.add_argument("--approve", type=float, default=0)
    a = p.parse_args()
    a.entry = Path(a.entry).as_posix()
    if a.minutes is None:
        a.minutes = {
            "G4": 10,
            "G4-SPOT": 15 if a.region.startswith("asia-") else 20,
        }.get(a.gpu, 30)
    REGION = a.region
    LOCATION = "--location=" + REGION
    if a.action == "quota":
        return quota(a.gpu)
    if a.action not in ("submit", "plan"):
        if not re.fullmatch(r"r-[0-9a-f]{20}-[0-9a-f]{8}", a.job or ""):
            p.error("Invalid job")
        uri = "gs://" + BUCKET + "/" + a.job.rsplit("-", 1)[0]
        if a.action == "cancel":
            return cancel(a.job)
        if a.action == "download":
            return print(gc("storage", "cp", uri + "/result.mp4", a.job + ".mp4"))
        if a.action == "logs":
            uid = gc(
                "batch", "jobs", "describe", a.job, LOCATION, "--format=value(uid)"
            )
            return print(
                gc(
                    "logging",
                    "read",
                    f'labels.job_uid="{uid}"',
                    "--limit=50",
                    "--format=value(timestamp,textPayload)",
                )
            )
        print(state(a.job))
        objects = gc("storage", "ls", "--recursive", uri + "/")
        print(
            "frames:",
            sum(
                line.endswith(".png") and "/frames/" in line
                for line in objects.splitlines()
            ),
        )
        return
    if not 1 <= a.first <= a.last <= 999999:
        p.error("Frame range")
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "input.zip"
        pack(a.folder, a.entry, path)
        with path.open("rb") as f:
            sha = hashlib.file_digest(f, "sha256").hexdigest()
        run = (
            "r-"
            + hashlib.sha256(
                f"{sha}:{a.entry}:{a.first}:{a.last}:{a.gpu}".encode()
            ).hexdigest()[:20]
        )
        job = run + "-" + uuid.uuid4().hex[:8]
        if a.gpu == "G4-SPOT":
            if REGION not in SPOT:
                p.error("Unsupported G4 Spot region")
            _, rate, extra = SPOT[REGION]
        else:
            rate = {"G4": 4.50, "L4": 0.707, "T4": 0.54, "CPU": 0.54}[a.gpu]
            extra = 0.088 if REGION == "us-east1" else 0.08
        cost = round(rate * (a.minutes * (1 + a.retry) + 5) / 60 + extra, 3)
        print(job, "estimated USD", cost, flush=True)
        spec = config(a, run, sha)
        if a.action == "plan":
            return print(json.dumps(spec, indent=2))
        if not cost <= a.approve <= 2:
            p.error("Check estimate and approval")
        quota(a.gpu)
        gc("storage", "cp", str(path), f"gs://{BUCKET}/{run}/input.zip", timeout=900)
        file = Path(d) / "job.json"
        file.write_text(json.dumps(spec), encoding="utf-8")
        deadline = time.monotonic() + 60 * (a.minutes * (1 + a.retry) + 5)
        try:
            gc("batch", "jobs", "submit", job, LOCATION, "--config=" + str(file))
        except (sp.TimeoutExpired, KeyboardInterrupt):
            cancel(job)
            raise
        watch(job, run, deadline)


if __name__ == "__main__":
    main()
