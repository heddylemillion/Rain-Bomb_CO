# CLAUDE.md — Rain Burst Early Warning (Web-App MVP)

> ไฟล์นี้คือกฎถาวรสำหรับ Claude Code ต้องอ่านและปฏิบัติตามทุก session
> รายละเอียดโครงการอยู่ใน `docs/PROJECT_DESCRIPTION.md` และแผนงานอยู่ใน `docs/BUILD_PLAN.md`

## 1. โครงการนี้คืออะไร

Web-App (PWA) ที่แจ้งเตือนความเสี่ยงน้ำท่วมจาก "ฝนระเบิด" (rain bomb) **รายตำบล** เป็นภาษาไทย
ประกอบด้วย 4 ส่วน:
1. **Risk Engine**: คำนวณคะแนนความเสี่ยง 0–100 จากฝน + ดิน (SCS-CN) + น้ำทะเล + ศักยภาพระบายน้ำ + ระดับน้ำคลอง
2. **Alerts**: แจ้งเตือน 2 ระดับผ่าน Web Push, แบนเนอร์ และเสียงเตือนในแอป
3. **Chatbot**: LLM + tools + RAG ทำหน้าที่อ่านและอธิบายคะแนน **ไม่คำนวณความเสี่ยงเอง**
4. **Community Feedback**: ปุ่ม "ท่วมจริง / ไม่ท่วม" ใช้สร้าง labels สำหรับ ML ในเฟส 2

ขอบเขต MVP: ตำบลนำร่อง 1–2 แห่ง, Web-App เป็นช่องทางเดียว, ยังไม่มีเซนเซอร์ (แต่ต้องรองรับการเพิ่มทีหลัง)

## 2. กฎเหล็ก (ห้ามละเมิด)

1. **ตัวเลขความเสี่ยงมาจาก Risk Engine เท่านั้น** แชทบอทและ frontend ห้ามคำนวณหรือประมาณค่าความเสี่ยงเอง
2. **ข้อมูลจำลองต้องติดป้ายเสมอ** ทุก record ที่สร้างจาก mock/seed ต้องมี `is_simulated=true` และ UI ต้องแสดงป้าย "ข้อมูลจำลอง" บนการ์ดหรือแผนที่นั้นโดยตรง ไม่ใช่แค่ใน footer
3. **ทุกตัวเลขที่แสดงต้องมีเวลาอัปเดต** (`computed_at`) ถ้าข้อมูลเก่ากว่า `STALE_THRESHOLD_MINUTES` ต้องแสดงสถานะ "ข้อมูลล่าช้า"
4. **แชทบอทห้ามสั่งอพยพ** ให้ใช้ข้อความ "โปรดปฏิบัติตามประกาศทางการ" พร้อมแหล่งที่มา
5. **ตรวจจับเหตุฉุกเฉินด้วยโค้ดก่อนเรียก LLM** ถ้าเจอคำอย่าง "ติดอยู่", "น้ำท่วมถึงคอ", "ช่วยด้วย" ให้ตอบเบอร์ฉุกเฉินทันทีจาก config โดยไม่ผ่าน LLM
6. **ห้าม commit secrets** ทุก key ต้องอยู่ใน `.env` และให้อัปเดต `.env.example` ทุกครั้งที่เพิ่มตัวแปร
7. **ห้ามเดา API ของหน่วยงานภายนอก** (X-Weather, TMD, thaiwater, กรมอุทกศาสตร์) ให้เขียนเป็น adapter ที่มี interface ชัดเจน + mock fixture ถ้าไม่แน่ใจ endpoint หรือ format ให้ถามผู้ใช้
8. **PDPA**: ไม่เก็บชื่อหรือเบอร์โทรใน MVP พิกัดจากรายงานชุมชนให้ปัดเหลือทศนิยม 3 ตำแหน่ง (ประมาณ 100 ม.) ผู้ใช้ทั่วไปไม่ต้องล็อกอิน
9. **Rate limit**: chat และ reports ใช้ Redis แบบ shared; ถ้า Redis ล่มให้ fail-closed ด้วย 503 ยกเว้นข้อความฉุกเฉินที่ต้อง bypass ก่อนเรียก limiter
10. **Proxy trust**: `TRUSTED_PROXY_IPS` เป็น IP/CIDR ที่ระบุ proxy จริงเท่านั้น; ห้ามใช้ `*` หรือ parse `X-Forwarded-For` เอง ให้ Uvicorn เป็นผู้จัดการ proxy headers

