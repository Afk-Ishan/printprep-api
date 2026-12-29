# PrintPrep API

[![CI](https://github.com/Afk-Ishan/printprep-api/actions/workflows/ci.yml/badge.svg)](https://github.com/Afk-Ishan/printprep-api/actions/workflows/ci.yml)

A FastAPI + PostgreSQL backend service that turns raw graphic designs into print-ready transparent PNGs for screen printing and garment production. Built to solve real apparel prep workflows for my independent clothing brand (**Mothera**) — featuring adaptive 3D RGB background removal, halftone-safe despeckling, DPI print-readiness audits, JWT auth, and low-memory image processing tuned for 512 MB containers.

* **Live API Docs (Swagger UI):** https://printprep-api-8z1u.onrender.com/docs
* **Health Check:** https://printprep-api-8z1u.onrender.com/health

> **Cold-start note:** Hosted on Render's Free tier (Singapore). Idle instances spin down, so the first request after inactivity can take ~50 seconds to wake up.

---

## Engineering Highlights

* **3D RGB Color-Distance Segmentation (vs. 1D Grayscale):** Flattening colored backdrops to luminance causes dark artwork on saturated backgrounds (e.g., a dark maroon praying mantis on crimson red) to be discarded. Computing Euclidean distance in RGB space from the border median color with a MAD-based noise floor (`max(255 - lum_threshold, median + 6.0 * sigma)`) cleanly isolates foregrounds that are either darker *or* lighter than the backdrop.
* **Two-Pass Halftone-Safe Despeckle Filter:** Naive connected-component area thresholds wipe out small halftone dots. Instead, PrintPrep runs two passes:
  1. **3×3 neighbor filter (`>= 2`):** strips isolated 1-pixel grain specks.
  2. **15×15 box-sum density filter (`>= 15`):** removes sparse background dust clouds while keeping tightly clustered halftone dots and thin linework intact. In testing, this removed all 1,667 flanking dust pixels from the mantis cutout and preserved 99.85% (only 280 / 181,266 pixels trimmed) of a halftoned moth design.
* **~10× Peak RAM Reduction for 512 MB Containers:** On 64-bit Linux, naive full-frame `float32` distance arrays and `int64` `cumsum` integral images spiked to **396.1 MB** peak RAM on a `3000×3000` image (triggering OOM restarts under Render's 512 MB limit). Switching to 256-row chunked distance evaluation and separable `uint8` box sums (since `15×15 = 225 <= 255`) dropped peak RAM to **40.8 MB** (`51.5 MB` at `4000×3000`) with bit-exact output.

---

## Visual Output Examples


| Design | Output Preview | Mode | Notes |
| --- | --- | --- | --- |
| Halftoned Moth (`TONED`) | ![Halftoned moth output](docs/moth_mono_white.png) | `mono_white` | Dense halftone dots & katakana preserved cleanly (`782×960`) |
| Praying Mantis (`mantih`) | ![Mantis cutout](docs/mantis_clean_knockout.png) | `clean_knockout` | Saturated red grain stripped while keeping dark maroon limbs & purple/gold wings |
-->

---

## Tech Stack

| Layer | Technology |
| --- | --- |
| **API Framework** | Python 3.12, FastAPI (`fastapi[standard]`) |
| **Image Engine** | NumPy, Pillow |
| **Database & ORM** | SQLModel, `psycopg` v3 (PostgreSQL on Neon in prod, SQLite locally) |
| **Auth & Security** | OAuth2 Bearer JWT (`PyJWT`), Argon2 hashing (`pwdlib[argon2]`) |
| **Quality & CI** | `ruff` linting, `pytest`, GitHub Actions (`.github/workflows/ci.yml`) |
| **Deployment** | Docker, Render Web Service (Singapore), Neon Serverless Postgres (AWS Singapore) |

---

## API Endpoints

| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/health` | Public | Service health check |
| `POST` | `/auth/register` | Public | Register a user account (Argon2 password hash) |
| `POST` | `/auth/token` | Public | OAuth2 password flow returning a Bearer JWT |
| `POST` | `/jobs/inspect` | JWT | Validate upload and return a JSON print-readiness audit (nothing stored on disk) |
| `POST` | `/jobs/process` | JWT | Remove background, despeckle, auto-crop, record job in DB, and return a transparent PNG |
| `GET` | `/jobs` | JWT | Retrieve paginated job history for the authenticated user |

### Processing Parameters (`POST /jobs/process`)

* **`mode`:** `clean_knockout` (keeps original foreground colors), `mono_black`, or `mono_white` *(solid monochrome modes are designed for logos and pre-halftoned graphics; use `clean_knockout` for shaded full-color art in v1).*
* **`lum_threshold`** *(default: `210`):* sets the minimum RGB color-distance cutoff (`255 - lum_threshold`). Lower values are stricter; higher values keep subtler foreground pixels.
* **`alpha_cutoff`** *(default: `128`):* threshold applied when an uploaded image already contains transparency (`>1%` pixels with alpha `< 250`).
* **`target_width_in` / `target_dpi`:** used to evaluate print readiness and compute output audit headers.

### Response Headers

Processed PNG responses include print-audit metadata directly in HTTP headers:

* `X-Print-Status`
* `X-Output-Size`
* `X-Max-Width-In`
* `X-Job-Id`

---

## Project Structure

```text
printprep-api/
├── .github/workflows/
│   └── ci.yml              # Ruff lint + pytest on every push
├── app/
│   ├── __init__.py
│   ├── auth.py             # Argon2 hashing, JWT creation/verification
│   ├── config.py           # Environment settings loader
│   ├── database.py         # Engine & session setup (SQLite / Neon Postgres)
│   ├── main.py             # FastAPI routes & middleware
│   ├── models.py           # SQLModel tables & schemas
│   └── processor.py        # Low-RAM RGB distance & two-pass despeckle engine
├── docs/                   # Sample output PNGs (!docs/*.png allowed in .gitignore)
├── tests/
│   └── test_api.py         # Automated API & auth test suite
├── .dockerignore
├── .env.example
├── .gitignore
├── Dockerfile
├── pyproject.toml          # Ruff config & pytest pythonpath
└── requirements.txt
```

---

## Local Setup

### 1. Clone & install dependencies (PowerShell)

```powershell
git clone [https://github.com/Afk-Ishan/printprep-api.git](https://github.com/Afk-Ishan/printprep-api.git)
cd printprep-api
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure environment variables

Copy `.env.example` to `.env` and fill in your values:

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
```

| Variable | Example / Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./local.db` | Local SQLite DB or `postgresql+psycopg://...` for Neon Postgres |
| `JWT_SECRET` | *(64-char hex string)* | Signing key for Bearer JWT tokens |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | Token expiry window |
| `MAX_UPLOAD_MB` | `10` | Upload size cap |

### 3. Run checks & start the server

```powershell
ruff check .
pytest -v
fastapi dev app/main.py
```

Open `http://127.0.0.1:8000/docs` to register an account, click **Authorize**, and test `/jobs/inspect` and `/jobs/process`.

### Run with Docker

```powershell
docker build -t printprep-api .
docker run -p 8000:8000 --env-file .env printprep-api
```

---

## v2 Roadmap

* Built-in halftoning / dithering so `mono_black` and `mono_white` preserve shading on full-color artwork without external prep in Affinity.
* Optional root route (`GET /`) returning service metadata or redirecting to `/docs`.
* Optional ML segmentation fallback for complex photographic backgrounds where border-median sampling doesn't apply.
* Upgrade GitHub Actions steps (`actions/checkout`, `actions/setup-python`) to Node 24-native major releases to clear deprecation annotations.