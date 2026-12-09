# ADR 005: OpenAPI เป็นสัญญาระหว่าง backend กับ frontend และ typed client

- สถานะ: ใช้อยู่
- วันที่: 2026-12-09

## บริบท

Phase 4 เปิด endpoint สาธารณะชุดแรก (areas, risk, alerts/active, status) และ frontend ต้องเรียกผ่าน typed client ที่ `lib/api.ts` (CLAUDE.md หัวข้อ 9)
ถ้าเขียน type ฝั่ง TypeScript เองจะคลาดกับ Pydantic schema โดยไม่มีใครรู้ ซึ่งอันตรายกับข้อมูลอย่าง `is_simulated` และ `is_stale` ที่กฎเหล็กบังคับให้แสดง

## การตัดสินใจ

1. **OpenAPI ที่ FastAPI สร้างจาก Pydantic schema คือสัญญาเดียว** export ด้วย `python -m app.scripts.export_openapi` แบบเรียง key คงที่
   แล้ว commit เป็น `frontend/lib/openapi.json` operationId ใช้ชื่อฟังก์ชันของ route (`get_risk`, `list_areas`, ...)
2. **type ของ frontend generate ด้วย `openapi-typescript`** (dev dependency ที่เจ้าของโครงการอนุมัติ) เป็น `lib/api-schema.d.ts` ห้ามแก้เอง
3. **`lib/api.ts` เป็น wrapper บาง ๆ ที่เขียนเอง** ไม่มี runtime dependency แต่ละ method ดึง type คำตอบ พารามิเตอร์ path และ query จาก `paths`
   ที่ generate ตาม URL ถ้า backend เปลี่ยนหรือลบ path หรือเปลี่ยนชื่อพารามิเตอร์ `pnpm typecheck` จะ fail
   error จาก API และคำตอบที่ไม่ใช่ JSON เป็น `ApiError` ส่วน error เครือข่ายส่งผ่านตามเดิม
4. **กันสัญญาคลาดสองชั้น:** test ของ backend เทียบ `openapi.json` ที่ commit กับ `app.openapi()` (container ของ backend mount `frontend/lib`
   แบบอ่านอย่างเดียวเพื่อให้ test นี้รันใน container ด้วย) และ test ของ frontend (Vitest) generate type ใหม่ในหน่วยความจำแล้วเทียบกับ `api-schema.d.ts`
   test ของ backend ยังตรวจว่า operationId ไม่ซ้ำ เพราะ type ที่ generate อ้าง operation ด้วย id
5. **ความหมายของ "ข้อมูลล่าช้า" ใน API:** `is_stale` = คะแนนเก่ากว่า `STALE_THRESHOLD_MINUTES` **หรือ** input บางตัวล่าช้าตอนคำนวณ
   input "ล่าช้า" คือแหล่งที่**เคย**ส่งข้อมูลนั้นแต่ข้อมูลล่าสุดเก่ากว่าเกณฑ์ ไม่ว่าจะนานแค่ไหน (worker หาเวลาข้อมูลล่าสุดของแต่ละแหล่งโดยไม่จำกัดช่วง)
   คำนวณที่เดียวใน `app/services/risk_view.py` ซึ่งเป็นที่เดียวที่เลือก "คะแนนล่าสุด" ด้วย (เวลาเท่ากันเลือกคะแนนจำลองก่อน)
   `/risk`, `/alerts/active` และ `/status` ใช้กติกาเดียวกัน `missing_inputs` แยกบอกกรณี "ข้อมูลไม่ครบ"
6. **`computed_at` มีเฉพาะที่มีการคำนวณ** (เจ้าของโครงการเลือก) ทุกรายการความเสี่ยงและการเตือนมี `computed_at` และ `is_simulated`
   รายการที่แสดงเป็น "ปัจจุบัน" (`RiskSummary`, `RiskDetail`, `ActiveAlert`, `AreaStatus`) มี `is_stale` ส่วนจุดในประวัติ (`RiskHistoryItem`)
   มี `stale_inputs` และ `missing_inputs` แทน เพราะความเก่าเป็นธรรมชาติของประวัติ ตำบลมีแค่ `is_simulated` test ตรวจทั้งหมดนี้จาก OpenAPI

## ผลที่ตามมา

- เพิ่ม dev dependency `openapi-typescript` และ `vitest` (frontend มี `pnpm test` ตาม CLAUDE.md หัวข้อ 11)
- เพิ่มหรือแก้ endpoint ต้อง export + `pnpm gen:api` ทุกครั้ง ลืมแล้ว test ฟ้อง (ยังไม่มี CI จึงต้องรัน test ก่อน commit)
- `components` ของคะแนนมี type ใน OpenAPI และเปิดรับ key **ที่เพิ่มขึ้น** (`extra="allow"`) แต่ถ้า engine เวอร์ชันใหม่ลบหรือเปลี่ยนชื่อ key
  ต้องแก้ schema ใน commit เดียวกับที่เพิ่ม `engine_version` ไม่เช่นนั้น `/risk/{id}` ของคะแนนเก่าจะตอบ 500
  ส่วนรายการคะแนน (`/risk/latest`, `/status`) อ่านเฉพาะ key ที่จำเป็นอย่างทนทาน แถวที่ผิดรูปแถวเดียวจึงไม่ทำให้แผนที่ทั้งหน้าล่ม
- base URL, การเรียกจาก browser (CORS หรือ Next rewrite) จะตัดสินใจใน Phase 5 (ตัดสินแล้วใน [ADR 006](006-frontend-data-and-map.md): Next rewrite)

## ทางเลือกที่ไม่เลือก

- **`openapi-fetch`:** เขียนโค้ดน้อยกว่า แต่เพิ่ม runtime dependency และ call site ต้องใช้ path string
- **เขียน type เองโดยไม่ generate:** ไม่ต้องติดตั้งอะไร แต่คลาดจาก backend ได้โดยไม่มีอะไรเตือน
- **ใส่คะแนนล่าสุดไว้ใน `/areas`:** แผนที่เรียกครั้งเดียว แต่ข้อมูลซ้ำกับ `/risk/latest` และ cache ขอบเขตตำบลไม่ได้