## 3. Tech Stack

| ส่วน | เลือกใช้ |
|---|---|
| Frontend | Next.js (App Router) + TypeScript + Tailwind CSS |
| แผนที่ | MapLibre GL JS + GeoJSON ขอบเขตตำบล |
| PWA / Push | `manifest.json` + service worker (`public/sw.js`) + Web Push API (VAPID) |
| Backend | FastAPI (Python 3.11+) + Pydantic v2 |
| ORM / Migration | SQLAlchemy 2.x + Alembic |
| Database | PostgreSQL 16 + PostGIS + pgvector (สำหรับ RAG) |
| Shared rate limit | Redis; local Compose ปิด persistence และ production ต้องใช้ network/auth/TLS ที่เหมาะสม |
| Scheduler | APScheduler รันเป็น process แยก (`worker`) |
| Push (server) | `pywebpush` |
| Chatbot | Anthropic-compatible SDK (tool use) ผ่าน OpenRouter โดยกำหนด `OPENROUTER_MODEL` ใน env ห้าม hardcode |
| Embeddings | กำหนดผ่าน env `EMBEDDING_PROVIDER` (ค่าเริ่มต้น: โมเดล multilingual ที่รองรับภาษาไทย) |
| Package mgr | `uv` (Python), `pnpm` (Node) |
| Dev env | Docker Compose (db + backend + worker + frontend) |
| Test | pytest (backend), Vitest + Playwright (frontend) |
| Lint | ruff + mypy (Python), ESLint + `tsc --noEmit` (TS) |

ถ้าจะเพิ่ม dependency ใหม่ ต้อง**ถามผู้ใช้ก่อน**และบอกเหตุผล

## 4. โครงสร้างโปรเจกต์

```
rainburst/
├── CLAUDE.md
├── README.md
├── docker-compose.yml
├── .env.example
├── docs/
│   ├── PROJECT_DESCRIPTION.md
│   ├── BUILD_PLAN.md
│   ├── API.md                     # สรุป endpoint (อัปเดตทุกครั้งที่เพิ่ม)
│   ├── RISK_METHOD.md             # สูตรและน้ำหนักคะแนน (เวอร์ชันล่าสุด)
│   └── adr/                       # Architecture Decision Records
├── backend/
│   ├── pyproject.toml
│   ├── alembic/
│   ├── app/
│   │   ├── main.py
│   │   ├── core/                  # config.py, db.py, logging.py, security.py
│   │   ├── models/                # SQLAlchemy models
│   │   ├── schemas/               # Pydantic schemas
│   │   ├── api/v1/                # areas.py, risk.py, alerts.py, push.py,
│   │   │                          # chat.py, reports.py, admin.py, ingest.py
│   │   ├── services/
│   │   │   ├── risk_engine/       # scs_cn.py, features.py, rules.py,
│   │   │   │                      # compound.py, tiering.py, scorer.py
│   │   │   ├── ingestion/         # base.py (Adapter interface), xweather.py,
│   │   │   │                      # tmd.py, tide.py, thaiwater.py, mock.py
│   │   │   ├── alerts/            # policy.py, dispatcher.py, webpush.py, templates_th.py
│   │   │   ├── chatbot/           # agent.py, tools.py, emergency.py,
│   │   │   │                      # prompts/system_th.md, rag/
│   │   │   └── labels/            # community feedback → labels
│   │   └── workers/scheduler.py
│   ├── data/seed/                 # pilot_tambon.geojson, cn_table.csv, action_templates_th.yaml
│   └── tests/
├── frontend/
│   ├── app/
│   │   ├── page.tsx               # แผนที่ความเสี่ยง
│   │   ├── area/[tambonId]/       # รายละเอียดตำบล + เหตุผลของคะแนน
│   │   ├── alerts/                # รายการแจ้งเตือน + ปุ่มรับทราบ
│   │   ├── chat/                  # แชทบอท
│   │   ├── report/                # รายงาน "ท่วมจริง/ไม่ท่วม"
│   │   ├── onboarding/            # ติดตั้ง PWA + เปิด push + ทดสอบ
│   │   ├── status/                # หน้าสถานะสาธารณะ (ไม่ต้องล็อกอิน)
│   │   └── admin/                 # แดชบอร์ดผู้ดูแล (ต้องล็อกอิน)
│   ├── components/                # RiskMap, RiskCard, AlertBanner, SimulatedBadge,
│   │                              # StaleBadge, ChatWindow, PushStatus
│   ├── lib/                       # api.ts (typed client), push.ts, sound.ts
│   ├── messages/th.json           # ข้อความ UI ภาษาไทยทั้งหมด
│   └── public/                    # manifest.json, sw.js, icons/, sounds/siren.mp3
├── ml/                            # เฟส 2: notebooks/, train.py, evaluate.py
└── sensors/                       # เฟสอนาคต: firmware ESP32 (ตอนนี้มีแค่ README)
```

