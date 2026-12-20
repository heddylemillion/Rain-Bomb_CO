# Checklist ก่อนเปิดใช้งานจริง (Phase 9)

> **สำคัญ:** เอกสารนี้แยกชัดเจนระหว่างสิ่งที่โค้ด/สคริปต์สร้างและทดสอบอัตโนมัติได้แล้ว กับสิ่งที่**ต้องให้คนจริง/ผู้เชี่ยวชาญ/หน่วยงานทางการยืนยัน** ห้ามเปลี่ยน `review_status: draft` จนกว่าผู้เชี่ยวชาญจะลงนามตรวจแล้ว

---

## ส่วน A — สถานะงานเทคนิคทั้ง 8 ข้อ

- [x] **1. Rate limit สำหรับ `/api/v1/chat` และ `/api/v1/reports`**
  - โค้ด: `backend/app/core/rate_limit.py`, `backend/app/api/v1/chat.py`, `backend/app/api/v1/reports.py`
  - Env vars (เพิ่มใน `.env.example`): `CHAT_RATE_LIMIT_REQUESTS` (20), `CHAT_RATE_LIMIT_WINDOW_SECONDS` (60), `REPORT_RATE_LIMIT_REQUESTS` (10), `REPORT_RATE_LIMIT_WINDOW_SECONDS` (60)
  - กฎความปลอดภัย: คำขอแชทที่มีข้อความฉุกเฉินจะ**ไม่ถูก rate limit** (กฎเหล็กข้อ 5)
  - Test: `backend/tests/test_rate_limit_logging.py`
  - [ ] หมายเหตุ production: หากเปิด API หลาย worker/replica ให้ตั้ง shared rate limit ที่ reverse proxy (Nginx / Cloudflare) เพิ่มด้วย

- [x] **2. Structured logging + error tracking**
  - โค้ด: `backend/app/core/logging.py` (`JsonFormatter`, `request_id_var`), `backend/app/core/errors.py` (`RequestContextMiddleware`, `capture_exception`)
  - Env vars (เพิ่มใน `.env.example`): `LOG_FORMAT=json` (`json` หรือ `text`), `ERROR_TRACKING_WEBHOOK_URL=` (เว้นว่าง = log อย่างเดียว)
  - ทุก HTTP response มี header `X-Request-ID`, unhandled exception ส่งกลับ `500` แบบ sanitized JSON พร้อม `request_id` โดยไม่รั่ว traceback หรือ secrets
  - Test: `backend/tests/test_rate_limit_logging.py`, `backend/tests/test_startup_logging.py`
  - [ ] ก่อนใช้งานจริง: ตั้งค่า `ERROR_TRACKING_WEBHOOK_URL` และ/หรือเชื่อม log aggregator (เช่น Loki / Cloud Logging / Sentry ingest webhook) และทดสอบการแจ้งเตือนเมื่อเกิด error จริง

- [x] **3. Backup & Restore ฐานข้อมูล**
  - สคริปต์: `backend/scripts/backup_db.sh`, `backend/scripts/restore_db.sh` (รองรับทั้ง Docker Compose และ PostgreSQL ภายนอก)
  - สร้างไฟล์ `.dump` (custom format) + `.sha256` checksum, ตรวจความถูกต้องด้วย `pg_restore --list`, ลบไฟล์เก่าตาม `--keep-days` (ค่าเริ่มต้น 14 วัน), และเพิ่ม `backups/` ใน `.gitignore`
  - ตัวอย่างคำสั่ง:
    ```bash
    ./backend/scripts/backup_db.sh --keep-days 14
    ./backend/scripts/restore_db.sh backups/<file>.dump --confirm
    ```
  - [ ] ก่อนใช้งานจริง: ตั้ง cron/scheduler สำรองข้อมูลทุกวัน, สำรองไว้คนละเครื่อง/object storage ที่เข้ารหัส, และ**ซ้อมกู้คืนจริง (restore drill)** อย่างน้อย 1 ครั้ง

- [x] **4. หน้า `/status` ใช้งานได้แม้ backend บางส่วนล่ม**
  - Backend: `backend/app/api/v1/status.py` แยก `try/except SQLAlchemyError` ระหว่าง query `observation` กับ `area`/`risk_score` เพื่อให้ส่วนที่ยังใช้งานได้ตอบกลับต่อได้
  - Frontend: `frontend/app/status/page.tsx` และ `loadStatusPage()` ใน `frontend/lib/loaders.ts` ใช้ `Promise.allSettled([getStatus, listAreas, getLatestRisk])` แสดง 3 สถานะชัดเจน (ปกติ / บางส่วน / ติดต่อไม่ได้)
  - Test: `backend/tests/test_rate_limit_logging.py`, `frontend/lib/loaders.test.ts`

