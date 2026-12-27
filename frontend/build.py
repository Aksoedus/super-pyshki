"""Build the public landing from local, non-secret content. Python stdlib only."""

import json
import re
import shutil
from html import escape
from pathlib import Path
from string import Template

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"


def build() -> Path:
    content = json.loads((ROOT / "content/site.json").read_text(encoding="utf-8"))
    offers = content["offers"]
    if not 1 <= len(offers) <= 4:
        raise ValueError("Expected between one and four demo offers")
    rows = []
    flavors = []
    seen = set()
    for offer in offers:
        code = offer["code"]
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", code) or code in seen:
            raise ValueError("Invalid or duplicate offer code")
        seen.add(code)
        price = offer["price_minor"]
        if type(price) is not int or price <= 0 or price > 1_000_000 or price % 100:
            raise ValueError("Demo price must be a positive whole-ruble minor-unit integer")
        name, note, tag = (escape(offer[key], quote=True) for key in ("name", "note", "tag"))
        rows.append(f'''<div class="order-row" data-offer="{code}" data-price-minor="{price}">
          <div class="offer-copy"><label for="qty-{code}">{name}</label><p>{note}</p></div>
          <span class="unit-price">{price // 100} ₽<span> / шт.</span></span>
          <div class="quantity-control">
            <button type="button" data-step="-1" aria-label="Убрать одну пышку: {name}" disabled>−</button>
            <input id="qty-{code}" name="{code}" type="number" min="0" max="100" step="1" inputmode="numeric" value="0" aria-label="Количество: {name}">
            <button type="button" data-step="1" aria-label="Добавить одну пышку: {name}">+</button>
          </div>
        </div>''')
        flavors.append(f'''<div class="flavor-row" data-flavor="{code}"><div><h3>{name}</h3><p>{note}</p></div><span class="flavor-tag">{tag}</span></div>''')
    values = {key: escape(str(value), quote=True) for key, value in content.items() if key != "offers"}
    values.update(order_rows="\n".join(rows), flavor_rows="\n".join(flavors))
    template = Template((ROOT / "src/index.template.html").read_text(encoding="utf-8"))
    html = template.substitute(values)
    assets = ROOT / "assets"
    for path in assets.rglob("*"):
        if path.is_symlink() or path.name.startswith("."):
            raise ValueError("Symlinks and hidden assets are not allowed")
        if path.is_file() and path.suffix.lower() not in {".css", ".js", ".svg", ".webp", ".png", ".jpg", ".woff2"}:
            raise ValueError(f"Unexpected public asset: {path.name}")
    DIST.mkdir(exist_ok=True)
    shutil.copytree(assets, DIST / "assets", dirs_exist_ok=True)
    admin_source = ROOT / "admin"
    if admin_source.exists():
        (DIST / "admin").mkdir(exist_ok=True)
        for name in ("index.html", "setup.html", "login.html"):
            source = admin_source / name
            if source.is_symlink():
                raise ValueError("Symlinked admin source rejected")
            shutil.copyfile(source, DIST / "admin" / name)
    (DIST / "index.html").write_text(html, encoding="utf-8")
    (DIST / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    print(f"SSG build ready: {DIST / 'index.html'}", flush=True)
    return DIST


if __name__ == "__main__":
    build()
