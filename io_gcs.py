import json
import os
import sys
import time
import urllib.request as u
from pathlib import Path
from urllib import parse

bucket = os.environ["BUCKET"]
prefix = os.environ["RUN"] + "/"


def request(url, data=None):
    for n in range(4):
        try:
            with u.urlopen(
                u.Request(
                    "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token",
                    headers={"Metadata-Flavor": "Google"},
                ),
                timeout=8,
            ) as r:
                token = json.load(r)["access_token"]
            with u.urlopen(
                u.Request(
                    url,
                    data=data,
                    headers={
                        "Authorization": "Bearer " + token,
                        "Content-Type": "application/octet-stream",
                    },
                ),
                timeout=90,
            ) as r:
                return r.read()
        except OSError:
            if n == 3:
                raise
            time.sleep(2**n)


base = "https://storage.googleapis.com/storage/v1/b/" + bucket + "/o"


def put(path, name):
    request(
        "https://storage.googleapis.com/upload/storage/v1/b/"
        + bucket
        + "/o?uploadType=media&name="
        + parse.quote(prefix + name, safe=""),
        Path(path).read_bytes(),
    )


def restore():
    page = ""
    while True:
        result = json.loads(
            request(
                base
                + "?"
                + parse.urlencode({"prefix": prefix + "frames/", "pageToken": page})
            )
        )
        for item in result.get("items", []):
            name = item["name"]
            file = Path("/tmp/frames") / Path(name).name
            if file.suffix == ".png" and file.stem.isdigit():
                file.write_bytes(
                    request(base + "/" + parse.quote(name, safe="") + "?alt=media")
                )
        page = result.get("nextPageToken")
        if not page:
            break


if __name__ == "__main__":
    if sys.argv[1] == "restore":
        restore()
    else:
        start = time.monotonic()
        put(*sys.argv[2:])
        print("UPLOAD", sys.argv[3], round(time.monotonic() - start, 3), flush=True)