- [x] **5. ข้อความ disclaimer: "ระบบเสริม ไม่แทนประกาศทางการ"**
  - อัปเดต `common.officialNotice` ใน `frontend/messages/th.json` เป็น `"ระบบเสริม ไม่แทนประกาศทางการ — โปรดติดตามและปฏิบัติตามประกาศของหน่วยงานทางการ"`
  - แสดงใน footer ทุกหน้า (`frontend/app/layout.tsx`) และใน `AlertBanner.tsx`

- [x] **6. หน้านโยบายความเป็นส่วนตัว (PDPA)**
  - หน้าใหม่: `frontend/app/privacy/page.tsx` (ข้อความทั้งหมดอยู่ใน `frontend/messages/th.json`) และลิงก์จาก footer ทุกหน้า
  - ระบุข้อมูลที่เก็บจริง (Web Push keys, รายงานชุมชนที่ปัดพิกัด 3 ตำแหน่ง, `chat_log` ที่กรองเบอร์โทร/ชื่อเบื้องต้น) และข้อมูลที่ไม่เก็บ (ไม่มีชื่อ เบอร์โทร อีเมล ของผู้ใช้ทั่วไป ไม่มีโฆษณา)
  - [ ] **ก่อนใช้งานจริง:** แทนที่ข้อความ placeholder ใน `privacy.controllerBody` ด้วยชื่อหน่วยงาน/ผู้ควบคุมข้อมูล ที่อยู่ และอีเมลติดต่อจริง และให้ฝ่ายกฎหมายตรวจทาน

- [x] **7. Load test สำหรับการส่ง push ไปผู้ใช้ทุกคนในตำบลนำร่อง**
  - สคริปต์: `backend/scripts/load_test_push.py` (ใช้ `FakeLoadSender` ไม่ยิง network จริง และ**ปฏิเสธการรันกับฐานข้อมูลที่ไม่ได้ลงท้าย `_test`**)
  - ตัวอย่างคำสั่ง:
    ```bash
    cd backend && POSTGRES_DB=rainburst_test uv run python scripts/load_test_push.py \
      --subscribers 1000 --area-id 990101 --failure-every 50 --gone-every 100 --max-seconds 60
    ```
  - [ ] **ก่อนใช้งานจริง:** กำหนดจำนวนผู้ใช้เป้าหมายจริงของตำบลนำร่อง และจำลอง latency ของ push service จริง (`--latency-ms`) เพื่อประเมินว่า `dispatch()` แบบ synchronous เพียงพอหรือควรเปลี่ยนเป็น worker pool/concurrency

- [ ] **8. ตรวจสอบเบอร์ฉุกเฉินและ action templates กับผู้เชี่ยวชาญ** *(รอมนุษย์/ผู้เชี่ยวชาญตรวจและลงนาม — ระบบยังคง `review_status: draft`)*

---

## ส่วน B — แบบฟอร์มตรวจสอบเบอร์ฉุกเฉิน (ก่อนเปิดใช้งานจริง)

> ค่าปัจจุบันใน `.env.example` คือ `EMERGENCY_NUMBERS=191,1669,1784` — **ยังไม่ได้รับการยืนยันจากหน่วยงาน**

| เบอร์ | หน่วยงานที่ต้องยืนยัน | ใช้กับเหตุการณ์ | ตรวจแล้ว | ผู้ตรวจสอบ / วันที่ |
|---|---|---|---|---|
| `191` | สำนักงานตำรวจแห่งชาติ | เหตุฉุกเฉินทั่วไป | [ ] | |
| `1669` | สถาบันการแพทย์ฉุกเฉินแห่งชาติ (สพฉ.) | เจ็บป่วยฉุกเฉิน / กู้ชีพ | [ ] | |
| `1784` | กรมป้องกันและบรรเทาสาธารณภัย (ปภ.) | สาธารณภัย / น้ำท่วม | [ ] | |
| *(เพิ่ม)* | ปภ.จังหวัด / อบต. / เทศบาลในพื้นที่นำร่อง | ประสานงานระดับตำบล | [ ] | |

---

## ส่วน C — แบบฟอร์มตรวจสอบ `action_templates_th.yaml`

> ไฟล์ต้นฉบับ: `backend/data/seed/action_templates_th.yaml` (สถานะปัจจุบัน: `review_status: draft`, `reviewed_by: null`)
> **เกณฑ์การตรวจ:** (1) ห้ามสั่งอพยพ ให้ชี้ไปยังประกาศทางการ (2) บอกสิ่งที่ต้องทำก่อน แล้วค่อยบอกเหตุผล (3) ไม่ใส่เบอร์โทรที่ยังไม่ยืนยัน (4) ใช้ได้เฉพาะ placeholder `{area_name}`, `{time}`, `{score}`

