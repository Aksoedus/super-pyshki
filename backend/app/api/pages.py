from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, HTMLResponse, PlainTextResponse

from app.db.database import ROOT
from app.security.sessions import session_for
from app.services.passkeys import setup_open

router = APIRouter(include_in_schema=False)
DIST = ROOT / "frontend/dist"


@router.get("/")
def landing(request: Request):
    # The page is prebuilt by SSG; this constant marker enables its API enhancement.
    html = (DIST / "index.html").read_text(encoding="utf-8")
    if request.state.public_site:
        html = html.replace('<meta name="robots" content="noindex, nofollow">', '<link rel="canonical" href="' + request.app.state.settings.public_origin + '/">')
    return HTMLResponse(html.replace('<body id="top">', '<body id="top" data-live="true">', 1))


@router.get("/robots.txt")
def robots(request: Request):
    if request.state.public_site:
        return PlainTextResponse("User-agent: *\nDisallow: /admin\nDisallow: /api/\nDisallow: /health\n")
    return FileResponse(DIST / "robots.txt", media_type="text/plain")


@router.get("/admin/login")
def login():
    return FileResponse(DIST / "admin/login.html", media_type="text/html")


@router.get("/admin/setup")
def setup(request: Request):
    return FileResponse(DIST / "admin/setup.html", media_type="text/html", status_code=200 if setup_open(request.app.state.database) else 410)


@router.get("/admin")
@router.get("/admin/")
def dashboard(request: Request):
    try:
        session_for(request, admin=True)
    except HTTPException:
        return RedirectResponse("/admin/login", status_code=303)
    return FileResponse(DIST / "admin/index.html", media_type="text/html")
