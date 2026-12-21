# ADR 008: Redis สำหรับ shared rate limit

## บริบท

Chat และ community reports มี per-client sliding-window rate limit. ตัวนับใน process
แยกจากกันและทำให้ limit หลบได้เมื่อ API รันหลาย worker หรือ replica. Emergency chat
ต้องไม่ถูก rate limit. เมื่อ shared store ใช้ไม่ได้ เราต้องเลือกว่าจะยอมรับ traffic โดย
ใช้ตัวนับแยก process หรือปฏิเสธคำขอปกติ.

## การตัดสินใจ

- ใช้ Redis sorted set กับ Lua script atomic เพื่อคำนวณหน้าต่างเลื่อนร่วมกันทุก API process.
- ใช้เวลา Redis server ภายใน script เพื่อหลีกเลี่ยง clock skew ระหว่าง API replicas.
- เก็บ hash ของ client address พร้อม endpoint ใน key; แต่ละ key หมดอายุหลัง rate-limit window.
- รับ `X-Forwarded-For` เฉพาะจาก `TRUSTED_PROXY_IPS` ที่ส่งให้ Uvicorn; ค่าว่างคือไม่เชื่อ proxy ใด และไม่อนุญาต `*`.
- Fail closed: ถ้า Redis ใช้ไม่ได้ chat ปกติและ reports ตอบ `503` พร้อม `Retry-After`; emergency chat
  ตรวจจับก่อนและ bypass limiter.
- Local Compose ใช้ Redis แบบ ephemeral โดยปิด RDB/AOF persistence และไม่ publish port ออก host. Production ต้องกำหนด
  Redis ที่มี network isolation, authentication และ TLS ตามสภาพแวดล้อม.

## ผลที่ตามมา

- Limits ทำงานข้ามหลาย process และ fail closed เมื่อ Redis ล่ม.
- `GET /api/v1/status` ตรวจ Redis และแสดง `rate_limit_store`.
- การ restart Redis ลบตัวนับของ local service; counters ไม่ใช่ข้อมูลหลักและไม่ persist.
- Redis ต้องพร้อมใช้สำหรับ endpoint ที่ถูกจำกัด; backend ไม่รอ Redis health check เพื่อเริ่มทำงาน
  ทำให้ `/status` ยังรายงานส่วนที่ล่มได้.

## ทางเลือกที่ไม่เลือก

- In-memory limiter ต่อ process: ไม่ได้บังคับ quota ร่วมกัน.
- Fail-open/local fallback: เมื่อ Redis ล่ม quota แตกต่างตาม process และทำให้การป้องกันไม่แน่นอน.
- PostgreSQL counters: เพิ่ม write contention บนฐานข้อมูลหลักสำหรับทุก request ที่ถูกจำกัด.
