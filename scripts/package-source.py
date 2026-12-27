"""Export a source-only archive; never include local secrets, environments or logs."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT.parents[3] / "Results/Sites/landings/super-pyshki"
DIRECTORIES = {"backend", "frontend", "infra", "scripts", "docs", ".vscode"}
FILES = {"compose.local.yaml", "Dockerfile", "amvera.yml", "requirements.txt", "AMVERA-PLAN.md", "DOMAIN-PLAN.md", "PAYMENT-AUTOMATION-PLAN.md", "PAYMENT-AUTOMATION-REVIEW.md", "DEPLOY.md", ".env.example", ".dockerignore", ".gitignore", "AGENTS.md", "PLAN.md", "TECHNICAL-PLAN.md", "SECURITY-REVIEW.md", "README.md"}
SKIP_PARTS = {".venv", ".local", ".playwright-mcp", "__pycache__", ".pytest_cache", "node_modules", "backups", "certificates"}


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    destination = RESULTS / "super-pyshki-amvera-source.zip"
    count = 0
    with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
        for path in sorted(ROOT.rglob("*")):
            relative = path.relative_to(ROOT)
            if not path.is_file() or path.is_symlink() or any(part in SKIP_PARTS for part in relative.parts):
                continue
            if relative.parts[0] not in DIRECTORIES and str(relative) not in FILES:
                continue
            if relative.parts[:2] == ("frontend", "dist"):
                continue
            if path.name.startswith(".env") and relative.as_posix() != ".env.example":
                continue
            if path.suffix == ".pyc":
                continue
            archive.write(path, relative.as_posix())
            count += 1
    with ZipFile(destination) as archive:
        assert ".env" not in archive.namelist()
        assert ".env.example" in archive.namelist()
        assert all(not any(part in SKIP_PARTS for part in Path(name).parts) for name in archive.namelist())
    print(f"Source archive: {destination}; files: {count}; size: {destination.stat().st_size / 1024**2:.2f} MiB")


if __name__ == "__main__":
    main()
