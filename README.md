# Rain Burst Early Warning

Web-App (PWA) แจ้งเตือนความเสี่ยงน้ำท่วมจาก "ฝนระเบิด" รายตำบล

- ภาพรวมโครงการและกฎการทำงาน: [`CLAUDE.md`](CLAUDE.md)
- แผนงานทีละเฟส: [`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md)
- สรุป endpoint: [`docs/API.md`](docs/API.md)

สถานะตอนนี้คือ Phase 5: worker คำนวณคะแนนจากข้อมูลจำลอง, backend มี API สาธารณะ และหน้าเว็บมีแผนที่ความเสี่ยงกับหน้ารายละเอียดตำบล (ยังไม่มีการแจ้งเตือน)

## เริ่มใช้

ต้องมี Docker ที่รันอยู่ (Docker Desktop, OrbStack หรือ colima)

```bash
cp .env.example .env     # ทำครั้งแรกครั้งเดียว
docker compose up -d     # db + backend + worker + frontend
docker compose ps        # รอจน db, backend, frontend ขึ้นว่า healthy

docker compose exec backend alembic upgrade head          # สร้างตารางในฐานข้อมูล
docker compose exec backend python -m app.scripts.seed    # โหลดตำบลตัวอย่าง
```

ครั้งแรกใช้เวลาหลายนาทีเพราะต้อง build image

| เปิดอะไร | ที่ไหน |
|---|---|
| หน้าเว็บ | <http://localhost:3000> |
| ตรวจ API | <http://localhost:8000/health> ตอบ `{"status":"ok"}` |
| เอกสาร API (OpenAPI) | <http://localhost:8000/docs> |
| PostgreSQL | `localhost:5432` ผู้ใช้ รหัสผ่าน และชื่อฐานข้อมูลตาม `.env` (service อื่นใน Docker เรียกผ่าน `db:5432`) |

เปิดหน้าเว็บด้วย `localhost` ไม่ใช่ `127.0.0.1` เพราะ dev server ของ Next.js รับ hot reload จาก `localhost` เท่านั้น

ถ้าได้คำตอบแปลก ๆ เช่น `/health` ตอบ 404 ให้ดูหัวข้อ [เมื่อพอร์ตชน](#เมื่อพอร์ตชน)

```bash
docker compose logs -f backend   # ดู log ของ service ใด service หนึ่ง
docker compose down              # หยุดทั้งหมด ข้อมูลในฐานข้อมูลยังอยู่
docker compose down -v           # หยุดและลบข้อมูลทั้งหมด
```

## service ทั้งสี่

| service | คืออะไร |
|---|---|
| `db` | PostgreSQL 16 พร้อม PostGIS และ pgvector (เหตุผลอยู่ใน [ADR 001](docs/adr/001-postgres-image-postgis-pgvector.md)) |
| `backend` | FastAPI: `/health` และ API สาธารณะ `/api/v1/...` (areas, risk, alerts, status) ดู [docs/API.md](docs/API.md) และ `/docs` |
| `worker` | ดึงข้อมูลและคำนวณคะแนนทุกตำบลทุก `INGEST_INTERVAL_MINUTES` นาที (ดูหัวข้อ "worker" ด้านล่าง) |
| `frontend` | dev server ของ Next.js: แผนที่ความเสี่ยง (`/`) และรายละเอียดตำบล (`/area/{id}`) ดูหัวข้อ "หน้าเว็บ (frontend)" ด้านล่าง |

โค้ดใน `backend/` และ `frontend/` ถูก mount เข้า container แก้ไฟล์แล้ว `backend` และ `frontend` จะ reload เองภายในราว 2 วินาที ไม่ต้อง build ใหม่
ส่วน `worker` ไม่ reload เอง แก้โค้ดของ worker แล้วให้ `docker compose restart worker`

การ reload ใน Docker ใช้วิธี polling (วนตรวจไฟล์เป็นระยะ) เพราะบน macOS สัญญาณการแก้ไฟล์ส่งข้ามจากเครื่องเข้า container ได้ไม่แน่นอน
ฝั่ง frontend ปรับรอบการตรวจได้ที่ `FRONTEND_WATCH_POLL_MS` ใน `.env` (ตั้งเป็น `0` เพื่อปิด) ถ้าทำงานฝั่ง frontend เป็นหลัก
การรัน `pnpm dev` นอก Docker จะตอบสนองเร็วกว่า ซึ่งเป็นวิธีที่เอกสารของ Next.js แนะนำ

### เมื่อเพิ่มหรือเปลี่ยน dependency

container จะ sync dependency ตาม lock file ทุกครั้งที่ start จึงแค่ restart service นั้น

```bash
docker compose restart backend worker   # หลัง uv add ...
docker compose restart frontend         # หลัง pnpm add ...
```

เวอร์ชันของ uv ใน `backend/Dockerfile` ต้องตรงกับ uv ที่ใช้สร้าง `uv.lock` ถ้าอัปเกรด uv บนเครื่อง ให้แก้เลขเวอร์ชันใน Dockerfile ด้วย

### เมื่อพอร์ตชน

ทุกพอร์ตผูกกับ `127.0.0.1` และเปลี่ยนเลขได้ใน `.env` (`POSTGRES_PORT`, `BACKEND_PORT`, `FRONTEND_PORT`) แล้วรัน `docker compose up -d` อีกครั้ง

**Docker อาจไม่แจ้ง error เมื่อพอร์ตบนเครื่องถูกโปรแกรมอื่นใช้อยู่** (ยืนยันแล้วกับ colima) `docker compose ps` ยังขึ้นว่า healthy
แต่คำขอที่ส่งไปพอร์ตนั้นจะไปถึงโปรแกรมอื่นแทน อาการที่พบ เช่น `/health` ตอบ 404 หรือต่อฐานข้อมูลแล้วไม่พบผู้ใช้หรือ extension

ตรวจว่าพอร์ตเป็นของ container จริงหรือไม่ โดยหยุด service นั้นแล้วดูว่าพอร์ตยังตอบอยู่ไหม

```bash
docker compose stop db
nc -z 127.0.0.1 5432 && echo "มีโปรแกรมอื่นใช้พอร์ตนี้อยู่" || echo "พอร์ตนี้เป็นของ container"
docker compose start db
```

ดูว่าโปรแกรมไหนใช้พอร์ตอยู่ด้วย `sudo lsof -nP -iTCP:5432 -sTCP:LISTEN` (ต้องใช้ `sudo` จึงจะเห็นโปรแกรมของผู้ใช้อื่น เช่น PostgreSQL ที่ติดตั้งลงเครื่อง)

## ฐานข้อมูล

schema ถูกสร้างและแก้ไขด้วย migration ของ Alembic ใน `backend/alembic/versions/` เท่านั้น
migration ไม่รันเองตอน container เริ่ม ต้องสั่งเองหลัง `git pull` ที่มี migration ใหม่

```bash
docker compose exec backend alembic upgrade head    # ไล่ migration จนถึงล่าสุด
docker compose exec backend alembic current         # ดูว่าฐานข้อมูลอยู่ที่ revision ไหน
docker compose exec backend alembic check           # ตรวจว่า models กับฐานข้อมูลตรงกัน
```

เมื่อแก้ model ใน `backend/app/models/` ให้สร้าง migration คู่กันเสมอ แล้วอ่านและแก้ไฟล์ที่ได้ก่อนใช้

```bash
docker compose exec backend alembic revision --autogenerate -m "describe the change"
```

ข้อมูลตั้งต้นของตำบลอยู่ใน `backend/data/seed/` และโหลดด้วย `python -m app.scripts.seed` รันซ้ำได้โดยไม่เกิดแถวซ้ำ
ไฟล์ที่มีอยู่ตอนนี้เป็น**ตำบลสมมติ** ทั้งหมดและติดป้าย `is_simulated` รูปแบบไฟล์อยู่ใน [`backend/data/seed/README.md`](backend/data/seed/README.md)

## worker: ดึงข้อมูลและคำนวณคะแนน

worker ดึง observation จากแหล่งข้อมูลใน `INGEST_ADAPTERS` แล้วบันทึกคะแนนใหม่ลง `risk_score` ทุก `INGEST_INTERVAL_MINUTES` นาที (และทันทีที่เริ่ม)
ตอนนี้มีแหล่งเดียวคือ `mock` ซึ่งสร้าง**ข้อมูลจำลอง** (ฝน น้ำทะเล น้ำคลอง) และติด `is_simulated=true` ทุกแถว
แหล่งจริง (`xweather`, `tmd`, `tide`, `thaiwater`) ยังเป็นโครงที่รอรายละเอียด endpoint ถ้าใส่ไว้ใน `INGEST_ADAPTERS` worker จะไม่ยอมเริ่ม

```bash
docker compose exec worker python -m app.workers.scheduler --once                       # รันหนึ่งรอบแล้วจบ
docker compose exec worker python -m app.workers.scheduler --once --scenario rain_bomb  # จำลองฝนระเบิด
```

- `--scenario rain_bomb` จำลองฝนระเบิดพร้อมน้ำทะเลหนุน (ฝนราว 90 มม./ชม. น้ำทะเล 1.9 ม.) ตำบลตัวอย่างทั้งสองจะขึ้นระดับ high
  ข้อมูลซ้อมเก็บแยกเป็น source `mock_rain_bomb` รันแบบปกติครั้งถัดไปจึงกลับเป็นคะแนนปกติทันที
  ให้ worker หลักใช้ฉากนี้ตลอดด้วย `MOCK_SCENARIO=rain_bomb` ใน `.env` แล้ว `docker compose up -d worker`
  (`restart` ไม่อ่าน `.env` ใหม่) ตรวจได้จากบรรทัด log `worker started (... scenario rain_bomb ...)`
- ฝนระเบิดเริ่มนับจากตอนที่ process เริ่ม รัน `--once --scenario rain_bomb` ซ้ำหรือ restart worker จะเริ่มฝนระเบิดลูกใหม่
  ถ้าต้องการดูคะแนนค่อย ๆ ลดลง ให้ปล่อย worker ที่ใช้ `MOCK_SCENARIO=rain_bomb` ทำงานต่อเนื่องโดยไม่ restart
- ความสดของแต่ละแหล่งและคะแนนล่าสุดของแต่ละตำบลดูได้ที่ `GET /api/v1/status`
- worker ตรวจว่าฐานข้อมูลอยู่ที่ migration ล่าสุดก่อนทุกรอบ ถ้ายังไม่ได้ `alembic upgrade head` จะข้ามรอบนั้นและ log บอก
  (`--once` จบด้วย exit code 2) ส่วน `risk_weights.yaml` ที่ผิดทำให้ worker ไม่ยอมเริ่ม
- วิธีแปลง observation เป็นคะแนนอยู่ใน [docs/RISK_METHOD.md](docs/RISK_METHOD.md) ส่วนสัญญาของ adapter อยู่ใน [ADR 004](docs/adr/004-ingestion.md)

## รันโดยไม่ใช้ Docker

ต้องมี [uv](https://docs.astral.sh/uv/), Node.js 24 และ pnpm (`corepack enable pnpm`)
backend ที่รันบนเครื่องจะต่อฐานข้อมูลที่ `POSTGRES_HOST`:`POSTGRES_PORT` ใน `.env` (ค่าเริ่มต้นคือ db ของ compose ที่ `localhost:5432`)

```bash
# Backend
cd backend
uv sync
uv run alembic upgrade head                 # สร้างตาราง
uv run python -m app.scripts.seed           # โหลดตำบลตัวอย่าง
uv run uvicorn app.main:app --reload        # http://localhost:8000/health
uv run python -m app.workers.scheduler      # worker (หยุดด้วย Ctrl+C)
uv run python -m app.workers.scheduler --once --scenario rain_bomb   # หนึ่งรอบ ฉากฝนระเบิด

# Frontend
cd frontend
pnpm install
pnpm dev                                    # http://localhost:3000 (เรียก backend ที่ localhost:8000)
```

อย่ารัน service เดียวกันทั้งใน Docker และนอก Docker พร้อมกัน เพราะจะแย่งพอร์ตกัน

## หน้าเว็บ (frontend)

| หน้า | แสดงอะไร |
|---|---|
| `/` | แผนที่ (MapLibre) ระบายสีตำบลตาม tier พร้อมป้ายบนแต่ละตำบล และรายการการ์ดทุกตำบลใต้แผนที่ (ใช้ได้แม้แผนที่แสดงไม่ได้) |
| `/area/{รหัสตำบล}` | คะแนน เวลาอัปเดต เหตุผลภาษาไทยจาก `components` และกราฟคะแนนย้อนหลัง 48 ชม. |

- ทุกจุดที่มีคะแนนแสดงป้าย "ข้อมูลจำลอง" (`SimulatedBadge`) "ข้อมูลล่าช้า" และ "ข้อมูลไม่ครบ" (`StaleBadge`) บนการ์ดหรือแผนที่นั้นเอง
  พร้อมเวลาคำนวณเป็นเวลากรุงเทพ ป้ายบนแผนที่ของตำบลที่เป็นข้อมูลจำลองมีป้าย "จำลอง" ของตัวเอง
  และแถบเหนือแผนที่บอกว่าทั้งหน้าเป็นข้อมูลจำลอง หรือกี่ตำบลจากทั้งหมด (เมื่อมีตำบลจริงปนอยู่)
- หน้าที่เปิดค้างไว้ดึงคะแนนใหม่ทุกนาที โดยเช็กก่อนว่าเชื่อมต่อ server ได้ (`/ping`) ถ้าเชื่อมต่อไม่ได้
  จะคงคะแนนล่าสุดไว้บนหน้าพร้อมแถบ "เชื่อมต่อไม่ได้ ข้อมูลอาจไม่เป็นปัจจุบัน" แทนที่จะกลายเป็นหน้า error ของ browser
- ข้อความทั้งหมดอยู่ใน `frontend/messages/th.json` เรียกผ่าน `t("key", {param})` จาก `lib/i18n.ts`
  test จะ fail ถ้ามีอักษรไทยในไฟล์ `.ts`/`.tsx` (รวม comment) หรือใช้ key ที่ไม่มี
- เหตุผลภาษาไทยมาจาก `lib/reasons.ts` ซึ่งอ่านค่าที่ Risk Engine เก็บไว้เท่านั้น ไม่คำนวณคะแนนเอง เกณฑ์การแสดงผลอยู่ใน `REASON_DISPLAY_THRESHOLDS`
- วิธีดึงข้อมูล การ cache แผนที่ฐาน และเหตุผลของการตัดสินใจอยู่ใน [ADR 006](docs/adr/006-frontend-data-and-map.md)

ตัวแปรของ frontend (`pnpm dev` บนเครื่องไม่อ่าน `.env` ที่ root ให้ตั้งใน shell หรือ `frontend/.env.local`)

| ตัวแปร | ค่าเริ่มต้น | ความหมาย |
|---|---|---|
| `BACKEND_INTERNAL_URL` | `http://localhost:8000` | ที่อยู่ backend ที่ฝั่ง server ของ Next.js เรียก (ไม่ถูกส่งให้ browser) ใน docker compose เป็น `http://backend:8000` เสมอ |
| `NEXT_PUBLIC_MAP_STYLE_URL` | OpenFreeMap "liberty" | style ของแผนที่ฐาน ถ้าโหลดไม่ได้หรือ MapLibre ไม่รับ แผนที่ใช้พื้นหลังสีเรียบ สีและป้ายของตำบลแสดงครบเสมอ แม้ tile ของแผนที่ฐานช้าหรือเสีย |

browser เรียก `/api/v1/...` ที่ frontend เอง แล้ว Next.js ส่งต่อไปที่ `BACKEND_INTERNAL_URL` ค่าทั้งสองถูกอ่านตอนเริ่ม dev server
แก้แล้วต้องเริ่ม `pnpm dev` ใหม่ (ใน Docker: `docker compose up -d frontend`)

ถ้า backend บนเครื่องใช้พอร์ตอื่น เช่น 8010:

```bash
cd backend && uv run uvicorn app.main:app --port 8010
cd frontend && BACKEND_INTERNAL_URL=http://localhost:8010 pnpm dev
```

### test แบบ end-to-end (Playwright)

```bash
cd frontend
pnpm exec playwright install chromium   # ครั้งแรกครั้งเดียว
pnpm test:e2e
```

- รันบนหน้าจอขนาดมือถือ (Pixel 7 และ iPhone 13 บน Chromium) ไม่ต้องมีฐานข้อมูล backend หรืออินเทอร์เน็ต
  Playwright เปิด mock API (`e2e/mock-api.mjs` พอร์ต 3101) ที่เสิร์ฟ `e2e/fixtures.mts` และ Next.js dev พอร์ต 3100 ให้เอง
- พอร์ต 3100 และ 3101 ต้องว่าง ส่วน `pnpm dev` ที่พอร์ต 3000 รันค้างไว้ได้ เพราะ e2e ใช้ build directory แยก (`.next-e2e`)
- fixture มี type จาก OpenAPI ถ้าสัญญา API เปลี่ยน `pnpm typecheck` จะฟ้องให้แก้ fixture
  มีตำบลจำลอง 3 ตำบลและตำบลข้อมูลจริง 1 ตำบล (ทดสอบว่าป้าย "ข้อมูลจำลอง" มาจากข้อมูล) และ style แผนที่ฐานที่เสียสามแบบ
- test ตรวจว่าป้าย "ข้อมูลจำลอง" และ "ข้อมูลล่าช้า" มองเห็นชัดจริง (`expectClearlyVisible` ใน `e2e/helpers.ts`: อยู่ในจอทั้งหมด
  ไม่มีอะไรบัง ทึบแสง และ contrast ≥ 4.5:1) และตรวจการทำงานเมื่อออฟไลน์ด้วยนาฬิกาจำลองของ Playwright (`e2e/refresh.spec.ts`)
- ผลและ trace ของ test ที่ fail อยู่ใน `frontend/test-results/` (ดูด้วย `pnpm exec playwright show-trace <ไฟล์ trace.zip>`)

## ตรวจคุณภาพโค้ด

บนเครื่อง (ต้อง `uv sync` และ `pnpm install` ตามหัวข้อก่อนหน้าก่อน)

```bash
# Backend
cd backend
uv run ruff check . && uv run mypy app
uv run pytest -q

# Frontend
cd frontend
pnpm lint && pnpm typecheck && pnpm test
pnpm test:e2e                       # end-to-end บนหน้าจอมือถือ (ต้องติดตั้ง Chromium ก่อน)
```

หรือรันใน container ที่เปิดอยู่ โดยไม่ต้องติดตั้งอะไรบนเครื่อง

```bash
docker compose exec backend sh -c "ruff check . && mypy app && pytest -q"
docker compose exec frontend sh -c "pnpm lint && pnpm typecheck && pnpm test"
```

เมื่อเพิ่มหรือแก้ endpoint ต้อง generate typed client ของ frontend ใหม่ ถ้าลืม test ของ backend จะ fail
(container ของ backend mount `frontend/lib` แบบอ่านอย่างเดียวไว้ให้ test นี้) ยังไม่มี CI จึงต้องรัน test ก่อน commit

```bash
cd backend && uv run python -m app.scripts.export_openapi ../frontend/lib/openapi.json
cd ../frontend && pnpm gen:api
```

test ของ backend ต้องมี db ของ compose รันอยู่ (`docker compose up -d db`) เพราะทดสอบกับ PostgreSQL จริง
test ใช้ฐานข้อมูลแยกชื่อ `<POSTGRES_DB>_test` และ `<POSTGRES_DB>_migration_test` ซึ่งถูกสร้างใหม่ทุกครั้งที่รัน ข้อมูลในฐานข้อมูลหลักจะไม่ถูกแตะ

test ฝั่ง frontend ใช้ Vitest (`pnpm test`) และ Playwright (`pnpm test:e2e` ดูหัวข้อ "หน้าเว็บ (frontend)") ทั้งคู่ไม่ต้องมี backend รันอยู่

## ตัวแปรใน `.env`

มีไฟล์ `.env` ไฟล์เดียวที่ root ใช้ร่วมกันทุก service รายการทั้งหมดอยู่ใน [`.env.example`](.env.example)
ห้าม commit `.env` และเมื่อเพิ่มตัวแปรใหม่ต้องเพิ่มใน `.env.example` ด้วย

`POSTGRES_USER`, `POSTGRES_PASSWORD` และ `POSTGRES_DB` ถูก service `db` ใช้ตอนสร้างฐานข้อมูลครั้งแรกเท่านั้น
ส่วน backend และ worker อ่านค่าเดียวกันทุกครั้งที่เริ่ม เพื่อใช้ต่อฐานข้อมูล
ถ้าแก้ค่าใน `.env` หลังสร้างฐานข้อมูลไปแล้ว ฐานข้อมูลจะยังใช้ค่าเดิม และ backend จะต่อไม่ได้

## โครงสร้าง

```
├── docker-compose.yml     # dev environment ทั้งระบบ
├── .env.example
├── docs/                  # BUILD_PLAN, API, RISK_METHOD, adr/
├── backend/
│   ├── pyproject.toml     # dependency + config ของ ruff, mypy, pytest
│   ├── alembic/           # migration ของฐานข้อมูล (versions/)
│   ├── app/
│   │   ├── main.py        # FastAPI app
│   │   ├── api/           # route
│   │   ├── schemas/       # Pydantic schema
│   │   ├── core/          # config, db, logging
│   │   ├── models/        # SQLAlchemy models (ตารางทั้งหมด)
│   │   ├── services/
│   │   │   ├── risk_engine/   # คำนวณคะแนน (docs/RISK_METHOD.md)
│   │   │   └── ingestion/     # adapter ของแหล่งข้อมูล + mock (ADR 004)
│   │   ├── scripts/       # seed
│   │   └── workers/       # scheduler + รอบดึงข้อมูลและคำนวณ
│   ├── config/            # risk_weights.yaml: น้ำหนักและเกณฑ์ของ Risk Engine
│   ├── data/seed/         # ข้อมูลตั้งต้นของตำบล (ตอนนี้เป็นข้อมูลสมมติ)
│   └── tests/
├── frontend/
│   ├── app/               # หน้าเว็บ (App Router): / และ area/[tambonId]/
│   ├── components/        # RiskMap, RiskCard, SimulatedBadge, StaleBadge, ReasonList, ScoreHistoryChart
│   ├── lib/               # api.ts (typed client), backend.ts, loaders.ts, reasons.ts, i18n.ts, format.ts
│   │                      # api-schema.d.ts + openapi.json (generate)
│   ├── e2e/               # Playwright: mock-api.mjs + fixtures.mts + *.spec.ts
│   └── messages/th.json   # ข้อความ UI ภาษาไทยทั้งหมด
├── ml/                    # เฟส ML (ยังว่าง)
└── sensors/               # เฟสเซนเซอร์ (ยังว่าง)
```

โฟลเดอร์อื่นในหัวข้อ 4 ของ `CLAUDE.md` จะถูกสร้างเมื่อถึงเฟสของมัน

## แก้ปัญหา

| อาการ | วิธีแก้ |
|---|---|
| `required variable POSTGRES_USER is missing a value: Copy .env.example to .env first` | ยังไม่มี `.env` ให้ `cp .env.example .env` |
| `Cannot connect to the Docker daemon` | Docker ยังไม่ได้รัน ถ้าใช้ colima ให้ `colima start` |
| pytest ขึ้น `Cannot reach PostgreSQL ... Start the database first` | test ต้องใช้ฐานข้อมูลจริง ให้ `docker compose up -d db` |
| backend ขึ้น error ว่าไม่มีตาราง (`relation ... does not exist`) | ยังไม่ได้รัน migration ให้ `docker compose exec backend alembic upgrade head` |
| `/health` ตอบ 404 หรือต่อฐานข้อมูลได้แต่ไม่ใช่ของโปรเจกต์ | มีโปรแกรมอื่นใช้พอร์ตนั้นอยู่ ดูหัวข้อ [เมื่อพอร์ตชน](#เมื่อพอร์ตชน) |
| ฐานข้อมูลไม่มี extension `postgis` หรือ `vector` | สร้างเองได้โดยไม่เสียข้อมูล: `docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "CREATE EXTENSION IF NOT EXISTS postgis; CREATE EXTENSION IF NOT EXISTS vector;"'` |
| แก้ `POSTGRES_USER`, `POSTGRES_PASSWORD` หรือ `POSTGRES_DB` แล้ว backend ต่อฐานข้อมูลไม่ได้ | ฐานข้อมูลที่สร้างไปแล้วยังใช้ค่าเดิม ให้คืนค่าใน `.env` หรือถ้ายอมเสียข้อมูลได้ให้ `docker compose down -v` แล้ว `docker compose up -d` จากนั้นรัน migration และ seed ใหม่ |
| seed ขึ้น `run alembic upgrade head first` | ยังไม่ได้สร้างตาราง ให้ `docker compose exec backend alembic upgrade head` |
| แก้ Dockerfile แล้วไม่เห็นผล | `docker compose up -d --build` |
| build ล้มด้วย `failed to resolve source metadata ... i/o timeout` | Docker ติดต่อ Docker Hub ไม่ทัน (เน็ตช้าหรือหลุดชั่วคราว) ให้ลองใหม่ ถ้า build image ไว้แล้ว `docker compose up -d` ที่ไม่ใส่ `--build` ใช้ได้โดยไม่ต้องต่อเน็ต |
| แก้โค้ด frontend แล้วหน้าเว็บใน Docker ไม่เปลี่ยน | ตรวจว่า `FRONTEND_WATCH_POLL_MS` ใน `.env` ไม่ใช่ `0` แล้ว `docker compose up -d` |
| dependency ของ frontend ใน Docker เพี้ยน | ล้างเฉพาะ volume ของ frontend (ฐานข้อมูลไม่ถูกแตะ): `docker compose rm -sf frontend && docker volume rm rainburst_frontend_node_modules rainburst_frontend_next && docker compose up -d frontend` |

## ถ้าใช้ colima เป็น Docker runtime บน Mac

```bash
brew install colima docker docker-compose docker-buildx
colima start --cpu 4 --memory 4 --disk 40    # ครั้งแรก ครั้งต่อไปใช้ colima start เฉย ๆ
```

Homebrew จะแจ้งให้เพิ่ม `cliPluginsExtraDirs` ใน `~/.docker/config.json` เพื่อให้คำสั่ง `docker compose` ใช้ได้

- หลังรีบูตเครื่องต้อง `colima start` ก่อนใช้ `docker`
- ถ้าคำสั่ง `docker` ค้างไม่ตอบ แสดงว่า VM ของ colima ดับ ให้ `colima stop --force` แล้ว `colima start`
  ถ้า `colima stop --force` ค้างด้วย ให้ใช้ `LIMA_HOME=~/.colima/_lima limactl stop --force colima` แทน
  ข้อมูลใน volume ไม่หาย จากนั้น `docker compose up -d` อีกครั้ง
- ถอนออกทั้งหมด: `colima delete --data` (ลบ image และข้อมูลใน volume ด้วย) แล้ว `brew uninstall colima lima docker docker-compose docker-buildx`
  และลบ `~/.docker/config.json` ถ้าไฟล์นั้นมีแค่ `cliPluginsExtraDirs`
