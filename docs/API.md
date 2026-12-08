# API

สรุป endpoint ของ backend ต้องอัปเดตไฟล์นี้ทุกครั้งที่เพิ่มหรือเปลี่ยน endpoint
เมื่อ backend รันอยู่ ดูเอกสารแบบโต้ตอบ (OpenAPI) ได้ที่ `/docs`

## Endpoint ที่มีอยู่

| Method | Path | ใช้ทำอะไร | Response schema |
|---|---|---|---|
| GET | `/health` | ตรวจว่า process ของ API ยังรับ request ได้ | `HealthResponse` |

### GET /health

ตอบ `200` เมื่อ process ของ API ทำงานอยู่ **ไม่ตรวจฐานข้อมูลหรือแหล่งข้อมูลภายนอก**
สถานะของระบบและความสดของข้อมูลจะอยู่ที่ `GET /api/v1/status` ซึ่งยังไม่ได้สร้าง

```bash
curl http://localhost:8000/health
```

```json
{"status": "ok"}
```

## Endpoint ที่วางแผนไว้

รายการ `/api/v1/...` อยู่ใน `CLAUDE.md` หัวข้อ 9 เมื่อสร้างจริงแล้วให้ย้ายมาไว้ในตารางด้านบน
