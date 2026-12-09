# ADR 002: การเข้าถึงฐานข้อมูลและการจัดการ schema

- สถานะ: ใช้อยู่
- วันที่: 2026-12-09

## บริบท

Phase 1 เพิ่มตาราง 10 ตารางตาม `CLAUDE.md` หัวข้อ 5 ทุกเฟสถัดไป (Risk Engine, ingestion, API, แจ้งเตือน, แชทบอท) จะอ่านและเขียนตารางชุดนี้
จึงต้องตัดสินใจว่า backend กับ worker จะต่อฐานข้อมูลอย่างไร schema เปลี่ยนด้วยวิธีใด และ test จะรันกับอะไร
MVP มีตำบลนำร่อง 1–2 แห่ง ปริมาณงานต่ำ และฐานข้อมูลใช้ความสามารถเฉพาะของ PostgreSQL (PostGIS, pgvector, JSONB, array)

## การตัดสินใจ

1. **SQLAlchemy 2 แบบ synchronous กับ driver psycopg 3** (`postgresql+psycopg://`)
   engine และ session factory อยู่ที่ `backend/app/core/db.py`
2. **URL ของฐานข้อมูลสร้างจากตัวแปร `POSTGRES_*`** ใน `Settings` ไม่มีตัวแปร `DATABASE_URL`
   process บนเครื่องใช้ `POSTGRES_HOST` กับ `POSTGRES_PORT` จาก `.env` ส่วน container ถูก compose กำหนดเป็น `db:5432`
3. **schema เปลี่ยนผ่าน migration ของ Alembic เท่านั้น** และรันด้วยคำสั่งเอง ไม่รันอัตโนมัติตอน container เริ่ม
   มี test ที่ fail เมื่อ models กับ migration ไม่ตรงกัน
4. **test รันกับ PostgreSQL จริง** ใน db ของ compose โดยใช้ฐานข้อมูลแยกที่ชื่อลงท้าย `_test`
   ซึ่งสร้างใหม่จาก migration ทุกครั้งที่รัน และแต่ละ test ถูก rollback
5. **ค่าที่เป็นตัวเลือกจำกัด** (`soil_group`, `tier`, `status`) เก็บเป็น text พร้อม CHECK constraint ไม่ใช้ชนิด ENUM ของ PostgreSQL
6. **`area.id` มาจากข้อมูล seed** ไม่ให้ฐานข้อมูลสร้างเอง ตำบลจริงใช้รหัสตำบล 6 หลัก

## ทางเลือกที่ไม่เลือก

- **SQLAlchemy แบบ async ทั้งระบบ:** เหมาะกับ endpoint แบบ stream แต่ทุกชั้นต้องเป็น async และ test ซับซ้อนขึ้น
  ยังไม่คุ้มกับปริมาณงานของ MVP และ psycopg 3 ใช้ URL เดียวกันได้ทั้งสองแบบ จึงเปลี่ยนภายหลังได้โดยไม่ต้องเปลี่ยน driver
- **ตัวแปร `DATABASE_URL` ตัวเดียว:** host ต่างกันระหว่างรันบนเครื่องกับใน container และต้องเขียนรหัสผ่านซ้ำกับ `POSTGRES_PASSWORD`
- **รัน migration อัตโนมัติตอน backend เริ่ม:** สะดวก แต่ schema อาจเปลี่ยนโดยไม่มีใครตั้งใจ และ backend กับ worker อาจแย่งกันรัน
- **test กับ SQLite หรือ mock:** ไม่มี PostGIS, pgvector, JSONB และ array จึงทดสอบ constraint และ query จริงไม่ได้
- **ชนิด ENUM ของ PostgreSQL:** การเพิ่มหรือเปลี่ยนค่าต้องใช้ migration แบบพิเศษ และถอยกลับยาก

## ผลที่ตามมา

- endpoint แบบ async (เช่น แชทที่ stream คำตอบ) ต้องเรียกงานฐานข้อมูลผ่าน threadpool หรือกลับมาทบทวนข้อ 1
- คนที่ `git pull` แล้วได้ migration ใหม่ ต้องรัน `alembic upgrade head` เอง (เขียนไว้ใน README)
- การรัน test ต้องมี db ของ compose รันอยู่ และผู้ใช้ฐานข้อมูลต้องมีสิทธิ์สร้างฐานข้อมูล (ผู้ใช้ของ image ทางการมีสิทธิ์นี้)
- ถ้าลบ CHECK constraint ออกจาก model โดยไม่เขียน migration test จะ fail ซึ่งเป็นสิ่งที่ต้องการ
- `rag_document.embedding` ยังไม่กำหนดจำนวนมิติและยังไม่มี index จนกว่าจะเลือกโมเดล embedding ใน Phase 7
