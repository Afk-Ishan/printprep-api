from contextlib import asynccontextmanager

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
)
from fastapi.security import OAuth2PasswordRequestForm
from PIL import Image, UnidentifiedImageError
from sqlmodel import Session, col, select

from app.auth import create_access_token, get_current_user, hash_password, verify_password
from app.config import settings
from app.database import get_session, init_db
from app.models import PrintJob, TokenResponse, User, UserCreate, UserPublic
from app.processor import Mode, process_print_asset

ALLOWED_TYPES = {"image/png", "image/jpeg", "image/webp"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="PrintPrep API",
    description="Clean transparent artwork, invert for dark garments, and audit DPI.",
    version="1.0.0",
    lifespan=lifespan,
)


async def _read_image_bytes(file: UploadFile) -> bytes:
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(
            status_code=415,
            detail="Only PNG, JPEG, and WebP images are supported.",
        )
    max_bytes = settings.max_upload_mb * 1024 * 1024
    raw = await file.read(max_bytes + 1)
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(raw) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds {settings.max_upload_mb} MB limit.",
        )
    return raw


def _run_processor(
    raw: bytes,
    mode: Mode,
    target_width_in: float,
    target_dpi: int,
    lum_threshold: int,
    alpha_cutoff: int,
) -> tuple[bytes, dict]:
    try:
        return process_print_asset(
            raw_bytes=raw,
            mode=mode,
            target_width_in=target_width_in,
            target_dpi=target_dpi,
            lum_threshold=lum_threshold,
            alpha_cutoff=alpha_cutoff,
        )
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid image: {exc}") from exc


def _save_job(session: Session, owner_id: int, filename: str, report: dict) -> PrintJob:
    job = PrintJob(
        owner_id=owner_id,
        filename=filename[:255],
        mode=report["mode"],
        status=report["status"],
        original_size=report["original_size"],
        output_size=report["output_size"],
        target_dpi=report["target_dpi"],
        recommended_max_width_in=report["recommended_max_width_in"],
        recommended_max_height_in=report["recommended_max_height_in"],
        transparent_pct=report["transparent_pct"],
    )
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/auth/register", response_model=UserPublic, status_code=201)
def register(payload: UserCreate, session: Session = Depends(get_session)) -> User:
    existing = session.exec(select(User).where(User.username == payload.username)).first()
    if existing:
        raise HTTPException(status_code=409, detail="Username already taken.")
    user = User(username=payload.username, hashed_password=hash_password(payload.password))
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@app.post("/auth/token", response_model=TokenResponse)
def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    session: Session = Depends(get_session),
) -> TokenResponse:
    user = session.exec(select(User).where(User.username == form_data.username)).first()
    if user is None or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=401,
            detail="Incorrect username or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return TokenResponse(access_token=create_access_token(user.username))


@app.post("/jobs/inspect")
async def inspect_job(
    file: UploadFile = File(...),
    mode: Mode = Form(default="mono_white"),
    target_width_in: float = Form(default=10.0, gt=0, le=60),
    target_dpi: int = Form(default=300, ge=72, le=1200),
    lum_threshold: int = Form(default=210, ge=0, le=255),
    alpha_cutoff: int = Form(default=128, ge=1, le=254),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    raw = await _read_image_bytes(file)
    _, report = _run_processor(
        raw, mode, target_width_in, target_dpi, lum_threshold, alpha_cutoff
    )
    job = _save_job(session, current_user.id, file.filename or "upload.png", report)
    return {"job_id": job.id, **report}


@app.post("/jobs/process")
async def process_job(
    file: UploadFile = File(...),
    mode: Mode = Form(default="mono_white"),
    target_width_in: float = Form(default=10.0, gt=0, le=60),
    target_dpi: int = Form(default=300, ge=72, le=1200),
    lum_threshold: int = Form(default=210, ge=0, le=255),
    alpha_cutoff: int = Form(default=128, ge=1, le=254),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    raw = await _read_image_bytes(file)
    png_bytes, report = _run_processor(
        raw, mode, target_width_in, target_dpi, lum_threshold, alpha_cutoff
    )
    if report["status"] == "EMPTY_OUTPUT":
        raise HTTPException(
            status_code=422,
            detail="Output is completely transparent; adjust threshold or alpha cutoff.",
        )
    job = _save_job(session, current_user.id, file.filename or "upload.png", report)
    headers = {
        "X-Job-Id": str(job.id),
        "X-Print-Status": report["status"],
        "X-Output-Size": report["output_size"],
        "X-Max-Width-In": str(report["recommended_max_width_in"]),
        "Content-Disposition": f'attachment; filename="printprep_{job.id}.png"',
    }
    return Response(content=png_bytes, media_type="image/png", headers=headers)


@app.get("/jobs", response_model=list[PrintJob])
def list_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[PrintJob]:
    stmt = (
        select(PrintJob)
        .where(PrintJob.owner_id == current_user.id)
        .order_by(col(PrintJob.id).desc())
        .offset(offset)
        .limit(limit)
    )
    return list(session.exec(stmt).all())