## 5. Data Model (ตารางหลัก)

| ตาราง | ฟิลด์สำคัญ |
|---|---|
| `area` | `id`, `name_th`, `district_th`, `province_th`, `geom` (MultiPolygon, 4326), `cn`, `soil_group` (A–D), `elevation_pctile`, `drain_capacity_mm_hr`, `bank_height_m`, `exposure` (0–1), `tide_station_id`, `canal_station_id` |
| `observation` | `id`, `area_id`, `source`, `variable` (rain_mm, tide_m, canal_level_m, ...), `value`, `observed_at`, `is_forecast`, `valid_for`, `is_simulated` |
| `risk_score` | `id`, `area_id`, `computed_at`, `valid_for`, `score`, `tier`, `components` (JSONB), `compound_flag`, `engine_version`, `data_version`, `is_simulated` |
| `alert` | `id`, `area_id`, `risk_score_id`, `tier`, `message_th`, `status` (pending_review / sent / cancelled / expired), `approved_by`, `created_at`, `sent_at` |
| `push_subscription` | `id`, `endpoint`, `p256dh`, `auth`, `area_ids` (int[]), `created_at`, `last_success_at` |
| `alert_ack` | `alert_id`, `subscription_id`, `acked_at` |
| `community_report` | `id`, `area_id`, `alert_id` (nullable), `flooded` (bool), `depth_cm` (nullable), `photo_url`, `lat`, `lon` (ปัดแล้ว), `created_at`, `verified` |
| `chat_log` | ข้อมูลบทสนทนาเดิมก่อนใช้นโยบาย metadata-only; ไม่บันทึกหรืออ่านรายการใหม่ |
| `chat_audit` | `id`, `request_id`, `category` (`emergency` / `normal`), `created_at`; ไม่มีข้อความผู้ใช้ |
| `rag_document` | `id`, `source`, `chunk`, `embedding` (vector), `updated_at` |
| `admin_user` | `id`, `email`, `password_hash`, `role` |
| `sensor_device` / `sensor_reading` | **เฟสอนาคต** สร้างตารางไว้ได้ แต่ยังไม่ต้องทำ endpoint |

**หลักการเพิ่มเซนเซอร์ทีหลัง:** เซนเซอร์คือ ingestion adapter อีกตัวหนึ่งที่เขียนลง `observation` (`source='sensor:<device_id>'`) ทำให้ Risk Engine ไม่ต้องแก้

## 6. Risk Engine (Phase 1: Rule-based)

ไฟล์อ้างอิง: `docs/RISK_METHOD.md` (ถ้าโค้ดกับเอกสารไม่ตรงกัน ให้แจ้งผู้ใช้)

```python
# SCS Curve Number (หน่วย mm)
S  = 25400 / CN - 254
Ia = 0.2 * S
Q  = (P - Ia)**2 / (P + 0.8*S)  if P > Ia else 0

# ปัจจัย normalize เป็น 0–1 (clip 0–1 ทุกตัว)
runoff   = Q / RUNOFF_NORM_MM                        # ค่าเริ่มต้น 150
drainage = rain_intensity_mm_hr / drain_capacity_mm_hr
tide     = tide_max_next6h_m / tide_max_ref_m
canal    = canal_level_m / bank_height_m
lowland  = 1 - elevation_pctile

hazard = 0.30*runoff + 0.25*drainage + 0.20*tide + 0.15*canal + 0.10*lowland
score  = round(100 * hazard * (0.7 + 0.3*exposure))

# Compound event
if tide_pctile >= 0.80 and drainage >= 1.0:
    score += 15; compound_flag = True
score = min(score, 100)

# Tier
# 0–39 low | 40–69 medium (advance ~1 วัน) | 70–100 high (urgent 1–3 ชม.)
```

