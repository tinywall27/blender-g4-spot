"""Explicit, one-time initialization. No keys are exported."""

import argparse

from cloud import BUCKET, PROJECT, ROOT, gc, require_project


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("step", choices=["apis", "identity", "roles", "bucket", "access"])
    cli.add_argument(
        "--region",
        choices=["asia-northeast1", "asia-southeast1", "us-central1"],
        default="asia-northeast1",
    )
    args = cli.parse_args()
    require_project()
    account = f"g4-render-worker@{PROJECT}.iam.gserviceaccount.com"
    member = "--member=serviceAccount:" + account
    bucket = "gs://" + BUCKET
    print(PROJECT, args.step, flush=True)
    if args.step == "apis":
        gc(
            "services",
            "enable",
            *[
                s + ".googleapis.com"
                for s in (
                    "compute",
                    "batch",
                    "iam",
                    "cloudresourcemanager",
                    "storage",
                    "logging",
                    "cloudquotas",
                )
            ],
            timeout=600,
        )
    elif args.step == "identity":
        gc(
            "iam",
            "service-accounts",
            "create",
            "g4-render-worker",
            "--display-name=Blender Batch worker",
        )
    elif args.step == "roles":
        for role in ("batch.agentReporter", "logging.logWriter"):
            gc(
                "projects",
                "add-iam-policy-binding",
                PROJECT,
                member,
                "--role=roles/" + role,
                "--condition=None",
            )
    elif args.step == "bucket":
        gc(
            "storage",
            "buckets",
            "create",
            bucket,
            "--location=" + args.region,
            "--uniform-bucket-level-access",
            "--public-access-prevention",
            "--soft-delete-duration=0",
        )
        gc(
            "storage",
            "buckets",
            "update",
            bucket,
            "--lifecycle-file=" + str(ROOT / "lifecycle.json"),
        )
    else:
        gc(
            "storage",
            "buckets",
            "add-iam-policy-binding",
            bucket,
            member,
            "--role=roles/storage.objectUser",
        )
    print("OK", args.step)


if __name__ == "__main__":
    main()
