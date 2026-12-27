"""Check pinned releases against PyPI vulnerability/yanked metadata, with TLS."""

import argparse
import json
import re
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock", default="backend/requirements-dev.lock")
    args = parser.parse_args()
    records = []
    for line in (ROOT / args.lock).read_text(encoding="utf-8-sig").splitlines():
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)", line)
        if not match:
            raise ValueError("Expected an exact, public PyPI version pin")
        name, version = match.groups()
        try:
            with urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=20) as response:
                data = response.read(5_000_001)
            if len(data) > 5_000_000:
                raise ValueError("Release metadata exceeded limit")
            metadata = json.loads(data)
            vulnerabilities = metadata["vulnerabilities"]
            yanked = bool(metadata["info"]["yanked"])
            ids = [entry["id"] for entry in vulnerabilities]
            state = "flagged" if ids or yanked else "clear"
            record = {"name": name, "version": version, "status": state, "vulnerability_ids": ids, "yanked": yanked}
        except Exception as error:
            record = {"name": name, "version": version, "status": "unchecked", "error_type": type(error).__name__}
        records.append(record)
        print(f"{record['status'].upper()}: {name}=={version}", flush=True)
    destination = ROOT / ".local/dependency-audit.json"
    destination.parent.mkdir(exist_ok=True)
    destination.write_text(json.dumps({"source": "PyPI release JSON metadata", "packages": records}, indent=2), encoding="utf-8")
    flagged = sum(record["status"] == "flagged" for record in records)
    unchecked = sum(record["status"] == "unchecked" for record in records)
    print(f"Packages: {len(records)}; flagged: {flagged}; unchecked: {unchecked}")
    if flagged or unchecked:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