- น้ำหนักและเกณฑ์ทั้งหมดอยู่ใน `config/risk_weights.yaml` ห้ามฝังในโค้ด
- ถ้าเปลี่ยนสูตรหรือน้ำหนัก ต้องเพิ่ม `engine_version`
- `components` ต้องเก็บค่าแต่ละปัจจัย เพื่อให้ UI และแชทบอทอธิบายเหตุผลได้
- ถ้าข้อมูลบางปัจจัยขาด: ใช้ค่า fallback ที่กำหนดใน config และใส่ `missing_inputs` ใน `components` ห้ามเงียบ
- **Unit test บังคับ:** `P=250, CN=85 → S≈44.8, Q≈203.3` (tolerance 0.5)

## 7. นโยบายแจ้งเตือน

- **Urgent (high):** Web Push ด้วย `Urgency: high` + แบนเนอร์แดงเต็มจอ + เสียงไซเรน (เล่นได้เฉพาะตอนเปิดแอป) + `navigator.vibrate` ผู้ใช้ต้องกด "รับทราบ" ถ้าไม่กดภายใน `ACK_RESEND_MINUTES` ให้ส่งซ้ำ (สูงสุด `MAX_RESENDS`)
- **Advance (medium):** Web Push ปกติ + การ์ดรายการเตรียมตัว ไม่ต้องกดรับทราบ
- **Human-in-the-loop:** ถ้า `URGENT_REQUIRES_APPROVAL=true` (ค่าเริ่มต้นใน MVP) การเตือนระดับด่วนจะอยู่สถานะ `pending_review` จนกว่าผู้ดูแลจะอนุมัติ
- **กันเตือนถี่เกินไป:** มี cooldown ต่อพื้นที่ต่อ tier (`ALERT_COOLDOWN_MINUTES`) และ hysteresis ลด tier ได้เมื่อคะแนนต่ำกว่าเกณฑ์อย่างน้อย 5 คะแนนเท่านั้น
- ข้อความเตือนมาจาก `data/seed/action_templates_th.yaml` (ต้องให้ผู้เชี่ยวชาญตรวจ) โค้ดเติมได้เฉพาะชื่อตำบล เวลา และตัวเลข
- subscription ที่ส่งแล้วได้ 404/410 ให้ลบทิ้ง

## 8. Chatbot

- `agent.py` ทำงานเป็นลูป tool-use โดยใช้ tools: `get_risk(area_id)`, `get_forecast(area_id)`, `get_canal_level(area_id)`, `get_action_template(tier, user_type)`, `find_shelter(lat, lon)`, `search_knowledge(query)` (RAG)
- System prompt อยู่ที่ `services/chatbot/prompts/system_th.md` และมีกฎดังนี้: ตอบภาษาไทยง่าย ๆ, บอกสิ่งที่ต้องทำก่อนแล้วค่อยบอกเหตุผล, แสดง "อัปเดตเมื่อ HH:MM", ใช้ตัวเลขจาก tools เท่านั้น, ถ้า tool ล้มเหลวหรือข้อมูลเก่าต้องบอกตรง ๆ, ห้ามสั่งอพยพ
- `emergency.py` ทำงานก่อน LLM เสมอ (ดูกฎเหล็กข้อ 5) เบอร์ฉุกเฉินอยู่ใน config: `EMERGENCY_NUMBERS` (ค่าเริ่มต้น 191, 1669, 1784 ซึ่ง**ต้องตรวจสอบก่อนใช้งานจริง**)
- ห้ามบันทึกข้อความ คำตอบ หรือ tool payload ของแชตใหม่; เก็บเฉพาะ metadata ใน `chat_audit`
- ข้อมูล `chat_log` เก่าจะไม่ถูกอ่านโดย chatbot และห้ามลบหรือแก้ไขโดยไม่มีคำสั่งจากผู้ใช้
- กรอง PII ที่ตรวจจับได้ก่อนส่งข้อความให้ LLM; ห้ามอ้างว่าการกรองครอบคลุม PII ทุกรูปแบบ
- ถ้าผู้ใช้แจ้งว่าน้ำท่วมจริงระหว่างแชท ให้เสนอลิงก์ไปหน้ารายงาน

## 9. API (v1) — สรุป