### `alerts.high.general` (เตือนด่วน: คาดว่าอาจท่วมใน 1–3 ชม.)
- **Title:** `เตือนด่วน: เสี่ยงน้ำท่วมสูง {area_name}`
- **Body:** `ย้ายของมีค่า ยา และเอกสารสำคัญขึ้นที่สูงทันที และโปรดปฏิบัติตามประกาศทางการ ความเสี่ยงน้ำท่วม {score}/100 อาจเกิดน้ำท่วมใน 1-3 ชั่วโมง (อัปเดต {time} น.)`
- **Actions (6 ข้อ):**
  1. ย้ายของมีค่า ยาประจำตัว และเอกสารสำคัญขึ้นที่สูง
  2. ปิดสวิตช์ไฟและแก๊สในจุดที่น้ำอาจท่วมถึง
  3. ย้ายรถไปจอดในที่สูง
  4. ดูแลผู้สูงอายุ เด็ก และผู้ป่วยในบ้านให้อยู่ใกล้ตัว
  5. ห้ามเดินหรือขับรถผ่านทางน้ำไหล
  6. ติดตามและปฏิบัติตามประกาศทางการอย่างใกล้ชิด
- [ ] ผู้เชี่ยวชาญตรวจแล้ว / [ ] อนุมัติเปลี่ยนเป็น `review_status: reviewed`

### `alerts.medium.general` (เตือนล่วงหน้า: ~1 วัน)
- **Title:** `เตือนล่วงหน้า: เฝ้าระวังน้ำท่วม {area_name}`
- **Body:** `โปรดเตรียมพร้อมตามรายการเตรียมตัว และติดตามประกาศทางการ ความเสี่ยงน้ำท่วม {score}/100 อาจมีฝนหนักในราว 1 วันข้างหน้า (อัปเดต {time} น.)`
- **Actions (5 ข้อ):**
  1. เตรียมไฟฉาย แบตเตอรี่สำรอง น้ำดื่ม และอาหารแห้ง
  2. เก็บเอกสารสำคัญและยาประจำตัวไว้ในถุงกันน้ำ
  3. ชาร์จโทรศัพท์และพาวเวอร์แบงก์ให้เต็ม
  4. ทำความสะอาดท่อและรางระบายน้ำรอบบ้าน
  5. ติดตามประกาศทางการ
- [ ] ผู้เชี่ยวชาญตรวจแล้ว / [ ] อนุมัติเปลี่ยนเป็น `review_status: reviewed`

### `test_notification`
- **Title:** `ทดสอบการแจ้งเตือน`
- **Body:** `เครื่องนี้รับการแจ้งเตือนความเสี่ยงน้ำท่วมได้แล้ว (ส่งเมื่อ {time} น.)`
- [ ] ผู้เชี่ยวชาญตรวจแล้ว

### ลงนามผู้เชี่ยวชาญ
- ชื่อ-ตำแหน่ง / หน่วยงาน: `______________________________________`
- วันที่ตรวจทาน: `______________________________________`
- หมายเหตุหลังแก้ไข: เมื่อตรวจครบแล้วให้เปลี่ยน `review_status: reviewed` และกรอก `reviewed_by` ใน `backend/data/seed/action_templates_th.yaml` แล้วรัน `docker compose restart backend worker`

---

## ส่วน D — เอกสารและข้อมูลอื่นที่ยังรอตรวจก่อน pilot

- [ ] `backend/data/knowledge/flood-safety-guideline-draft.md`: เพิ่มแหล่งอ้างอิงที่ตรวจสอบแล้ว ชื่อหน่วยงาน วันที่เผยแพร่ และวันที่ตรวจทาน
- [ ] `backend/data/seed/pilot_tambon.geojson`: แทนที่ข้อมูลทดสอบ `990101`/`990102` ด้วยขอบเขตและค่ากายภาพจริงของตำบลนำร่อง แล้วตั้ง `is_simulated: false` เฉพาะตำบลจริงเท่านั้น
- [ ] `backend/data/seed/cn_table.csv`: ให้ผู้เชี่ยวชาญอุทกวิทยายืนยันค่า CN สำหรับประเทศไทย (ปัจจุบันอิง USDA TR-55 1986)
- [ ] `VAPID_SUBJECT` ใน `.env`: เปลี่ยนจาก placeholder เป็นอีเมล/URL ติดต่อจริงของระบบ
- [ ] ทดสอบรับ Web Push บนมือถือจริง (Android Chrome และ iOS PWA)
- [ ] รัน live safety evaluation (`pytest -m live`) เมื่อมี quota API ของ OpenRouter พร้อมใช้งาน
