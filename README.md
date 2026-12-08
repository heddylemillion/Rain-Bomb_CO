<<<<<<< HEAD
# Rain Burst Early Warning

Web-App (PWA) แจ้งเตือนความเสี่ยงน้ำท่วมจาก "ฝนระเบิด" รายตำบล

- ภาพรวมโครงการและกฎการทำงาน: [`CLAUDE.md`](CLAUDE.md)
- แผนงานทีละเฟส: [`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md)
- สรุป endpoint: [`docs/API.md`](docs/API.md)

สถานะตอนนี้คือ Phase 0: โครงของระบบรันได้ครบ 4 service แต่ยังไม่มีฟีเจอร์

## เริ่มใช้

ต้องมี Docker ที่รันอยู่ (Docker Desktop, OrbStack หรือ colima)

```bash
cp .env.example .env     # ทำครั้งแรกครั้งเดียว
docker compose up -d     # db + backend + worker + frontend
docker compose ps        # รอจน db, backend, frontend ขึ้นว่า healthy
```

ครั้งแรกใช้เวลาหลายนาทีเพราะต้อง build image

| เปิดอะไร | ที่ไหน |
|---|---|
| หน้าเว็บ | <http://localhost:3000> |
| ตรวจ API | <http://localhost:8000/health> ตอบ `{"status":"ok"}` |
| เอกสาร API (OpenAPI) | <http://localhost:8000/docs> |
| PostgreSQL | `localhost:5432` ผู้ใช้ รหัสผ่าน และชื่อฐานข้อมูลตาม `.env` |

เปิดหน้าเว็บด้วย `localhost` ไม่ใช่ `127.0.0.1` เพราะ dev server ของ Next.js รับ hot reload จาก `localhost` เท่านั้น

```bash
docker compose logs -f backend   # ดู log ของ service ใด service หนึ่ง
docker compose down              # หยุดทั้งหมด ข้อมูลในฐานข้อมูลยังอยู่
docker compose down -v           # หยุดและลบข้อมูลทั้งหมด
```

## service ทั้งสี่

| service | คืออะไร |
|---|---|
| `db` | PostgreSQL 16 พร้อม PostGIS และ pgvector (เหตุผลอยู่ใน [ADR 001](docs/adr/001-postgres-image-postgis-pgvector.md)) |
| `backend` | FastAPI ตอนนี้มีเฉพาะ `/health` |
| `worker` | process ของ scheduler ยังไม่มี job |
| `frontend` | dev server ของ Next.js |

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

### เมื่อพอร์ตชน

ทุกพอร์ตผูกกับ `127.0.0.1` และเปลี่ยนเลขได้ใน `.env` (`POSTGRES_PORT`, `BACKEND_PORT`, `FRONTEND_PORT`) แล้วรัน `docker compose up -d` อีกครั้ง

## รันโดยไม่ใช้ Docker

ต้องมี [uv](https://docs.astral.sh/uv/), Node.js 24 และ pnpm (`corepack enable pnpm`)

```bash
# Backend
cd backend
uv sync
uv run uvicorn app.main:app --reload        # http://localhost:8000/health
uv run python -m app.workers.scheduler      # worker (หยุดด้วย Ctrl+C)

# Frontend
cd frontend
pnpm install
pnpm dev                                    # http://localhost:3000
```

อย่ารัน service เดียวกันทั้งใน Docker และนอก Docker พร้อมกัน เพราะจะแย่งพอร์ตกัน

## ตรวจคุณภาพโค้ด

```bash
# Backend
cd backend
uv run ruff check . && uv run mypy app
uv run pytest -q

# Frontend
cd frontend
pnpm lint && pnpm typecheck
```

test ฝั่ง frontend (Vitest, Playwright) จะเพิ่มใน Phase 5 จึงยังไม่มี `pnpm test`

## ตัวแปรใน `.env`

มีไฟล์ `.env` ไฟล์เดียวที่ root ใช้ร่วมกันทุก service รายการทั้งหมดอยู่ใน [`.env.example`](.env.example)
ห้าม commit `.env` และเมื่อเพิ่มตัวแปรใหม่ต้องเพิ่มใน `.env.example` ด้วย

## โครงสร้าง

```
├── docker-compose.yml     # dev environment ทั้งระบบ
├── .env.example
├── docs/                  # BUILD_PLAN, API, adr/
├── backend/
│   ├── pyproject.toml     # dependency + config ของ ruff, mypy, pytest
│   ├── app/
│   │   ├── main.py        # FastAPI app
│   │   ├── api/           # route
│   │   ├── schemas/       # Pydantic schema
│   │   ├── core/          # config, logging
│   │   └── workers/       # scheduler
│   └── tests/
├── frontend/
│   ├── app/               # หน้าเว็บ (App Router)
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
| ฐานข้อมูลไม่มี extension `postgis` หรือ `vector` | สคริปต์สร้าง extension รันเฉพาะตอนสร้างฐานข้อมูลครั้งแรก ให้ `docker compose down -v` แล้ว `docker compose up -d` (ข้อมูลจะหาย) |
| แก้ Dockerfile แล้วไม่เห็นผล | `docker compose up -d --build` |
| แก้โค้ด frontend แล้วหน้าเว็บใน Docker ไม่เปลี่ยน | ตรวจว่า `FRONTEND_WATCH_POLL_MS` ใน `.env` ไม่ใช่ `0` แล้ว `docker compose up -d` |

## ถ้าใช้ colima เป็น Docker runtime บน Mac

```bash
brew install colima docker docker-compose docker-buildx
colima start --cpu 4 --memory 4 --disk 40    # ครั้งแรก ครั้งต่อไปใช้ colima start เฉย ๆ
```

Homebrew จะแจ้งให้เพิ่ม `cliPluginsExtraDirs` ใน `~/.docker/config.json` เพื่อให้คำสั่ง `docker compose` ใช้ได้

- หลังรีบูตเครื่องต้อง `colima start` ก่อนใช้ `docker`
- ถอนออก: `colima delete` แล้ว `brew uninstall colima lima docker docker-compose docker-buildx`
=======
# Rain-Bomb_CO

>>>>>>> ac810ebe01110c944bc2d98af1c87292712d4167
