# Rain Burst Early Warning

Web-App (PWA) แจ้งเตือนความเสี่ยงน้ำท่วมจาก "ฝนระเบิด" รายตำบล

- ภาพรวมโครงการและกฎการทำงาน: [`CLAUDE.md`](CLAUDE.md)
- แผนงานทีละเฟส: [`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md)
- สรุป endpoint: [`docs/API.md`](docs/API.md)

สถานะตอนนี้คือ Phase 6: worker คำนวณคะแนนจากข้อมูลจำลอง สร้างการเตือนตามนโยบาย และส่ง Web Push, backend มี API สาธารณะและ API ของ push
และหน้าเว็บมีแผนที่ความเสี่ยงกับหน้ารายละเอียดตำบล (ดูหัวข้อ [การแจ้งเตือน](#การแจ้งเตือน-web-push))

## เริ่มใช้

ต้องมี Docker ที่รันอยู่ (Docker Desktop, OrbStack หรือ colima)

```bash
cp .env.example .env     # ทำครั้งแรกครั้งเดียว
docker compose up -d     # db + redis + backend + worker + frontend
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

## service ทั้งห้า

| service | คืออะไร |
|---|---|
| `db` | PostgreSQL 16 พร้อม PostGIS และ pgvector (เหตุผลอยู่ใน [ADR 001](docs/adr/001-postgres-image-postgis-pgvector.md)) |
| `backend` | FastAPI: `/health` และ API สาธารณะ `/api/v1/...` (areas, risk, alerts, status, push) ดู [docs/API.md](docs/API.md) และ `/docs` |
| `worker` | ดึงข้อมูล คำนวณคะแนน และสร้างการเตือนทุก `INGEST_INTERVAL_MINUTES` นาที และส่ง Web Push ทุกนาที (ดูหัวข้อ "worker" และ "การแจ้งเตือน" ด้านล่าง) |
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

### Backup และ restore

ติดตั้ง `age` CLI บนเครื่อง backup/restore แล้วสร้าง identity แยกจากโฟลเดอร์ backup:

```bash
age-keygen -o "$HOME/.config/rainburst/backup-identity.txt"
```

นำค่า `# recipient: age1...` ที่ `age-keygen` แสดงไปใส่ `BACKUP_AGE_RECIPIENT` ใน `.env`
และตั้ง `BACKUP_AGE_IDENTITY` เป็น path ของ identity file บนเครื่อง restore; เก็บ private identity แยกออฟไลน์และห้าม commit.

สร้าง backup แบบ age-encrypted custom format พร้อม SHA-256, manifest และตรวจอ่าน archive หลังถอดรหัส:

```bash
./backend/scripts/backup_db.sh --mode docker --keep-days 14
./backend/scripts/restore_db.sh backups/<file>.dump.age --confirm --mode docker
```

backup ใหม่เข้ารหัสก่อนเขียนไฟล์สุดท้าย แต่ยังเก็บไว้ local-only ไม่มี off-site copy และยังไม่ได้ซ้อม restore จริงบนฐานทดสอบ

ผู้ใช้เลือกให้บันทึกเพียงขั้นตอนการตั้งเวลา ยังไม่ได้ติดตั้ง scheduler บนเครื่องใด หากต้องการรันทุกวันเวลา 02:00 ตาม timezone ของ host ให้เพิ่ม cron entry นี้โดยแทนที่ path ด้วยตำแหน่ง checkout จริง:

```cron
0 2 * * * cd /ABSOLUTE/PATH/TO/REPOSITORY && ./backend/scripts/backup_db.sh --mode docker --keep-days 14
```

ให้ตรวจ log/ผลสำเร็จเป็นประจำ และก่อน production ต้องคัดลอก backup ไปยังที่เก็บอีกแห่งที่เข้ารหัส พร้อมซ้อม restore บนฐานทดสอบ ห้ามทดลอง restore ทับฐาน staging หรือ production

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

## การแจ้งเตือน (Web Push)

หลังคำนวณคะแนนของแต่ละตำบล worker ใช้นโยบายแจ้งเตือน (CLAUDE.md หัวข้อ 7) สร้างหรือหมดอายุการเตือน
และทุกนาทีจะส่ง push ของการเตือนที่ถึงเวลา กติกาทั้งหมดและเหตุผลอยู่ใน [ADR 007](docs/adr/007-alerts-and-push.md) สรุปสั้น ๆ

- คะแนน medium (40–69) → การเตือนล่วงหน้า ส่งทันที (ยกเว้นข้อมูลเบื้องหลังล่าช้า หรือขาดตั้งแต่ 3 ตัว จะรอผู้ดูแลตรวจ)
- คะแนน high (70–100) → การเตือนด่วน **รอผู้ดูแลอนุมัติ** (`URGENT_REQUIRES_APPROVAL=true`) แล้วส่งด้วย `Urgency: high`
  เครื่องที่ไม่กด "รับทราบ" ได้รับซ้ำทุก `ACK_RESEND_MINUTES` นาที ไม่เกิน `MAX_RESENDS` ครั้ง
- tier เดิมของตำบลไม่เตือนซ้ำภายใน `ALERT_COOLDOWN_MINUTES` และลด tier ได้เมื่อคะแนนต่ำกว่าเกณฑ์อย่างน้อย `ALERT_HYSTERESIS_POINTS` เท่านั้น
- subscription ที่ push service ตอบ 404/410 ถูกลบทิ้ง
- ข้อความมาจาก [`backend/data/seed/action_templates_th.yaml`](backend/data/seed/action_templates_th.yaml) ซึ่ง**ยังเป็นร่างที่รอผู้เชี่ยวชาญตรวจ**
  การเตือนจากข้อมูลจำลองมี `[ข้อมูลจำลอง]` นำหน้าบนมือถือ

### ตั้ง VAPID keys (ครั้งแรกครั้งเดียว)

ถ้ายังไม่ตั้ง worker ยังสร้างการเตือนตามปกติแต่ไม่ส่ง push และ log ว่า `Web Push is off`

```bash
docker compose exec backend python -m app.scripts.generate_vapid    # หรือ cd backend && uv run python -m app.scripts.generate_vapid
```

คำสั่งนี้พิมพ์สองบรรทัด `VAPID_PUBLIC_KEY=...` และ `VAPID_PRIVATE_KEY=...` (ไม่เขียนไฟล์ใด) ให้คัดลอกไปใส่ใน `.env` ที่ root
แล้วแก้ `VAPID_SUBJECT` เป็นอีเมลจริงของผู้ดูแล (`mailto:...`) จากนั้น `docker compose up -d backend worker` (`restart` ไม่อ่าน `.env` ใหม่)
ตรวจว่าใช้ได้ด้วย `curl http://localhost:8000/api/v1/push/vapid-public-key` และ log ของ worker ขึ้น `push on`
ห้าม commit `.env` และอย่าเปลี่ยน keys โดยไม่จำเป็น เพราะทุก subscription จะใช้ไม่ได้และผู้ใช้ต้องเปิดแจ้งเตือนใหม่

| ตัวแปร | ค่าเริ่มต้น | ความหมาย |
|---|---|---|
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` | ว่าง (push ปิด) | กุญแจคู่จาก `generate_vapid` ต้องตั้งทั้งคู่และต้องเป็นคู่เดียวกัน |
| `VAPID_SUBJECT` | `mailto:alerts@example.invalid` | ช่องทางที่ push service ใช้ติดต่อผู้ส่ง **ต้องเปลี่ยน** ก่อนทดสอบกับมือถือ |
| `URGENT_REQUIRES_APPROVAL` | `true` | การเตือนด่วนรอผู้ดูแลอนุมัติ |
| `ALERT_COOLDOWN_MINUTES` | `60` | ไม่เตือน tier เดิมของตำบลเดิมซ้ำภายในกี่นาที |
| `ALERT_HYSTERESIS_POINTS` | `5` | tier ลดได้เมื่อคะแนนต่ำกว่าเกณฑ์อย่างน้อยกี่คะแนน |
| `ACK_RESEND_MINUTES`, `MAX_RESENDS` | `10`, `3` | ส่งการเตือนด่วนซ้ำทุกกี่นาที กี่ครั้ง (ครั้งที่ล้มเหลวนับด้วย) |
| `PUSH_TTL_SECONDS` | `3600` | push service เก็บ push ไว้รอเครื่องที่ออฟไลน์นานเท่าไร |
| `PUSH_ENDPOINT_HOSTS` | FCM, Mozilla, Apple, Windows | push service ที่อนุญาตให้ subscribe (กันไม่ให้ server ถูกใช้ส่ง request ไปที่อื่น) |

### อนุมัติและดูการเตือน (ก่อนมีหน้า admin ใน Phase 8)

```bash
docker compose exec backend python -m app.scripts.alerts list          # การเตือนที่รอตรวจและที่มีผลอยู่ (--all: ทุกสถานะ)
docker compose exec backend python -m app.scripts.alerts approve 12    # อนุมัติ → worker ส่งภายใน 1 นาที
docker compose exec backend python -m app.scripts.alerts cancel 12     # ยกเลิก (หยุดส่งและหายจาก /alerts/active)
docker compose exec backend python -m app.scripts.alerts dispatch      # ส่งที่ถึงเวลาตอนนี้เลย ไม่รอ worker
```

เมื่อมีการเตือนด่วนรออนุมัติ log ของ worker จะบอกคำสั่ง `approve` พร้อมรหัสไว้ให้ (`docker compose logs -f worker`)

### ซ้อมฝนระเบิด (drill)

ให้ worker หลักอยู่ในฉากฝนระเบิดตลอดการซ้อม ไม่เช่นนั้นรอบปกติถัดไปจะทำให้คะแนนลดและการเตือนหมดอายุก่อนเห็นการส่งซ้ำ

1. ตั้ง `MOCK_SCENARIO=rain_bomb` ใน `.env` แล้ว `docker compose up -d worker` รอบแรกจะสร้างการเตือนด่วน (`pending_review`) ของทั้งสองตำบล
   (ถ้าเพิ่งซ้อมไปภายใน `ALERT_COOLDOWN_MINUTES` จะยังไม่มีการเตือนใหม่เพราะ cooldown log บอกว่า `within the cooldown`)
2. `docker compose exec backend python -m app.scripts.alerts list` แล้ว `approve <รหัส>` ของตำบลที่มือถือติดตามไว้
3. ภายใน 1 นาที worker ส่ง push (log: `alert 12 (high) attempt 1 to subscription 3 at fcm.googleapis.com: sent`)
4. ถ้าไม่กดรับทราบ จะได้รับซ้ำที่นาทีที่ 10, 20 และ 30 แล้วหยุด กดรับทราบในแอปเมื่อไรการส่งซ้ำไปที่เครื่องนั้นหยุดทันที
5. เลิกซ้อม: ตั้ง `MOCK_SCENARIO=normal` แล้ว `docker compose up -d worker` รอบถัดไปคะแนนลดและการเตือนหมดอายุ

ดูการส่งแต่ละครั้งได้จากฐานข้อมูล

```bash
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT alert_id, subscription_id, attempts, last_status, last_sent_at FROM alert_delivery ORDER BY id"'
```

ทั้งหมดนี้มี test อัตโนมัติที่ไม่ต้องใช้มือถือหรือเน็ต (`backend/tests/alerts/test_alert_drill.py` ใช้ push sender ปลอม)

### ทดสอบกับมือถือจริง (Android Chrome และ iPhone)

ส่วนนี้ทดสอบอัตโนมัติไม่ได้ (ต้องใช้มือถือจริงและ push service จริงของ Google และ Apple) ทำตามลำดับนี้ครั้งละหนึ่งเครื่องหรือพร้อมกันสองเครื่องก็ได้

Web Push บนมือถือใช้ได้เฉพาะหน้าเว็บที่เปิดผ่าน **HTTPS** (`localhost` ใช้ได้แค่บนเครื่องที่รัน) จึงต้องเปิด frontend ผ่าน tunnel ชั่วคราว
และเครื่องที่รัน worker ต้องต่ออินเทอร์เน็ตได้ (worker ส่ง push ไปที่ FCM ของ Google และ Web Push ของ Apple)

**เตรียมเครื่องที่รันระบบ (ครั้งแรก)**

1. ตั้ง VAPID keys และ `VAPID_SUBJECT` จริงตามหัวข้อ "ตั้ง VAPID keys" ด้านบน
2. ติดตั้ง Cloudflare quick tunnel (ไม่ต้องมีบัญชี): `brew install cloudflared` (จะใช้ ngrok หรือเครื่องมืออื่นที่ให้ HTTPS ก็ได้)
3. ให้ dev server ของ Next.js ยอมรับ host ของ tunnel: ใส่ใน `.env` ว่า `FRONTEND_ALLOWED_DEV_ORIGINS=*.trycloudflare.com`
   (ถ้าไม่ใส่ หน้าเว็บบนมือถือจะค้างหรือกดอะไรไม่ได้ เพราะ Next.js บล็อก request จาก host อื่นที่ไม่ใช่ localhost)
4. `docker compose up -d` (ถ้ารันอยู่แล้ว `docker compose up -d backend worker frontend` เพื่ออ่าน `.env` ใหม่)
   แล้วตรวจว่า `curl http://localhost:8000/api/v1/push/vapid-public-key` ได้กุญแจ และ `docker compose logs worker` ขึ้น `push on`
   (รันนอก Docker: `cd frontend && FRONTEND_ALLOWED_DEV_ORIGINS='*.trycloudflare.com' pnpm dev`)
5. เปิด tunnel ไปที่ frontend แล้วจด URL ที่ได้
   ```bash
   cloudflared tunnel --url http://localhost:3000     # ได้ URL แบบ https://<คำสุ่ม>.trycloudflare.com
   ```
   เปิด URL นี้บนคอมพิวเตอร์หนึ่งครั้งก่อน (dev server compile หน้าแรกช้า) URL เปลี่ยนทุกครั้งที่เปิด tunnel ใหม่
   และเมื่อ URL เปลี่ยน การแจ้งเตือนที่เปิดไว้ใช้ไม่ได้ (คนละเว็บ) ต้องเปิดใหม่ทุกเครื่อง และบน iPhone ต้องลบแอปเดิมแล้วติดตั้งใหม่

**Android (Chrome)**

1. เปิด URL ของ tunnel ใน Chrome → แตะ "แจ้งเตือน: ยังไม่เปิด" ที่หัวหน้า (หรือไปที่ `/onboarding`)
2. ขั้นที่ 1: แตะ "ติดตั้งแอป" ถ้ามีปุ่ม (ไม่บังคับบน Android) หรือเมนู ⋮ → "ติดตั้งแอป" / "เพิ่มลงในหน้าจอหลัก"
3. ขั้นที่ 2: เลือกตำบลที่จะซ้อม (เช่น ตำบลสมมติหนึ่ง) → แตะ "เปิดการแจ้งเตือน" → แตะ "อนุญาต"
   ควรเห็น "เปิดการแจ้งเตือนแล้ว เครื่องนี้ติดตามตำบล…" และหัวหน้าเปลี่ยนเป็น "แจ้งเตือน: เปิดอยู่" (สีเขียว)
4. ขั้นที่ 3: แตะ "ส่งการแจ้งเตือนทดสอบ" ภายในไม่กี่วินาทีต้องมีการแจ้งเตือน "ทดสอบการแจ้งเตือน" บนเครื่อง
   (ถ้าแอปเปิดอยู่ หน้าเว็บขึ้น "เครื่องนี้ได้รับการแจ้งเตือนทดสอบแล้ว") แล้วแตะ "ทดสอบเสียงเตือนและการสั่น" ต้องได้ยินไซเรน 3 วินาทีและเครื่องสั่น

**iPhone / iPad (iOS หรือ iPadOS 16.4 ขึ้นไป)**

1. เปิด URL ของ tunnel ใน **Safari** (ไม่ใช่ LINE หรือแอปอื่น) → `/onboarding` ควรเห็นวิธีติดตั้ง 4 ข้อ และหัวหน้าขึ้น "iPhone: ติดตั้งแอปก่อน"
2. แตะปุ่มแชร์ → **เพิ่มไปยังหน้าจอโฮม** → เพิ่ม แล้ว**ปิด Safari และเปิดแอป "เตือนฝนระเบิด" จากไอคอนบนหน้าจอโฮม**
   (iOS ส่ง Web Push ให้เฉพาะแอปที่เปิดจากหน้าจอโฮม แท็บใน Safari รับไม่ได้)
3. ในแอป ไปที่ "แจ้งเตือน" ที่หัวหน้า → ขั้นที่ 1 ต้องขึ้น "ติดตั้งแล้ว" → ขั้นที่ 2 เลือกตำบล → "เปิดการแจ้งเตือน" → อนุญาต
4. ขั้นที่ 3 ส่งการแจ้งเตือนทดสอบ แล้วกดทดสอบเสียง (iPhone ไม่มีการสั่นจากเว็บ ถ้าไม่ได้ยินไซเรนให้ตรวจสวิตช์เงียบข้างเครื่องและระดับเสียง)

**ซ้อมฝนระเบิดกับมือถือ**

1. เปิดแอปค้างไว้บนเครื่องหนึ่ง (ที่หน้าแผนที่) และปิดแอปบนอีกเครื่อง (หรือล็อกจอ)
2. ทำตามหัวข้อ "ซ้อมฝนระเบิด" ด้านบน: `MOCK_SCENARIO=rain_bomb` → `alerts list` → `approve <รหัส>` ของตำบลที่มือถือติดตาม
3. ภายใน 1 นาที ตรวจว่า
   - เครื่องที่ปิดแอป: มีการแจ้งเตือน `[ข้อมูลจำลอง] เตือนด่วน: เสี่ยงน้ำท่วมสูง …` ค้างอยู่จนกว่าจะแตะ (Android สั่น)
     แตะแล้วแอปเปิดหน้า "การเตือน" ที่การเตือนนั้น มีแถบแดง "เตือนด่วนที่ยังไม่ได้กดรับทราบ" และปุ่ม "เปิดเสียงเตือน"
   - เครื่องที่เปิดแอปอยู่: หน้าจอกลายเป็นสีแดงเต็มจอทันที มีป้าย "ข้อมูลจำลอง" และเวลาอัปเดต ไซเรนดัง
     (ถ้ายังไม่เคยแตะหน้าเว็บ browser จะไม่ให้เล่นเสียง ต้องแตะ "เปิดเสียงเตือน") และ Android สั่น
4. **ไม่กดรับทราบ** แล้วรอ: ต้องได้รับซ้ำที่นาทีที่ 10, 20 และ 30 หลังการส่งครั้งแรก แล้วหยุด (log: `attempt 2`, `attempt 3`, `attempt 4`)
5. บนอีกเครื่อง (หรือการเตือนรอบถัดไป) **กด "รับทราบ"** ทันที: แถบแดงหรือหน้าจอแดงหายไป ไซเรนหยุด
   และรอบส่งซ้ำถัดไปต้องไม่ส่งมาที่เครื่องนั้น (ดูในตาราง `alert_delivery` ตามหัวข้อด้านบน `attempts` ของเครื่องนั้นหยุดเพิ่ม)
6. เลิกซ้อม: `MOCK_SCENARIO=normal` แล้ว `docker compose up -d worker`

**ตรวจว่า subscription ที่หมดอายุถูกลบ**

1. ทำให้ subscription ของเครื่องหนึ่งใช้ไม่ได้: Android → การตั้งค่าของ Chrome → การตั้งค่าเว็บไซต์ → URL ของ tunnel → ล้างและรีเซ็ต
   (iPhone: ลบแอปออกจากหน้าจอโฮม)
2. ส่ง push ไปที่เครื่องนั้นอีกครั้ง: ระหว่างที่ยังมีการส่งซ้ำของการเตือนด่วน `docker compose exec backend python -m app.scripts.alerts dispatch`
3. push service ตอบ 404/410 และ log ของ worker ขึ้น `subscription N is gone at its push service: deleted` แถวนั้นหายจาก `push_subscription`
   (บาง push service ใช้เวลาสักพักกว่าจะรู้ว่า subscription ใช้ไม่ได้ ถ้ายังได้ `sent` ให้ลองอีกครั้งในภายหลัง)
   ถ้าเครื่องนั้นกดส่งการแจ้งเตือนทดสอบแล้ว push service ตอบ 410 หน้าเว็บจะบอกให้เปิดการแจ้งเตือนในขั้นที่ 2 อีกครั้ง

ถ้า Apple ตอบ 403 (`BadJwtToken`) ให้ตรวจ `VAPID_SUBJECT` ว่าเป็นอีเมลหรือ URL จริง ถ้าทุก push ได้ 403 หลังเปลี่ยน keys
ให้เปิดหน้า `/onboarding` แล้วกด "บันทึกตำบลที่เลือก" (แอปจะ subscribe ใหม่ด้วยกุญแจใหม่ให้เอง)

## รันโดยไม่ใช้ Docker

ต้องมี [uv](https://docs.astral.sh/uv/), Node.js 24 และ pnpm (`corepack enable pnpm`)
backend ที่รันบนเครื่องจะต่อฐานข้อมูลที่ `POSTGRES_HOST`:`POSTGRES_PORT` ใน `.env` (ค่าเริ่มต้นคือ db ของ compose ที่ `localhost:5432`)

```bash
# Backend (รันบน host; ต้องมี Redis ที่เข้าถึงได้จาก RATE_LIMIT_REDIS_URL)
cd backend
uv sync
docker compose up -d db                       # Redis ใน Compose ไม่ publish port ออก host
uv run alembic upgrade head                 # สร้างตาราง
uv run python -m app.scripts.seed           # โหลดตำบลตัวอย่าง
uv run uvicorn app.main:app --reload        # http://localhost:8000/health
uv run python -m app.workers.scheduler      # worker (หยุดด้วย Ctrl+C)
uv run python -m app.workers.scheduler --once --scenario rain_bomb   # หนึ่งรอบ ฉากฝนระเบิด (แล้ว dispatch หนึ่งครั้ง)
uv run python -m app.scripts.alerts list    # การเตือนที่รอตรวจ / มีผล (approve ID, cancel ID, dispatch)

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
| `/alerts` | การเตือนที่มีผลทุกตำบล (เตือนด่วนก่อน) พร้อมรายการเตรียมตัวและปุ่ม "รับทราบ" ของการเตือนด่วน การแตะการแจ้งเตือนบนมือถือเปิดหน้านี้ที่ `?alert=<รหัส>` |
| `/onboarding` | 3 ขั้น: ติดตั้งแอป (ปุ่มติดตั้งของ Chrome / วิธีเพิ่มไปยังหน้าจอโฮมของ iPhone) → เลือกตำบลและเปิดการแจ้งเตือน → ส่งการแจ้งเตือนทดสอบและทดสอบเสียง |

ทุกหน้ามี (ใน `app/layout.tsx`)

- **สถานะการแจ้งเตือน** ที่หัวหน้า (`PushStatus`): เปิดอยู่ / ยังไม่เปิด / ถูกปิดกั้น / เครื่องนี้ไม่รองรับ / "iPhone: ติดตั้งแอปก่อน" แตะแล้วไปหน้า `/onboarding`
- **การเตือน** (`AlertBanner`) ดึง `/api/v1/alerts/active` ทุก 30 วินาที และทันทีที่ service worker ได้รับ push
  - เตือนด่วน (high) ที่ยังไม่ได้กดรับทราบบนเครื่องนี้: หน้าจอแดงเต็มจอ ไซเรน (สังเคราะห์ด้วย Web Audio ไม่มีไฟล์เสียง)
    การสั่น (Android) และปุ่ม "รับทราบ" ขนาดใหญ่ ถ้า browser ไม่ให้เล่นเสียงเอง จะมีปุ่มใหญ่ "เปิดเสียงเตือน" ปิดเสียงได้โดยไม่ต้องรับทราบ
  - เตือนล่วงหน้า (medium): การ์ดสีเหลืองพร้อมรายการเตรียมตัว ไม่บังหน้า ไม่ต้องรับทราบ กด "ซ่อน" ได้
  - ที่หน้า `/alerts` ไม่มีหน้าจอแดงหรือการ์ด (รับทราบจากรายการแทน) มีแถบแดงพร้อมปุ่มเสียงแทนจนกว่าจะรับทราบครบ
  - เครื่องที่เลือกตำบลไว้ใน onboarding เห็นการเตือนเฉพาะตำบลนั้น (เหมือน push) เครื่องที่ยังไม่เลือกเห็นทุกตำบล
  - การรับทราบมีผลบนเครื่องทันที แล้วส่ง `POST /api/v1/alerts/{id}/ack` (พร้อม endpoint ของ push ถ้ามี เพื่อหยุดการส่งซ้ำ)
    ถ้าเน็ตหลุดจะส่งใหม่เองในรอบถัดไป เครื่องจำการรับทราบและตำบลที่ติดตามไว้ใน `localStorage` (ไม่มีข้อมูลส่วนบุคคล)
- **PWA**: `public/manifest.json`, ไอคอนใน `public/icons/` (สร้างด้วย `node scripts/generate-icons.mjs`) และ service worker `public/sw.js`
  ที่แสดง notification ตาม payload ใน [docs/API.md](docs/API.md) หัวข้อ "Push payload" (ไม่มี fetch handler: ไม่ cache หน้าเว็บหรือคะแนน)

- ทุกจุดที่มีคะแนนแสดงป้าย "ข้อมูลจำลอง" (`SimulatedBadge`) "ข้อมูลล่าช้า" และ "ข้อมูลไม่ครบ" (`StaleBadge`) บนการ์ดหรือแผนที่นั้นเอง
  พร้อมเวลาคำนวณเป็นเวลากรุงเทพ ป้ายบนแผนที่ของตำบลที่เป็นข้อมูลจำลองมีป้าย "จำลอง" ของตัวเอง
  และแถบเหนือแผนที่บอกว่าทั้งหน้าเป็นข้อมูลจำลอง หรือกี่ตำบลจากทั้งหมด (เมื่อมีตำบลจริงปนอยู่)
- หน้าที่เปิดค้างไว้ดึงคะแนนใหม่ทุกนาที โดยเช็กก่อนว่าเชื่อมต่อ server ได้ (`/ping`) ถ้าเชื่อมต่อไม่ได้
  จะคงคะแนนล่าสุดไว้บนหน้าพร้อมแถบ "เชื่อมต่อไม่ได้ ข้อมูลอาจไม่เป็นปัจจุบัน" แทนที่จะกลายเป็นหน้า error ของ browser
- ข้อความทั้งหมดอยู่ใน `frontend/messages/th.json` เรียกผ่าน `t("key", {param})` จาก `lib/i18n.ts`
  test จะ fail ถ้ามีอักษรไทยในไฟล์ `.ts`/`.tsx` (รวม comment) หรือใช้ key ที่ไม่มี
- เหตุผลภาษาไทยมาจาก `lib/reasons.ts` ซึ่งอ่านค่าที่ Risk Engine เก็บไว้เท่านั้น ไม่คำนวณคะแนนเอง เกณฑ์การแสดงผลอยู่ใน `REASON_DISPLAY_THRESHOLDS`
- วิธีดึงข้อมูล การ cache แผนที่ฐาน และเหตุผลของการตัดสินใจอยู่ใน [ADR 006](docs/adr/006-frontend-data-and-map.md)
  ส่วน PWA การแจ้งเตือน และเสียงอยู่ใน [ADR 007](docs/adr/007-alerts-and-push.md) หัวข้อ "ฝั่ง PWA (frontend)"

ตัวแปรของ frontend (`pnpm dev` บนเครื่องไม่อ่าน `.env` ที่ root ให้ตั้งใน shell หรือ `frontend/.env.local`)

| ตัวแปร | ค่าเริ่มต้น | ความหมาย |
|---|---|---|
| `BACKEND_INTERNAL_URL` | `http://localhost:8000` | ที่อยู่ backend ที่ฝั่ง server ของ Next.js เรียก (ไม่ถูกส่งให้ browser) ใน docker compose เป็น `http://backend:8000` เสมอ |
| `NEXT_PUBLIC_MAP_STYLE_URL` | OpenFreeMap "liberty" | style ของแผนที่ฐาน ถ้าโหลดไม่ได้หรือ MapLibre ไม่รับ แผนที่ใช้พื้นหลังสีเรียบ สีและป้ายของตำบลแสดงครบเสมอ แม้ tile ของแผนที่ฐานช้าหรือเสีย |
| `FRONTEND_ALLOWED_DEV_ORIGINS` | ว่าง (localhost เท่านั้น) | host อื่นที่ใช้ dev server ได้ คั่นด้วยจุลภาค เช่น tunnel สำหรับทดสอบกับมือถือ `*.trycloudflare.com` |

browser เรียก `/api/v1/...` ที่ frontend เอง แล้ว Next.js ส่งต่อไปที่ `BACKEND_INTERNAL_URL` ค่าเหล่านี้ถูกอ่านตอนเริ่ม dev server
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
- การเตือนและ PWA (`e2e/alerts.spec.ts`, `e2e/onboarding.spec.ts`, `e2e/pwa.spec.ts`): mock API ส่งการเตือนที่มีผล
  (`ACTIVE_ALERTS` ใน fixtures) เฉพาะ request ที่มี header `x-e2e-alerts: on` test อื่นจึงไม่เห็นหน้าจอแดง
  Chromium แบบ headless ส่ง push จริง เล่นเสียง หรือสั่นไม่ได้ `e2e/pwa-helpers.ts` จึงแทนเฉพาะ PushManager, Notification.permission,
  AudioContext (เล่นได้เฉพาะหลังการแตะจริง เหมือนนโยบาย autoplay) และ navigator.vibrate แล้วบันทึกว่าแอปเรียกอะไร
  ส่วน service worker, Next.js, rewrite `/api/v1` และ mock API เป็นของจริง test ของ iPhone รันเฉพาะใน project `iphone-13`
  และของ Android เฉพาะ `pixel-7` (จึงมี test ที่ถูกข้ามในแต่ละ project) การรับ push จริงบนมือถือต้องทดสอบด้วยมือ (หัวข้อ "ทดสอบกับมือถือจริง")
- ผลและ trace ของ test ที่ fail อยู่ใน `frontend/test-results/` (ดูด้วย `pnpm exec playwright show-trace <ไฟล์ trace.zip>`)

## ตรวจคุณภาพโค้ด

บนเครื่อง (ต้อง `uv sync` และ `pnpm install` ตามหัวข้อก่อนหน้าก่อน)

```bash
# Backend
cd backend
uv run ruff check . && uv run mypy app
uv run pytest -q

# Chatbot safety evaluation (deterministic CI; writes backend/reports/safety_eval.md)
uv run pytest -q tests/chatbot
# Live OpenRouter evaluation (requires OPENROUTER_API_KEY and OPENROUTER_MODEL)
uv run pytest -q tests/chatbot -m live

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

test ของ backend ต้องมี db ของ compose รันอยู่ (`docker compose up -d db`) เพราะทดสอบกับ PostgreSQL จริง; rate-limit Redis ถูกจำลองใน test และไม่ต้องเปิด service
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
│   │   │   ├── ingestion/     # adapter ของแหล่งข้อมูล + mock (ADR 004)
│   │   │   └── alerts/        # นโยบายแจ้งเตือน, ข้อความ, dispatcher + pywebpush (ADR 007)
│   │   ├── scripts/       # seed, export_openapi, generate_vapid, alerts (อนุมัติ/ยกเลิก/ส่ง)
│   │   └── workers/       # scheduler (รอบคำนวณ + dispatch ทุกนาที)
│   ├── config/            # risk_weights.yaml: น้ำหนักและเกณฑ์ของ Risk Engine
│   ├── data/seed/         # ข้อมูลตั้งต้นของตำบล (สมมติ) และ action_templates_th.yaml (ร่างข้อความเตือน)
│   └── tests/
├── frontend/
│   ├── app/               # หน้าเว็บ (App Router): /, area/[tambonId]/, alerts/, onboarding/
│   ├── components/        # RiskMap, RiskCard, SimulatedBadge, StaleBadge, ReasonList, ScoreHistoryChart,
│   │                      # AlertBanner, AlertList, PushStatus, Onboarding, PwaSetup
│   ├── lib/               # api.ts (typed client), backend.ts, loaders.ts, reasons.ts, i18n.ts, format.ts,
│   │                      # push.ts, pwa.ts, sound.ts (ไซเรน + สั่น), alerts.ts (การเตือนและการรับทราบบนเครื่อง)
│   │                      # api-schema.d.ts + openapi.json (generate)
│   ├── public/            # manifest.json, sw.js (service worker), icons/
│   ├── scripts/           # generate-icons.mjs (วาดไอคอน PNG ด้วย Node ล้วน)
│   ├── e2e/               # Playwright: mock-api.mjs + fixtures.mts + pwa-helpers.ts + *.spec.ts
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
| log ของ worker ขึ้น `Web Push is off` | ยังไม่ได้ตั้ง VAPID keys หรือตั้งไม่ครบ/ไม่เข้าคู่กัน (log บอกสาเหตุ) ดูหัวข้อ [การแจ้งเตือน](#การแจ้งเตือน-web-push) |
| มีการเตือนด่วนแต่ไม่มี push | การเตือนด่วนรออนุมัติ: `docker compose exec backend python -m app.scripts.alerts list` แล้ว `approve <รหัส>` |
| `POST /api/v1/push/subscribe` ได้ 422 ว่า host `is not allowed` | browser นี้ใช้ push service ที่ไม่อยู่ใน `PUSH_ENDPOINT_HOSTS` ถ้าเชื่อถือได้ให้เพิ่ม host นั้นใน `.env` |
| เปิดผ่าน tunnel บนมือถือแล้วหน้าเว็บค้าง กดอะไรไม่ได้ และ log ของ frontend ขึ้น `Blocked cross-origin request` | ยังไม่ได้ตั้ง `FRONTEND_ALLOWED_DEV_ORIGINS` (เช่น `*.trycloudflare.com`) แล้ว `docker compose up -d frontend` |
| iPhone ไม่ขึ้นหน้าต่างขออนุญาตแจ้งเตือน หรือหัวหน้าขึ้น "iPhone: ติดตั้งแอปก่อน" | ต้องเปิดจากไอคอนบนหน้าจอโฮม ไม่ใช่จาก Safari และต้องเป็น iOS 16.4 ขึ้นไป |
| หัวหน้าขึ้น "แจ้งเตือน: ถูกปิดกั้น" | เคยกด "ไม่อนุญาต" ไว้ ต้องเปิดในการตั้งค่า (Android: Chrome → การตั้งค่าเว็บไซต์ → การแจ้งเตือน, iPhone: การตั้งค่า → การแจ้งเตือน → แอปนี้) |
| หน้าจอแดงขึ้นแต่ไม่มีเสียง | browser ไม่ให้เว็บเล่นเสียงจนกว่าจะแตะหน้าเว็บ ให้แตะ "เปิดเสียงเตือน" (และตรวจสวิตช์เงียบของ iPhone) |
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
