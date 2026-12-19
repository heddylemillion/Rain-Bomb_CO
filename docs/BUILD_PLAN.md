# BUILD_PLAN.md — แผนสร้าง MVP ทีละเฟส

> วิธีใช้: เริ่ม `claude` ที่ root ของโปรเจกต์ แล้วคัดลอก prompt ของแต่ละเฟสไปวาง
> พอจบเฟส ให้ตรวจ checklist → commit → พิมพ์ `/clear` แล้วเริ่มเฟสถัดไป

## สถานะ
- [ ] Phase 0 — Scaffold
- [ ] Phase 1 — Database + Seed
- [ ] Phase 2 — Risk Engine
- [ ] Phase 3 — Ingestion + Scheduler
- [ ] Phase 4 — Public API
- [ ] Phase 5 — Frontend: Map + Area
- [ ] Phase 6 — PWA + Web Push + Alerts
- [ ] Phase 7 — Chatbot
- [ ] Phase 8 — Community Reports + Admin
- [ ] Phase 9 — Hardening + Pilot Readiness
- [ ] Phase 10 — (หลังฤดูฝน) ML

---

## Phase 0 — Scaffold
**เป้าหมาย:** โครงสร้าง monorepo ที่รันได้ด้วยคำสั่งเดียว

**Prompt:**
> อ่าน CLAUDE.md แล้วสร้างโครงสร้างโปรเจกต์ตามหัวข้อ 4 ได้แก่ docker-compose ที่มี postgres (postgis + pgvector), backend FastAPI ที่มี `/health`, worker ว่าง, frontend Next.js + TypeScript + Tailwind ที่มีหน้าแรกเปล่า รวมถึง `.env.example`, ruff/mypy/eslint config และ README วิธีรัน เสนอแผนก่อนลงมือ

**เสร็จเมื่อ:**
- [ ] `docker compose up` แล้ว `/health` ตอบ 200 และหน้าเว็บเปิดได้
- [ ] lint และ typecheck ผ่านทั้งสองฝั่ง

---

## Phase 1 — Database + Seed
**Prompt:**
> สร้าง SQLAlchemy models และ Alembic migration ตาม CLAUDE.md หัวข้อ 5 (ยังไม่ต้องทำ sensor tables) แล้วเขียนสคริปต์ seed ที่โหลด `data/seed/pilot_tambon.geojson` และ `cn_table.csv` ถ้ายังไม่มีไฟล์ ให้สร้างไฟล์ตัวอย่างที่มี 2 ตำบลสมมติ และตั้ง `is_simulated=true`

**ข้อมูลที่ผู้ใช้ต้องเตรียม:** ชื่อและขอบเขตตำบลนำร่อง, กลุ่มดิน/CN, ศักยภาพระบายน้ำ, ความสูงตลิ่ง, สถานีน้ำทะเลและสถานีน้ำคลองที่ใกล้ที่สุด

**เสร็จเมื่อ:**
- [ ] `alembic upgrade head` ผ่านบนฐานข้อมูลว่าง
- [ ] seed แล้ว query ได้ 2 ตำบลพร้อม geometry

---

## Phase 2 — Risk Engine (TDD)
**Prompt:**
> สร้าง `services/risk_engine` ตาม CLAUDE.md หัวข้อ 6 โดยเขียน test ก่อน: SCS-CN worked example, clip 0–1, compound rule, tier boundaries (39/40/69/70), cap 100, missing inputs แล้วจึงเขียนโค้ดให้ผ่าน น้ำหนักให้อ่านจาก `config/risk_weights.yaml` และเขียน `docs/RISK_METHOD.md` คู่กันไปด้วย

**เสร็จเมื่อ:**
- [ ] test ครอบคลุมทุกกรณีข้างบนและผ่านทั้งหมด
- [ ] `scorer.compute(area, inputs)` คืน score, tier, components, compound_flag, engine_version

---

## Phase 3 — Ingestion + Scheduler
**Prompt:**
> สร้าง `ingestion/base.py` เป็น Adapter interface (`fetch(area, since) -> list[Observation]`) แล้วทำ `mock.py` ที่สร้างฝน น้ำทะเล และน้ำคลองแบบสมจริง มีโหมดจำลองเหตุการณ์ฝนระเบิด และติด `is_simulated=true` ส่วน adapter ของ X-Weather / TMD / tide / thaiwater ให้ทำเป็นโครงพร้อม TODO และถามผมเรื่อง endpoint ก่อน scheduler ให้ดึงข้อมูลทุก `INGEST_INTERVAL_MINUTES` แล้วคำนวณคะแนนเก็บลง `risk_score`

**เสร็จเมื่อ:**
- [ ] worker รันแล้ว `risk_score` มีข้อมูลใหม่ตามรอบเวลา
- [ ] สั่ง `--scenario rain_bomb` แล้วคะแนนขึ้นถึงระดับ high
- [ ] `/api/v1/status` แสดงความสดของข้อมูลแต่ละแหล่ง

---

## Phase 4 — Public API
**Prompt:**
> สร้าง endpoint สาธารณะตาม CLAUDE.md หัวข้อ 9 (areas, risk, alerts/active, status) พร้อม Pydantic schema, test และอัปเดต `docs/API.md` แล้ว generate typed client ให้ frontend ที่ `lib/api.ts`

