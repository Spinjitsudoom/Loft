"""The web server: the JSON API under /api and the web app for everything else."""

from __future__ import annotations

import errno
import logging
import sqlite3
import threading
import time
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, StrictInt

from . import auth, browse, folders, librivox, statuses, check, discussion, editing, flowbooks, joining, libsettings, library, lookups, notifications, openlibrary, book_requests, submissions, pages, reading, settings, shelves, txt, uploads
from .auth import User, admin_user, current_user
from .config import Config
from .covers import cover_path
from .db import session
from .sanitize import chapter_html
from . import activity, autofill, backups, comicmeta, covermatch, covertext, fixedpage, inbox, leavecalibre, loans, overview, ratings, removing, updates
from .scanner import Scanner, last_report

WEB_DIR = Path(__file__).parent / "web"
log = logging.getLogger(__name__)


class WebFiles(StaticFiles):
    """The web app's own files. Browsers may keep them but must check for a newer version each time
    (a quick "not modified" when nothing changed), so an update never leaves anyone on stale code."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


class Credentials(BaseModel):
    username: str = ""
    password: str = ""


class PasswordChange(BaseModel):
    current: str = ""
    new: str = ""


class AdminFlag(BaseModel):
    admin: bool


class NewPassword(BaseModel):
    password: str = ""


class FileIds(BaseModel):
    files: list[int]


class CalibreRoot(BaseModel):
    root: str


class CheckItem(BaseModel):
    kind: str = ""
    key: str = ""


class MergeIn(BaseModel):
    other: int


class ShelfName(BaseModel):
    name: str = ""


class SaveUpload(BaseModel):
    details: dict = {}
    cover_url: str | None = None
    right_to_left: bool = False


class CoverUrl(BaseModel):
    url: str = ""


class MessageIn(BaseModel):
    body: str = ""
    parent_id: int | None = None


class RequestIn(BaseModel):
    title: str = ""
    author: str = ""
    note: str = ""


class VoteIn(BaseModel):
    on: bool = True


class FulfilIn(BaseModel):
    book_id: int


class ReasonIn(BaseModel):
    reason: str = ""


class JoinIn(BaseModel):
    username: str
    password: str
    note: str = ""


class LayoutIn(BaseModel):
    split: bool | None = None
    wraparound: bool | None = None
    rtl: bool | None = None  # None leaves it as it was


class ArrangementIn(BaseModel):
    order: list[list] | None = None  # every page as [source page, half]; None puts the file's order back
    hidden: list[list] = []


class StatusIn(BaseModel):
    status: str


class RatingIn(BaseModel):
    stars: StrictInt | None


class ListeningIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    track: int
    seconds: float
    speed: float = 1.0
    at: float | None = None
    length: float | None = None   # the chapter's length as the player found it, for one archive.org left out


class ProgressIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    file_id: int
    page: int
    pages: int
    at: float | None = None
    locator: dict | None = None


class BookmarkIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    file_id: int
    page: int
    note: str = ""
    locator: dict | None = None


UNREADABLE = {
    "format": "This kind of book can’t be read here yet; download it instead.",
    "protected": "This book is protected and can’t be opened here.",
    "damaged": "This file is damaged and can’t be opened.",
}


def _signed_in(cfg: Config, request: Request, response: Response, user: User) -> dict:
    token = auth.make_token(cfg, user)
    # Over https (tailscale serve, a proxy) the cookie is marked so it's never sent over plain http.
    response.set_cookie(auth.COOKIE, token, max_age=auth.MAX_AGE, httponly=True, samesite="lax",
                        secure=request.url.scheme == "https")
    return {**user.json(), "token": token}


def create_app(cfg: Config, scan_on_start: bool = True) -> FastAPI:
    scanner = Scanner(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if scan_on_start:
            scanner.start()
            updater.start()
            backups.BackupKeeper(cfg).start()
            threading.Thread(target=librivox.rearrange_kept, args=(cfg,), name="loft-librivox-order",
                             daemon=True).start()   # audiobooks kept by 0.2.2rc1/rc2: chapters in order, once
        yield

    updater = updates.UpdateChecker(cfg)
    app = FastAPI(title="Loft", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.cfg = cfg
    app.state.scanner = scanner

    @app.middleware("http")
    async def note_use(request: Request, call_next):
        updates.used(request.method, request.url.path)  # for installing updates while nobody reads
        return await call_next(request)
    try:
        loans.fill_in(cfg)   # once, on upgrading: the books people are reading are checked out to them
    except Exception:
        log.exception("Couldn’t check out the books being read")

    @app.exception_handler(RequestValidationError)
    def invalid_request(request: Request, e: RequestValidationError):
        # Name the fields, but never echo the values back (they may not even be valid JSON, like infinity).
        fields = sorted({".".join(str(p) for p in err.get("loc", ())[1:]) or "body" for err in e.errors()})
        return JSONResponse({"detail": f"Some of what was sent isn’t valid: {', '.join(fields)}"}, status_code=422)

    @app.exception_handler(pages.Unreadable)
    def unreadable(request: Request, e: pages.Unreadable):
        return JSONResponse({"detail": UNREADABLE[e.kind], "reason": e.kind}, status_code=415)

    # ---------- signing in ----------

    @app.get("/api/ping")
    def ping(response: Response):
        """Says this is a Loft server: the Android app asks before saving an address. Anyone may ask
        (from the app's own start page, a different origin), and it says nothing about the library."""
        from importlib.metadata import PackageNotFoundError, version
        try:
            v = version("loft")
        except PackageNotFoundError:
            v = "dev"
        response.headers["Access-Control-Allow-Origin"] = "*"
        return {"app": "loft", "version": v}

    @app.get("/api/status")
    def status():
        lib = libsettings.get_library(cfg)
        return {"setup_needed": not auth.has_users(cfg), "name": lib["name"], "join_requests": lib["join_requests"],
                "version": updates.current_version()}

    @app.post("/api/setup")
    def setup(body: Credentials, request: Request, response: Response):
        if auth.has_users(cfg):
            raise HTTPException(409, "This library already has an admin")
        try:
            user = auth.create_user(cfg, body.username, body.password, admin=True)
        except ValueError as e:
            raise HTTPException(400, str(e))
        activity.note(cfg, "people.added", "set up Loft", user_id=user.id, details={"person": user.username})
        return _signed_in(cfg, request, response, user)

    @app.post("/api/login")
    def login(body: Credentials, request: Request, response: Response):
        ip = request.client.host if request.client else "?"
        locked = auth._locked_out(ip)   # tries while locked out aren't checked, so aren't logged either
        user = auth.authenticate(cfg, body.username, body.password, ip)
        if user is None:
            if not locked:
                activity.note(cfg, "sign_in.failed", "couldn’t sign in",
                              user_name=" ".join((body.username or "").split())[:100] or "(no name)", details={"ip": ip})
            raise HTTPException(401, "That name and password don’t match (or there were too many tries; wait 15 minutes)")
        activity.note(cfg, "sign_in.ok", "signed in", user_id=user.id, user_name=user.username)
        return _signed_in(cfg, request, response, user)

    @app.post("/api/logout")
    def logout(response: Response):
        response.delete_cookie(auth.COOKIE)
        return {"ok": True}

    @app.get("/api/me")
    def me(user: User = Depends(current_user)):
        # listen: the Listen page (LibriVox) is there, as online lookups are on
        return {**user.json(), "listen": bool(libsettings.get_library(cfg)["online_lookups"])}

    @app.get("/api/me/loans")
    def my_loans(user: User = Depends(current_user)):
        return loans.card(cfg, user.id)

    @app.post("/api/me/password")
    def change_password(body: PasswordChange, request: Request, response: Response, user: User = Depends(current_user)):
        try:
            updated = auth.change_password(cfg, user.id, body.current, body.new)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return _signed_in(cfg, request, response, updated)

    @app.post("/api/me/signout-everywhere")
    def signout_everywhere(request: Request, response: Response, user: User = Depends(current_user)):
        return _signed_in(cfg, request, response, auth.sign_out_everywhere(cfg, user.id))

    @app.get("/api/settings")
    def read_settings(user: User = Depends(current_user)):
        return settings.get_settings(cfg, user.id)

    @app.patch("/api/settings")
    def change_settings(patch: dict = Body(...), user: User = Depends(current_user)):
        try:
            return settings.update_settings(cfg, user.id, patch)
        except ValueError as e:
            raise HTTPException(400, str(e))

    # ---------- admin ----------

    # ---------- asking to join, and notifications ----------

    asked: dict[str, list[float]] = {}

    @app.post("/api/join")
    def join(body: JoinIn, request: Request):
        ip = request.client.host if request.client else ""
        recent = [t for t in asked.get(ip, []) if t > time.time() - 3600]
        if len(recent) >= 5:
            raise HTTPException(429, "Too many requests from here; try again in an hour")
        asked[ip] = recent + [time.time()]
        try:
            joining.ask(cfg, body.username, body.password, body.note)
        except ValueError as e:
            raise HTTPException(403 if "isn’t taking" in str(e) else 400, str(e))
        activity.note(cfg, "people.asked", "asked to join", user_name=auth.check_username(body.username))
        return {"ok": True}

    @app.get("/api/join-requests")
    def join_requests(_: User = Depends(admin_user)):
        return joining.waiting(cfg)

    @app.post("/api/join-requests/{request_id}/approve")
    def approve_join(request_id: int, me: User = Depends(admin_user)):
        try:
            person = joining.approve(cfg, request_id)
        except LookupError:
            raise HTTPException(404, "No such request")
        except ValueError as e:
            raise HTTPException(400, str(e))
        activity.note(cfg, "people.approved", f"approved {person.username}", user_id=me.id, user_name=me.username,
                      details={"person": person.username})
        return person.json()

    @app.delete("/api/join-requests/{request_id}")
    def decline_join(request_id: int, _: User = Depends(admin_user)):
        try:
            joining.decline(cfg, request_id)
        except LookupError:
            raise HTTPException(404, "No such request")
        return {"ok": True}

    @app.get("/api/notifications")
    def my_notifications(user: User = Depends(current_user)):
        return notifications.list_for(cfg, user.id)

    @app.post("/api/notifications/read")
    def read_notifications(user: User = Depends(current_user)):
        notifications.mark_read(cfg, user.id)
        return {"ok": True}

    @app.get("/api/users")
    def users(_: User = Depends(admin_user)):
        return [u.json() for u in auth.list_users(cfg)]

    @app.post("/api/users")
    def add_user(body: Credentials, me: User = Depends(admin_user)):
        try:
            person = auth.create_user(cfg, body.username, body.password)
        except ValueError as e:
            raise HTTPException(400, str(e))
        activity.note(cfg, "people.added", f"added {person.username}", user_id=me.id, user_name=me.username,
                      details={"person": person.username})
        return person.json()

    @app.delete("/api/users/{user_id}")
    def remove_user(user_id: int, me: User = Depends(admin_user)):
        if user_id == me.id:
            raise HTTPException(400, "You can’t remove your own account")
        person = auth.get_user(cfg, user_id)
        try:
            auth.delete_user(cfg, user_id)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if person is not None:
            activity.note(cfg, "people.removed", f"removed {person.username}", user_id=me.id,
                          user_name=me.username, details={"person": person.username})
        return {"ok": True}

    @app.patch("/api/users/{user_id}")
    def change_user(user_id: int, body: AdminFlag, me: User = Depends(admin_user)):
        before = auth.get_user(cfg, user_id)
        try:
            person = auth.set_admin(cfg, user_id, body.admin)
        except LookupError:
            raise HTTPException(404, "No such person")
        except ValueError as e:
            raise HTTPException(400, str(e))
        if before is not None and before.admin != person.admin:
            activity.note(cfg, "people.admin",
                          f"made {person.username} {'an admin' if person.admin else 'a member'}",
                          user_id=me.id, user_name=me.username, details={"person": person.username})
        return person.json()

    @app.post("/api/users/{user_id}/password")
    def reset_password(user_id: int, body: NewPassword, _: User = Depends(admin_user)):
        if auth.get_user(cfg, user_id) is None:
            raise HTTPException(404, "No such person")
        try:
            auth.set_password(cfg, user_id, body.password)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"ok": True}

    @app.post("/api/scan", status_code=202)
    def start_scan(_: User = Depends(admin_user)):
        scanner.start()
        scanner.trigger()
        return {"ok": True}

    @app.get("/api/scan")
    def scan_status(_: User = Depends(admin_user)):
        return {"running": scanner.running, "last": scanner.last.json() if scanner.last else None,
                "report": last_report(cfg)}

    @app.get("/api/library")
    def library_settings(_: User = Depends(admin_user)):
        return libsettings.get_library(cfg)

    @app.patch("/api/library")
    def change_library(patch: dict = Body(...), me: User = Depends(admin_user)):
        try:
            updated = libsettings.update_library(cfg, patch)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if patch:   # which settings, never what they were set to (some are keys)
            activity.note(cfg, "loft.settings", "changed library settings", user_id=me.id, user_name=me.username,
                          details={"fields": sorted(patch)})
        return updated

    # ---------- the activity log ----------

    @app.get("/api/activity")
    def activity_log(before: int | None = None, user: int | None = None, group: str | None = None,
                     _: User = Depends(admin_user)):
        return {**activity.listing(cfg, before=before, user_id=user, group=group), "out_now": loans.out_now(cfg)}

    # ---------- the inbox ----------

    def _inbox(call, *args, **kwargs):
        try:
            return call(cfg, *args, **kwargs)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/folders")
    async def folder_list(path: str = "", _: User = Depends(admin_user)):
        try:
            return await folders.listing_soon(cfg, path)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/inbox")
    def inbox_list(state: str = "need", page: int = 1, _: User = Depends(admin_user)):
        return _inbox(inbox.listing, state, page)

    @app.put("/api/inbox/upload")
    async def inbox_upload(request: Request, path: str = "", _: User = Depends(admin_user)):
        """An admin sends a file into the inbox; the inbox sorts it as usual."""
        too_big = HTTPException(413, "That file is too big (the most is 2 GB)")
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > uploads.MAX_UPLOAD:
            raise too_big
        try:
            temp, final = await run_in_threadpool(inbox.upload_target, cfg, path)
        except ValueError as e:
            raise HTTPException(400, str(e))
        size = 0
        try:
            f = await run_in_threadpool(temp.open, "wb")
            try:
                # Gathered into about 1 MB pieces and written on a worker thread, so a stalled
                # network share holds up this upload only, not everyone else's requests.
                piece = bytearray()
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > uploads.MAX_UPLOAD:
                        raise too_big
                    piece += chunk
                    if len(piece) >= 1 << 20:
                        await run_in_threadpool(inbox.write_chunk, f, bytes(piece))
                        piece.clear()
                if piece:
                    await run_in_threadpool(inbox.write_chunk, f, bytes(piece))
            finally:
                await run_in_threadpool(f.close)
            if size == 0:
                raise HTTPException(400, "That file is empty")
            saved = await run_in_threadpool(inbox.finish_upload, temp, final)
        except OSError as e:
            inbox.drop_temp(temp)
            if e.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1)):
                raise HTTPException(400, "The inbox’s drive is full.")
            raise HTTPException(400, f"Couldn’t save it: {inbox._why(e)}")
        except BaseException:
            inbox.drop_temp(temp)
            raise
        return {"path": saved.relative_to(libsettings.inbox_dir(cfg)).as_posix()}

    @app.post("/api/inbox/check", status_code=202)
    def inbox_check(_: User = Depends(admin_user)):
        scanner.inboxer.trigger()
        return {"ok": True}

    @app.get("/api/inbox/{row_id}/cover")
    def inbox_cover(row_id: int, w: int = 240, _: User = Depends(admin_user)):
        image = _inbox(inbox.cover_image, row_id, w)
        if image is None:
            raise HTTPException(404, "No cover")
        return Response(image, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    @app.post("/api/inbox/{row_id}/file")
    def inbox_file(row_id: int, body: dict = Body(...), user: User = Depends(admin_user)):
        locked = body.get("locked") or []
        if not isinstance(locked, list) or any(f not in editing.FIELDS for f in locked):
            raise HTTPException(400, "Locked fields must be book details")
        try:
            details = editing.clean_details(body.get("details") or {})
        except ValueError as e:
            raise HTTPException(400, str(e))
        if not details.get("title"):
            raise HTTPException(400, "Give it a title (or a series) first")
        _inbox(inbox.refuse_copy, row_id)
        book_id = _inbox(inbox.file_one, row_id, details, locked=locked)
        activity.note(cfg, "books.inbox_filed", "filed", user_id=user.id, user_name=user.username, book_id=book_id,
                      details={"after": "from the inbox"})
        return {"book_id": book_id}

    @app.post("/api/inbox/{row_id}/attach")
    def inbox_attach(row_id: int, user: User = Depends(admin_user)):
        book_id = _inbox(inbox.attach, row_id)
        activity.note(cfg, "books.inbox_filed", "added another file to", user_id=user.id, user_name=user.username,
                      book_id=book_id, details={"after": "from the inbox"})
        return {"book_id": book_id}

    @app.post("/api/inbox/{row_id}/copies")
    def inbox_to_copies(row_id: int, _: User = Depends(admin_user)):
        _inbox(inbox.to_copies, row_id)
        return {"ok": True}

    @app.delete("/api/inbox/{row_id}", status_code=204)
    def inbox_delete(row_id: int, user: User = Depends(admin_user)):
        name = _inbox(inbox.delete, row_id)
        activity.note(cfg, "books.inbox_deleted", f"deleted “{name}” from the inbox", user_id=user.id,
                      user_name=user.username)
        return Response(status_code=204)

    @app.get("/api/overview")
    def overview_figures(_: User = Depends(admin_user)):
        return overview.figures(cfg)

    # ---------- updates ----------

    @app.get("/api/updates")
    def update_status(_: User = Depends(admin_user)):
        return updates.status(cfg)

    @app.post("/api/updates/check")
    def check_updates(_: User = Depends(admin_user)):
        """Ask now. Downloading (when there's something to download) carries on in the background."""
        found = updates.check(cfg, download=False)
        if found["newer"] and found["can_install"] and not found["ready"]:
            threading.Thread(target=updates.check, args=(cfg,), name="loft-update-download", daemon=True).start()
            found = {**found, "downloading": True}
        return found

    # ---------- backups ----------

    @app.get("/api/backups")
    def backup_status(_: User = Depends(admin_user)):
        return backups.status(cfg)

    @app.post("/api/backups")
    def back_up_now(me: User = Depends(admin_user)):
        try:
            made = backups.make_now(cfg)
        except (OSError, sqlite3.Error):
            raise HTTPException(500, backups.status(cfg)["error"] or "Loft couldn’t back up the library")
        activity.note(cfg, "loft.backup", "made a backup", user_id=me.id, user_name=me.username,
                      details={"name": made.name})
        return {"name": made.name, **backups.status(cfg)}

    @app.get("/api/backups/{name}")
    def download_backup(name: str, _: User = Depends(admin_user)):
        try:
            p = backups.path_of(cfg, name)
        except backups.BackupError:
            raise HTTPException(404, "No such backup")
        return FileResponse(p, media_type="application/zip", filename=name)

    @app.post("/api/backups/{name}/restore")
    def restore_backup(name: str, me: User = Depends(admin_user)):
        """Put the library back as it was. What's there now is backed up first, so this can be undone."""
        try:
            safety = backups.restore(cfg, name)
        except backups.BackupError as e:
            raise HTTPException(400, str(e))
        threading.Thread(target=librivox.rearrange_kept, args=(cfg,), name="loft-librivox-order", daemon=True).start()
        # Written into the library as restored. The admin is named as they were; linked only when the
        # restored library still has them under the same number.
        same = auth.get_user(cfg, me.id)
        activity.note(cfg, "loft.restore", "restored a backup",
                      user_id=me.id if same and same.username == me.username else None, user_name=me.username,
                      details={"name": name, "before": safety.name})
        scanner.trigger()   # the books may have changed since the backup
        return {"before": safety.name, **backups.status(cfg)}

    @app.post("/api/updates/install", status_code=202)
    def install_update(me: User = Depends(admin_user)):
        try:
            return {"version": updates.install(cfg, by=me)}
        except (LookupError, ValueError) as e:
            raise HTTPException(409, str(e))

    # ---------- the library ----------

    @app.get("/api/home")
    def home(user: User = Depends(current_user)):
        return library.home(cfg, user)

    @app.get("/api/books")
    def books(kind: str | None = None, value: str | None = None, sort: str = "title", offset: int = 0,
              limit: int = 60, user: User = Depends(current_user)):
        try:
            return library.list_books(cfg, kind=kind, value=value, sort=sort, offset=max(0, offset),
                                      limit=min(max(1, limit), 200), user=user)
        except LookupError:
            raise HTTPException(404, "No such shelf")
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/books/{book_id}")
    def book(book_id: int, user: User = Depends(current_user)):
        b = library.get_book(cfg, book_id, user)
        if b is None:
            raise HTTPException(404, "No such book")
        return b

    def _edited(book_id: int, user: User) -> dict:
        b = library.get_book(cfg, book_id, user)
        if b is None:
            raise HTTPException(404, "No such book")
        return b

    @app.patch("/api/books/{book_id}")
    def edit_book(book_id: int, patch: dict = Body(...), user: User = Depends(admin_user)):
        try:
            editing.edit_book(cfg, book_id, patch)
        except LookupError:
            raise HTTPException(404, "No such book")
        except ValueError as e:
            raise HTTPException(400, str(e))
        fields = [k for k in editing.FIELDS if k in patch]
        if fields:
            activity.note(cfg, "books.edited", "edited the details of", user_id=user.id, user_name=user.username,
                          book_id=book_id, details={"fields": fields})
        return _edited(book_id, user)

    async def _body(request: Request, limit: int) -> bytes:
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > limit:
                raise HTTPException(413, "That file is too big")
        return bytes(data)

    @app.put("/api/books/{book_id}/cover")
    async def put_cover(book_id: int, request: Request, user: User = Depends(admin_user)):
        image = await _body(request, editing.MAX_COVER_BYTES)
        try:
            await run_in_threadpool(editing.set_cover, cfg, book_id, image)
        except LookupError:
            raise HTTPException(404, "No such book")
        except ValueError as e:
            raise HTTPException(400, str(e))
        await run_in_threadpool(_cover_logged, user, book_id, "changed the cover of")
        return await run_in_threadpool(_edited, book_id, user)

    def _cover_logged(user: User, book_id: int, text: str) -> None:
        activity.note(cfg, "books.cover", text, user_id=user.id, user_name=user.username, book_id=book_id)

    @app.delete("/api/books/{book_id}/cover")
    def delete_cover(book_id: int, user: User = Depends(admin_user)):
        try:
            editing.clear_cover(cfg, book_id)
        except LookupError:
            raise HTTPException(404, "No such book")
        _cover_logged(user, book_id, "removed the cover of")
        return _edited(book_id, user)

    def _lookup(call, *args, **kwargs):
        try:
            return call(cfg, *args, **kwargs)
        except openlibrary.LookupsOff as e:
            raise HTTPException(403, str(e))
        except openlibrary.LookupFailed as e:
            raise HTTPException(502, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/lookup")
    def lookup(title: str = "", author: str = "", isbn: str = "", comic: bool = False, lang: str = "",
               series: str = "", number: str = "", year: int = 0, month: int = 0, publisher: str = "", book: int = 0,
               inbox_file: int = Query(0, alias="inbox"), user: User = Depends(current_user)):
        hints = None
        if comic:
            given = comicmeta.Hints(series[:300], number[:20], year if 1000 <= year <= 3000 else None,
                                    month if 1 <= month <= 12 else None, publisher[:300])
            hints = given
            if book:
                # What the file says first, then what the form says (the admin may have just typed it),
                # then what's stored.
                from_file = comicmeta.book_hints(cfg, book, stored=False)
                stored = comicmeta.book_hints(cfg, book, file=False)
                hints = comicmeta.Hints(*(getattr(from_file, f) or getattr(given, f) or getattr(stored, f) for f in
                                          ("series", "number", "year", "month", "publisher", "volume")))
        errors: list = []
        where: list = []
        found = _lookup(lookups.search, title=title, author=author, isbn=isbn, comic=comic, lang=lang[:20], hints=hints,
                        errors=errors, asked=where)
        if comic and found and (book or (inbox_file and user.admin)):
            # Matches whose cover is this comic's come first. Pictures that take too long are skipped.
            path = autofill._comic_file(cfg, book) if book else inbox.file_path(cfg, inbox_file)
            dist: dict = {}

            def compare():
                cover = covermatch.file_cover(path) if path else None
                if cover:
                    covermatch.compare(cfg, cover, found, budget=3, into=dist)
            # The list doesn't wait more than 3 seconds for pictures; a slow one finishes in the background
            # (and is remembered for next time).
            worker = threading.Thread(target=compare, daemon=True, name="loft-cover-compare")
            worker.start()
            worker.join(timeout=3)
            for i, d in dict(dist).items():
                if d <= covermatch.MATCH:
                    found[i]["cover_match"] = True
            found = sorted(found, key=lambda c: not c.get("cover_match"))
        return {"matches": found, "unanswered": [{"source": n, "reason": str(e)} for n, e in errors],
                "asked": [{"source": "Comic Vine", "where": where}] if where else []}

    @app.get("/api/covertext")
    def covertext_state(_: User = Depends(admin_user)):
        return covertext.state(cfg)

    @app.post("/api/covertext/install")
    def covertext_install(_: User = Depends(admin_user)):
        covertext.install(cfg)
        return covertext.state(cfg)

    @app.delete("/api/covertext")
    def covertext_remove(_: User = Depends(admin_user)):
        covertext.remove(cfg)
        return covertext.state(cfg)

    @app.get("/api/lookup/description")
    def lookup_description(key: str = "", _: User = Depends(current_user)):
        return {"description": _lookup(openlibrary.description, key)}

    @app.post("/api/books/{book_id}/cover/lookup")
    def cover_from_lookup(book_id: int, body: CoverUrl, user: User = Depends(admin_user)):
        _edited(book_id, user)
        image = _lookup(openlibrary.fetch_cover, body.url)
        try:
            editing.set_cover(cfg, book_id, image)
        except ValueError as e:
            raise HTTPException(400, str(e))
        _cover_logged(user, book_id, "changed the cover of")
        return _edited(book_id, user)

    # ---------- adding books ----------

    @app.put("/api/uploads")
    async def upload(request: Request, name: str = "", user: User = Depends(current_user)):
        """Admins add books; members send them for approval (submissions). Either way a draft first."""
        try:
            token, path = await run_in_threadpool(uploads.new_draft, cfg, name, user.id, not user.admin)
        except ValueError as e:
            raise HTTPException(400, str(e))
        size = 0
        try:
            with path.open("wb") as f:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > uploads.MAX_UPLOAD:
                        raise HTTPException(413, "That file is too big (the most is 2 GB)")
                    f.write(chunk)
            if size == 0:
                raise HTTPException(400, "That file is empty")
            return await run_in_threadpool(uploads.read_draft, cfg, token)
        except BaseException:
            await run_in_threadpool(uploads.discard, cfg, token)
            raise

    def _draft_call(call, *args, **kwargs):
        try:
            return call(cfg, *args, **kwargs)
        except LookupError:
            raise HTTPException(404, "That upload has gone; add the file again")

    @app.get("/api/uploads/{token}/cover")
    def upload_cover(token: str, user: User = Depends(current_user)):
        path = _draft_call(uploads.draft_cover, token, user=user)
        if path is None:
            raise HTTPException(404, "No cover")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.post("/api/uploads/{token}/save")
    def save_upload(token: str, body: SaveUpload, user: User = Depends(admin_user)):
        _draft_call(uploads.draft_cover, token, user=user)  # theirs to save
        try:
            new = _draft_call(uploads.save, token, body.details, cover_url=body.cover_url or None,
                              right_to_left=body.right_to_left)
        except openlibrary.LookupFailed as e:
            raise HTTPException(502, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        activity.note(cfg, "books.added", "uploaded", user_id=user.id, user_name=user.username, book_id=new)
        return {"book_id": new}

    @app.post("/api/uploads/{token}/submit")
    def submit_upload(token: str, body: SaveUpload, user: User = Depends(current_user)):
        try:
            sid = _draft_call(submissions.submit, user, token, body.details,
                              cover_url=body.cover_url or None, right_to_left=body.right_to_left)
        except ValueError as e:
            raise HTTPException(400, str(e))
        activity.note(cfg, "requests.submitted", "suggested a book", user_id=user.id, user_name=user.username,
                      details={"title": " ".join(str(body.details.get("title", "")).split())})
        return {"id": sid}

    @app.delete("/api/uploads/{token}")
    def discard_upload(token: str, user: User = Depends(current_user)):
        try:
            _draft_call(uploads.discard, token, user=user)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"ok": True}

    # ---------- submissions: members' books waiting for an admin ----------

    def _submission_call(call, *args, **kwargs):
        try:
            return call(cfg, *args, **kwargs)
        except LookupError:
            raise HTTPException(404, "No such submission")
        except openlibrary.LookupFailed as e:
            raise HTTPException(502, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/submissions/mine")
    def my_submissions(user: User = Depends(current_user)):
        return submissions.mine(cfg, user.id)

    @app.get("/api/submissions")
    def waiting_submissions(_: User = Depends(admin_user)):
        return submissions.waiting(cfg)

    @app.post("/api/submissions/{sub_id}/approve")
    def approve_submission(sub_id: int, body: SaveUpload, me: User = Depends(admin_user)):
        new = _submission_call(submissions.approve, sub_id, body.details or None,
                               cover_url=body.cover_url, right_to_left=body.right_to_left)
        with activity.writing(cfg) as con:
            by = con.execute("SELECT COALESCE(u.username, 'someone') FROM submissions s "
                             "LEFT JOIN users u ON u.id = s.user_id WHERE s.id = ?", (sub_id,)).fetchone()[0]
            activity.record(con, "books.added", "added", user_id=me.id, user_name=me.username, book_id=new,
                            details={"after": f"(suggested by {by})"})
        return {"book_id": new}

    @app.post("/api/submissions/{sub_id}/decline")
    def decline_submission(sub_id: int, body: ReasonIn, _: User = Depends(admin_user)):
        _submission_call(submissions.decline, sub_id, body.reason)
        return {"ok": True}

    @app.delete("/api/submissions/{sub_id}")
    def withdraw_submission(sub_id: int, user: User = Depends(current_user)):
        _submission_call(submissions.withdraw, user, sub_id)
        return {"ok": True}

    # ---------- requests: books people would like ----------

    def _request_call(call, *args, **kwargs):
        try:
            return call(cfg, *args, **kwargs)
        except LookupError:
            raise HTTPException(404, "No such request")
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/requests")
    def list_requests(closed: bool = False, user: User = Depends(current_user)):
        return book_requests.listing(cfg, user.id, closed)

    @app.post("/api/requests")
    def ask_for_book(body: RequestIn, user: User = Depends(current_user)):
        rid = _request_call(book_requests.ask, user, body.title, body.author, body.note)
        with activity.writing(cfg) as con:
            title = con.execute("SELECT title FROM requests WHERE id = ?", (rid,)).fetchone()[0]
            activity.record(con, "requests.asked", f"asked for {title}", user_id=user.id, user_name=user.username)
        return {"id": rid}

    @app.post("/api/requests/{rid}/vote")
    def vote_request(rid: int, body: VoteIn, user: User = Depends(current_user)):
        _request_call(book_requests.vote, user.id, rid, body.on)
        return {"ok": True}

    @app.delete("/api/requests/{rid}")
    def remove_request(rid: int, user: User = Depends(current_user)):
        _request_call(book_requests.remove, user, rid)
        return {"ok": True}

    @app.post("/api/requests/{rid}/fulfil")
    def fulfil_request(rid: int, body: FulfilIn, me: User = Depends(admin_user)):
        _request_call(book_requests.fulfil, rid, body.book_id)
        with activity.writing(cfg) as con:
            title = con.execute("SELECT title FROM requests WHERE id = ?", (rid,)).fetchone()[0]
            activity.record(con, "requests.fulfilled", f"fulfilled the request for {title}", user_id=me.id,
                            user_name=me.username, book_id=body.book_id)
        return {"ok": True}

    @app.post("/api/requests/{rid}/decline")
    def decline_request(rid: int, body: ReasonIn, _: User = Depends(admin_user)):
        _request_call(book_requests.decline, rid, body.reason)
        return {"ok": True}

    # ---------- the stacks ----------

    @app.get("/api/stacks")
    def the_stacks(by: str = "series", status: str = "", section: str = "", author: str = "", format: str = "",
                   user: User = Depends(current_user)):
        try:
            return browse.stacks(cfg, user, by, status or None, section or None, author or None, format or None)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/sections")
    def library_sections(_: User = Depends(admin_user)):
        return browse.sections_report(cfg)

    # ---------- discussion about each book ----------

    def _talk_call(call, *args, **kwargs):
        try:
            return call(cfg, *args, **kwargs)
        except LookupError:
            raise HTTPException(404, "No such message or book")
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/books/{book_id}/discussion")
    def book_discussion(book_id: int, after: int = 0, user: User = Depends(current_user)):
        return _talk_call(discussion.thread, user, book_id, after)

    @app.post("/api/books/{book_id}/discussion")
    def post_message(book_id: int, body: MessageIn, user: User = Depends(current_user)):
        posted = _talk_call(discussion.post, user, book_id, body.body, body.parent_id)
        # That they commented, never what they said.
        activity.note(cfg, "discussion.comment", "commented on", user_id=user.id, user_name=user.username,
                      book_id=book_id)
        return posted

    @app.patch("/api/messages/{mid}")
    def edit_message(mid: int, body: MessageIn, user: User = Depends(current_user)):
        return _talk_call(discussion.edit, user, mid, body.body)

    @app.delete("/api/messages/{mid}")
    def remove_message(mid: int, user: User = Depends(current_user)):
        _talk_call(discussion.remove, user, mid)
        return {"ok": True}

    # ---------- shelves ----------

    def _shelf_call(call, *args):
        try:
            return call(cfg, *args)
        except LookupError:
            raise HTTPException(404, "No such shelf")
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/shelves")
    def list_shelves(user: User = Depends(current_user)):
        return shelves.list_shelves(cfg, user.id)

    @app.post("/api/shelves")
    def create_shelf(body: ShelfName, user: User = Depends(current_user)):
        return _shelf_call(shelves.create, user.id, body.name)

    @app.patch("/api/shelves/{shelf_id}")
    def rename_shelf(shelf_id: int, body: ShelfName, user: User = Depends(current_user)):
        return _shelf_call(shelves.rename, user.id, shelf_id, body.name)

    @app.delete("/api/shelves/{shelf_id}")
    def delete_shelf(shelf_id: int, user: User = Depends(current_user)):
        _shelf_call(shelves.delete, user.id, shelf_id)
        return {"ok": True}

    @app.put("/api/shelves/{shelf_id}/books/{book_id}")
    def shelve(shelf_id: int, book_id: int, user: User = Depends(current_user)):
        _shelf_call(shelves.add, user.id, shelf_id, book_id)
        return {"ok": True}

    @app.delete("/api/shelves/{shelf_id}/books/{book_id}")
    def unshelve(shelf_id: int, book_id: int, user: User = Depends(current_user)):
        _shelf_call(shelves.remove, user.id, shelf_id, book_id)
        return {"ok": True}

    # ---------- new books filled in by themselves ----------

    @app.get("/api/autofill")
    def autofilled(_: User = Depends(admin_user)):
        return {**autofill.overview(cfg), "running": scanner.filler.running}

    @app.post("/api/autofill/{book_id}/undo")
    def undo_autofill(book_id: int, me: User = Depends(admin_user)):
        try:
            autofill.undo(cfg, book_id, by=me)
        except LookupError:
            raise HTTPException(404, "Nothing to undo for that book")
        return {"ok": True}

    @app.post("/api/autofill/rest", status_code=202)
    def autofill_the_rest(_: User = Depends(admin_user)):
        queued = autofill.look_up_the_rest(cfg)
        if queued and scan_on_start:
            scanner.filler.trigger()
        return {"queued": queued}

    # ---------- leaving Calibre ----------

    @app.get("/api/calibre")
    def calibre_libraries(_: User = Depends(admin_user)):
        return leavecalibre.libraries(cfg)

    @app.post("/api/calibre/leave")
    def leave_calibre(body: CalibreRoot, me: User = Depends(admin_user)):
        try:
            return leavecalibre.leave(cfg, body.root, user_id=me.id)
        except ValueError as e:
            raise HTTPException(400, str(e))

    # ---------- the library check ----------

    @app.get("/api/check")
    def library_check(_: User = Depends(admin_user)):
        return check.problems(cfg)

    @app.get("/api/check/ignored")
    def ignored(_: User = Depends(admin_user)):
        return check.list_ignored(cfg)

    @app.post("/api/check/ignored")
    def ignore(body: CheckItem, _: User = Depends(admin_user)):
        try:
            check.ignore(cfg, body.kind, body.key)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"ok": True}

    @app.post("/api/check/files/{file_id}/retry")
    def check_file_again(file_id: int, _: User = Depends(admin_user)):
        try:
            return {"status": check.try_again(cfg, file_id)}
        except LookupError:
            raise HTTPException(404, "No such file")

    @app.delete("/api/check/files/{file_id}")
    def delete_check_file(file_id: int, me: User = Depends(admin_user)):
        try:
            return {"name": check.delete_file(cfg, file_id, user_id=me.id)}
        except LookupError:
            raise HTTPException(404, "No such file")
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/books/{book_id}/files")
    def delete_book_files(book_id: int, body: FileIds, me: User = Depends(admin_user)):
        try:
            return removing.delete_files(cfg, book_id, body.files, user_id=me.id)
        except LookupError:
            raise HTTPException(404, "No such book")
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/books/{book_id}")
    def delete_whole_book(book_id: int, me: User = Depends(admin_user)):
        try:
            return removing.delete_book(cfg, book_id, user_id=me.id)
        except LookupError:
            raise HTTPException(404, "No such book")
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/check/ignored")
    def unignore(body: CheckItem, _: User = Depends(admin_user)):
        try:
            check.unignore(cfg, body.kind, body.key)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"ok": True}

    @app.post("/api/books/{book_id}/merge")
    def merge(book_id: int, body: MergeIn, user: User = Depends(admin_user)):
        other = library.get_book(cfg, body.other, user)
        try:
            library.merge_books(cfg, book_id, body.other)
        except LookupError:
            raise HTTPException(404, "No such book")
        except ValueError as e:
            raise HTTPException(400, str(e))
        activity.note(cfg, "books.edited", "merged another copy into", user_id=user.id, user_name=user.username,
                      book_id=book_id, details={"other": other["title"] if other else ""})
        return _edited(book_id, user)

    @app.get("/api/search")
    def search(q: str = "", _: User = Depends(current_user)):
        return library.search(cfg, q)

    @app.get("/api/books/{book_id}/cover")
    def cover(book_id: int, w: int = 480, _: User = Depends(current_user)):
        p = cover_path(cfg, book_id, w)
        if p is None:
            raise HTTPException(404, "No cover")
        return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/api/files/{file_id}")
    def file(file_id: int, _: User = Depends(current_user)):
        with session(cfg.db_path) as con:
            row = con.execute("SELECT path FROM book_files WHERE id = ?", (file_id,)).fetchone()
        if row is None or not Path(row["path"]).is_file():
            raise HTTPException(404, "No such file")
        path = Path(row["path"])
        fallback = path.name.encode("ascii", "replace").decode().replace('"', "'")
        disposition = f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(path.name)}"
        return FileResponse(path, headers={"Content-Disposition": disposition})

    # ---------- reading ----------

    def _book_file(book_id: int, file_id: int) -> None:
        with session(cfg.db_path) as con:
            if not con.execute("SELECT 1 FROM books WHERE id = ?", (book_id,)).fetchone():
                raise HTTPException(404, "No such book")
            if not con.execute("SELECT 1 FROM book_files WHERE id = ? AND book_id = ?", (file_id, book_id)).fetchone():
                raise HTTPException(400, "That file isn’t part of this book")

    def _manifest(file_id: int) -> dict:
        try:
            return pages.manifest(cfg, file_id)
        except LookupError:
            raise HTTPException(404, "No such file")

    @app.get("/api/files/{file_id}/manifest")
    def file_manifest(file_id: int, _: User = Depends(current_user)):
        return _manifest(file_id)

    @app.patch("/api/files/{file_id}/layout")
    def file_layout(file_id: int, body: LayoutIn, _: User = Depends(admin_user)):
        try:
            return pages.set_layout(cfg, file_id, body.split, body.wraparound, body.rtl)
        except LookupError:
            raise HTTPException(404, "No such file")
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.patch("/api/files/{file_id}/arrangement")
    def file_arrangement(file_id: int, body: ArrangementIn, _: User = Depends(admin_user)):
        try:
            return pages.set_arrangement(cfg, file_id, body.order, body.hidden)
        except LookupError:
            raise HTTPException(404, "No such file")
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/files/{file_id}/piece")
    def file_piece(file_id: int, src: int, half: int | None = None, w: int = 200, _: User = Depends(admin_user)):
        """A page (or half of one) of the file, hidden or not, by where it is in the file: for arranging."""
        _manifest(file_id)
        try:
            path = pages.render_piece(cfg, file_id, src, half, min(max(w, 200), 2400))
        except IndexError:
            raise HTTPException(404, "No such page")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})

    @app.get("/api/files/{file_id}/pages/{index}")
    def file_page(file_id: int, index: int, w: int = 1200, _: User = Depends(current_user)):
        _manifest(file_id)
        try:
            path = pages.render_page(cfg, file_id, index, min(max(w, 600), 2400))
        except IndexError:
            raise HTTPException(404, "No such page")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})

    def _flow(file_id: int):
        try:
            return flowbooks.open_flow(cfg, file_id)
        except LookupError:
            raise HTTPException(404, "No such file")

    @app.get("/api/files/{file_id}/flow")
    def flow_outline(file_id: int, _: User = Depends(current_user)):
        book, version = _flow(file_id)
        with session(cfg.db_path) as con:
            fmt = con.execute("SELECT format FROM book_files WHERE id = ?", (file_id,)).fetchone()["format"]
        outline = {"file_id": file_id, "format": fmt, "version": version,
                   "chapters": [{"title": c.title} for c in book.chapters],
                   "toc": [{"title": t.title, "chapter": t.chapter, "anchor": t.anchor, "level": t.level} for t in book.toc]}
        if book.fixed:
            # Read as pages (js/fixed.js): each chapter is a page of the book, of this size; the plan says
            # which one (or which half, or a blank) each reader page shows, after the admin's page settings.
            # `version` stays the file's: pages and downloads don't change with the layout; layout_v does.
            m = pages.manifest(cfg, file_id)
            outline["fixed"] = {"sizes": [list(s) for s in book.fixed.sizes], "spread": book.fixed.spread,
                                "plan": m["plan"], "page_sizes": m["sizes"], "layout_v": m["layout_v"]}
            outline["rtl"] = m["rtl"]
            outline["toc"] = m["toc"]
            outline["layout"] = m["layout"]
            outline["arranged"] = m["custom"]
        return outline

    @app.get("/api/files/{file_id}/chapters/{n}")
    def flow_chapter(file_id: int, n: int, _: User = Depends(current_user)):
        book, version = _flow(file_id)
        if not 0 <= n < len(book.chapters):
            raise HTTPException(404, "No such chapter")
        chapter = book.chapters[n]
        try:
            raw = book.read(chapter.href)
        except (KeyError, OSError, zipfile.BadZipFile):
            raise pages.Unreadable("damaged")
        if book.fixed:   # a page of a picture book: the whole page, as its designer laid it out
            body = fixedpage.page_document(txt.decode(raw), base=chapter.href, book=book,
                                           resource_url=lambda p: f"/api/files/{file_id}/res/{quote(p)}")
            return Response(body, media_type="text/html; charset=utf-8", headers={
                "Cache-Control": "private, max-age=604800", "Content-Security-Policy": fixedpage.CSP,
                "X-Content-Type-Options": "nosniff"})
        body = chapter_html(txt.decode(raw), base=chapter.href, book=book,
                            image_size=lambda p: flowbooks.image_size(file_id, version, book, p),
                            resource_url=lambda p: f"/api/files/{file_id}/res/{quote(p)}")
        return Response(body, media_type="text/html; charset=utf-8", headers={
            "Cache-Control": "private, max-age=604800",
            "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"})

    @app.get("/api/files/{file_id}/res/{path:path}")
    def flow_resource(file_id: int, path: str, _: User = Depends(current_user)):
        book, _version = _flow(file_id)
        # Pictures, and the fonts a fixed-layout page's CSS names; never the book's pages or stylesheets.
        resource = book.images().get(path) or fixedpage.fonts(book).get(path)
        if resource is None:
            raise HTTPException(404, "No such picture")
        headers = {"Cache-Control": "private, max-age=604800", "X-Content-Type-Options": "nosniff"}
        if resource.media_type == "image/svg+xml":
            headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
        try:
            data = book.read(path)
        except (KeyError, OSError, zipfile.BadZipFile):
            raise pages.Unreadable("damaged")
        return Response(data, media_type=resource.media_type, headers=headers)

    @app.get("/api/books/{book_id}/status")
    def get_status(book_id: int, user: User = Depends(current_user)):
        try:
            return statuses.get_status(cfg, user.id, book_id)
        except LookupError:
            raise HTTPException(404, "No such book")

    @app.put("/api/books/{book_id}/status")
    def put_status(book_id: int, body: StatusIn, user: User = Depends(current_user)):
        try:
            return statuses.set_status(cfg, user.id, book_id, body.status)
        except LookupError:
            raise HTTPException(404, "No such book")
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/books/{book_id}/opened")
    def opened(book_id: int, user: User = Depends(current_user)):
        try:
            return statuses.opened(cfg, user.id, book_id)
        except LookupError:
            raise HTTPException(404, "No such book")

    @app.post("/api/books/{book_id}/loan")
    def check_out(book_id: int, user: User = Depends(current_user)):
        try:
            return loans.check_out(cfg, user.id, book_id)
        except LookupError:
            raise HTTPException(404, "No such book")

    @app.delete("/api/books/{book_id}/loan")
    def give_back(book_id: int, user: User = Depends(current_user)):
        try:
            return loans.give_back(cfg, user.id, book_id)
        except LookupError:
            raise HTTPException(404, "No such book")

    @app.put("/api/books/{book_id}/rating")
    def put_rating(book_id: int, body: RatingIn, user: User = Depends(current_user)):
        try:
            return ratings.rate(cfg, user.id, book_id, body.stars)
        except LookupError:
            raise HTTPException(404, "No such book")
        except ValueError as e:
            raise HTTPException(422, str(e))

    @app.put("/api/books/{book_id}/progress")
    def put_progress(book_id: int, body: ProgressIn, user: User = Depends(current_user)):
        _book_file(book_id, body.file_id)
        try:
            return reading.save_progress(cfg, user.id, book_id, file_id=body.file_id, page=body.page,
                                         pages=body.pages, at=body.at, locator=body.locator)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.put("/api/books/{book_id}/listening")
    def put_listening(book_id: int, body: ListeningIn, user: User = Depends(current_user)):
        try:
            return reading.save_listening(cfg, user.id, book_id, track=body.track, seconds=body.seconds,
                                          speed=body.speed, at=body.at, length=body.length)
        except LookupError:
            raise HTTPException(404, "No such audiobook")
        except ValueError as e:
            raise HTTPException(400, str(e))

    # ---------- LibriVox: audiobooks anyone signed in can find and play ----------

    def _librivox(call, *args):
        if not libsettings.get_library(cfg)["online_lookups"]:
            raise HTTPException(404, "Listening to LibriVox is off while online lookups are off")
        try:
            return call(cfg, *args)
        except openlibrary.LookupsOff:
            raise HTTPException(404, "Listening to LibriVox is off while online lookups are off")
        except openlibrary.LookupFailed as e:
            raise HTTPException(502, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/librivox/search")
    def librivox_search(q: str = "", page: int = 1, lang: str = "", _: User = Depends(current_user)):
        return _librivox(librivox.search, q[:200], max(1, min(page, 500)), lang[:40])

    @app.get("/api/listening")
    def your_audiobooks(user: User = Depends(current_user)):
        return library.my_audiobooks(cfg, user)

    @app.post("/api/librivox/{item}")
    def librivox_keep(item: str, _: User = Depends(current_user)):
        return {"book_id": _librivox(librivox.keep, item)}

    @app.get("/api/books/{book_id}/bookmarks")
    def get_bookmarks(book_id: int, user: User = Depends(current_user)):
        return reading.list_bookmarks(cfg, user.id, book_id)

    @app.post("/api/books/{book_id}/bookmarks")
    def post_bookmark(book_id: int, body: BookmarkIn, user: User = Depends(current_user)):
        _book_file(book_id, body.file_id)
        try:
            return reading.add_bookmark(cfg, user.id, book_id, file_id=body.file_id, page=body.page, note=body.note,
                                        locator=body.locator)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/bookmarks/{bookmark_id}")
    def remove_bookmark(bookmark_id: int, user: User = Depends(current_user)):
        if not reading.delete_bookmark(cfg, user.id, bookmark_id):
            raise HTTPException(404, "No such bookmark")
        return {"ok": True}

    # ---------- the web app ----------

    app.mount("/", WebFiles(directory=WEB_DIR, html=True), name="web")
    return app