```
GET  /api/v1/areas                        # รายการตำบล + GeoJSON
GET  /api/v1/areas/{id}                   # รายละเอียดตำบล
GET  /api/v1/risk/latest                  # คะแนนล่าสุดทุกตำบล (สำหรับแผนที่)
GET  /api/v1/risk/{area_id}               # คะแนนล่าสุด + components
GET  /api/v1/risk/{area_id}/history       # ย้อนหลัง
GET  /api/v1/alerts/active                # การเตือนที่ยังมีผล
POST /api/v1/alerts/{id}/ack              # รับทราบ
POST /api/v1/push/subscribe               # บันทึก subscription + area_ids
POST /api/v1/push/test                    # ส่ง push ทดสอบ
DEL  /api/v1/push/subscribe               # ยกเลิก
POST /api/v1/chat                         # {session_id, message, area_id?} → stream
POST /api/v1/reports                      # รายงานท่วมจริง/ไม่ท่วม
GET  /api/v1/status                       # สถานะระบบ + ความสดของข้อมูลแต่ละแหล่ง
POST /api/v1/admin/login
GET  /api/v1/admin/alerts/pending
POST /api/v1/admin/alerts/{id}/approve | /cancel
GET  /api/v1/admin/metrics                # false alarm, ack rate, report count
POST /api/v1/ingest/sensor                # เฟสอนาคต: ปิดไว้ด้วย feature flag
```
ทุก endpoint ต้องมี Pydantic schema และต้องอัปเดต `docs/API.md` ทุกครั้งที่เพิ่ม frontend ใช้ typed client ที่ `lib/api.ts`

## 10. Frontend Conventions

- ข้อความ UI ทั้งหมดอยู่ใน `messages/th.json` ห้ามเขียนข้อความไทยฝังใน component
- สีตาม tier: low = เขียว, medium = เหลือง/ส้ม, high = แดง และต้องมีข้อความหรือไอคอนประกอบเสมอ (ไม่สื่อด้วยสีอย่างเดียว)
- เน้น mobile-first, ฟอนต์ไทยอ่านง่าย, ปุ่มใหญ่ (≥44px), รองรับผู้สูงอายุ
- `<SimulatedBadge>` และ `<StaleBadge>` ต้องใช้กับทุกการ์ดที่แสดงคะแนน
- `<PushStatus>` แสดงสถานะว่าเปิดรับแจ้งเตือนแล้วหรือยัง บน iOS ให้แนะนำวิธี "เพิ่มไปยังหน้าจอโฮม"
- ใช้ Server Components เป็นค่าเริ่มต้น ใช้ Client Components เฉพาะแผนที่ แชท push และเสียง

## 11. คำสั่งที่ใช้บ่อย

```bash
# ทั้งระบบ
docker compose up -d                       # db + backend + worker + frontend

# Backend
cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.scripts.seed          # ข้อมูลตำบลนำร่อง + mock (is_simulated)
uv run uvicorn app.main:app --reload
uv run python -m app.workers.scheduler
uv run pytest -q
uv run ruff check . && uv run mypy app

# Frontend
cd frontend
pnpm install
pnpm dev
pnpm lint && pnpm typecheck && pnpm test
```

## 12. วิธีทำงานของ Claude

1. **วางแผนก่อนเขียนโค้ด:** สำหรับงานที่แก้มากกว่า 2 ไฟล์ ให้เสนอแผนและรายชื่อไฟล์ที่จะแตะก่อน
2. **ทำตาม `docs/BUILD_PLAN.md` ทีละเฟส** ห้ามข้ามเฟส หรือทำงานของเฟสถัดไปล่วงหน้า
3. **Risk Engine และ Alert Policy ต้องเขียน test ก่อน (TDD)**
4. ก่อนบอกว่างานเสร็จ ต้องรัน lint + typecheck + test และรายงานผล
5. แก้ทีละน้อยและอธิบายสั้น ๆ ว่าแก้อะไร ห้าม refactor ไฟล์ที่ไม่เกี่ยวกับงาน
6. ถ้าการตัดสินใจกระทบสถาปัตยกรรม ให้เขียน ADR ใน `docs/adr/NNN-title.md`
7. ถ้าข้อมูลไม่พอ (endpoint ภายนอก, ค่าพารามิเตอร์ทางอุทกวิทยา, ข้อมูลตำบล) **ให้ถามผู้ใช้ ห้ามสมมติเอง** ถ้าจำเป็นต้องสมมติ ให้ใส่ `# ASSUMPTION:` ในโค้ดและแจ้งผู้ใช้
8. comment และ commit message เขียนเป็นภาษาอังกฤษ ส่วนข้อความที่ผู้ใช้เห็นเป็นภาษาไทย
9. Commit message ใช้รูปแบบ Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`)