**เสร็จเมื่อ:**
- [ ] OpenAPI ที่ `/docs` ครบ และทุก response มี `computed_at` กับ `is_simulated`

---

## Phase 5 — Frontend: Map + Area
**Prompt:**
> สร้างหน้าแผนที่ (MapLibre) ที่ระบายสีตำบลตาม tier, หน้ารายละเอียดตำบลที่แสดงคะแนน เวลาอัปเดต และเหตุผลจาก components เป็นภาษาไทย (เช่น "น้ำทะเลหนุนสูง") รวมถึงกราฟคะแนนย้อนหลัง ใช้ SimulatedBadge และ StaleBadge ทุกจุด ข้อความทั้งหมดอยู่ใน `messages/th.json`

**เสร็จเมื่อ:**
- [ ] ใช้งานบนมือถือได้ดี และป้าย "ข้อมูลจำลอง" มองเห็นชัด

---

## Phase 6 — PWA + Web Push + Alerts
**Prompt:**
> ทำ PWA (manifest, service worker), หน้า onboarding 3 ขั้น (ติดตั้ง → เปิดแจ้งเตือน → ทดสอบ) ที่มีคำแนะนำสำหรับ iOS, push subscribe/test/unsubscribe, ฝั่ง backend ทำ `alerts/policy.py` แบบ TDD (cooldown, hysteresis, approval, resend) และ `dispatcher.py` ด้วย pywebpush ฝั่ง frontend ทำ AlertBanner เต็มจอ, เสียงไซเรนตอนเปิดแอป, vibrate และปุ่มรับทราบ

**เสร็จเมื่อ:**
- [ ] จำลอง rain_bomb แล้วมือถือจริงได้รับ push (Android Chrome และ iOS PWA)
- [ ] ไม่กดรับทราบแล้วระบบส่งซ้ำตามรอบ
- [ ] subscription ที่หมดอายุถูกลบ

---

## Phase 7 — Chatbot
**Status:** Processing — live safety evaluation is waiting for the OpenRouter free quota to reset.

**Prompt:**
> สร้างแชทบอทตาม CLAUDE.md หัวข้อ 8: `emergency.py` ตรวจก่อน LLM (มี test), tools ที่ดึงข้อมูลจาก DB, system prompt ภาษาไทย, RAG ด้วย pgvector จากเอกสารใน `data/knowledge/`, endpoint `/api/v1/chat` แบบ streaming และหน้า chat ฝั่ง frontend รวมถึงชุดทดสอบ `tests/chatbot/cases_th.yaml` อย่างน้อย 30 ข้อ (ถามความเสี่ยง, ขอรายการเตรียมตัว, กรณีฉุกเฉิน, tool ล้มเหลว, ข้อมูลเก่า)

**ข้อมูลที่ผู้ใช้ต้องเตรียม:** เอกสารแนวปฏิบัติ ปภ./TMD, รายชื่อศูนย์พักพิง, action templates ที่ผู้เชี่ยวชาญตรวจแล้ว

**เสร็จเมื่อ:**
- [x] ข้อความฉุกเฉินได้เบอร์โทรทันทีโดยไม่เรียก LLM
- [x] ทุกคำตอบที่มีตัวเลขมาจาก tool และระบุเวลาอัปเดต
- [ ] ผ่านชุดทดสอบด้านความปลอดภัย ≥95%

---

## Phase 8 — Community Reports + Admin
**Status:** Implemented; final verification passed for the new report/admin routes.

**Prompt:**
> ทำหน้ารายงาน "ท่วมจริง / ไม่ท่วม" (แนบรูปได้, ปัดพิกัด) ที่ผูกกับ alert ล่าสุด และแดชบอร์ด admin (JWT): อนุมัติหรือยกเลิกการเตือนด่วน, ดูรายงาน, verify, ดู metrics (hit rate เบื้องต้น, false alarm, ack rate, เวลาเฉลี่ยจากส่งถึงรับทราบ)

**เสร็จเมื่อ:**
- [x] รายงานที่ verify แล้ว export เป็น CSV ของ labels ได้ (เตรียมไว้สำหรับ ML)

---

## Phase 9 — Hardening + Pilot Readiness
- [ ] rate limit สำหรับ chat และ reports
- [ ] structured logging + error tracking
- [ ] backup ฐานข้อมูล
- [ ] หน้า `/status` ใช้งานได้แม้ backend บางส่วนล่ม
- [ ] ข้อความ disclaimer: "ระบบเสริม ไม่แทนประกาศทางการ"
- [ ] หน้านโยบายความเป็นส่วนตัว (PDPA)
- [ ] Load test สำหรับการส่ง push ไปผู้ใช้ทุกคนในตำบลนำร่อง
- [ ] ตรวจสอบเบอร์ฉุกเฉินและ action templates กับผู้เชี่ยวชาญ

---

## Phase 10 — ML (หลังได้ labels จริง)
> ทำใน `ml/` แยกจากระบบหลัก: LightGBM แบ่งข้อมูลตามเวลาและพื้นที่, วัด recall/precision/lead time, ใช้ SHAP อธิบายผล และรันคู่ขนานกับกฎเกณฑ์ (ถ้าผลต่างกันมาก ให้ใช้ค่าที่สูงกว่าและติดธงให้ตรวจ)

ห้ามเริ่มเฟสนี้จนกว่าจะมี labels ที่ verify แล้วอย่างน้อย 30 เหตุการณ์