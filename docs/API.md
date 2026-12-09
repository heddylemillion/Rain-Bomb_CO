# API

สรุป endpoint ของ backend ต้องอัปเดตไฟล์นี้ทุกครั้งที่เพิ่มหรือเปลี่ยน endpoint
เมื่อ backend รันอยู่ ดูเอกสารแบบโต้ตอบ (OpenAPI) ได้ที่ `/docs`

## Endpoint ที่มีอยู่

| Method | Path | ใช้ทำอะไร | Response schema |
|---|---|---|---|
| GET | `/health` | ตรวจว่า process ของ API ยังรับ request ได้ | `HealthResponse` |
| GET | `/api/v1/status` | ความสดของข้อมูลแต่ละแหล่งและคะแนนล่าสุดของแต่ละตำบล ไม่ต้องล็อกอิน | `StatusResponse` |

### GET /health

ตอบ `200` เมื่อ process ของ API ทำงานอยู่ **ไม่ตรวจฐานข้อมูลหรือแหล่งข้อมูลภายนอก**
สถานะของระบบและความสดของข้อมูลอยู่ที่ `GET /api/v1/status`

```bash
curl http://localhost:8000/health
```

```json
{"status": "ok"}
```

### GET /api/v1/status

ตอบ `200` เสมอเมื่อฐานข้อมูลใช้งานได้ ใช้ทำหน้าสถานะสาธารณะ (`/status`) และตรวจว่า worker ยังทำงานอยู่

- `sources`: แหล่งที่ตั้งไว้ใน `INGEST_ADAPTERS` (ตามลำดับ) ตามด้วยแหล่งอื่นที่เคยมีข้อมูลในฐานข้อมูล
  - `latest_observed_at`: เวลาของค่าที่วัดได้ล่าสุด, `latest_forecast_issued_at`: เวลาออกพยากรณ์ล่าสุด
  - `observed_is_stale` / `forecast_is_stale`: ค่าวัด / พยากรณ์ล่าสุดเก่ากว่า `STALE_THRESHOLD_MINUTES` นาที (`null` ถ้าแหล่งนี้ไม่เคยส่งข้อมูลชนิดนั้น)
  - `is_stale`: ไม่มีข้อมูลเลย หรือข้อมูลชนิดใดชนิดหนึ่งที่แหล่งนี้ส่งล่าช้า
  - `is_simulated`: แหล่งนี้มีข้อมูลจำลองเก็บอยู่ (`null` ถ้ายังไม่มีข้อมูล)
  - `configured`: เป็นชื่อที่ worker เขียนตาม `INGEST_ADAPTERS` และ `MOCK_SCENARIO` (ช่วงซ้อมฝนระเบิดคือ `mock_rain_bomb`)
    API มองไม่เห็นตัวเลือก `--scenario` ที่สั่ง worker โดยตรง
- `areas`: ทุกตำบล พร้อม
  - `latest_computed_at` และ `is_stale`: คะแนนล่าสุดคำนวณเมื่อไร และเก่ากว่าเกณฑ์หรือไม่ (บอกว่า worker ยังทำงาน **ไม่ได้**บอกว่าข้อมูลสด)
  - `missing_inputs`: input ของคะแนนล่าสุดที่ขาด ล่าช้า หรือถูกปฏิเสธ (ใช้ fallback) ว่างแปลว่าใช้ข้อมูลจริงครบ **ใช้ค่านี้แสดงป้าย "ข้อมูลล่าช้า"**
  - `is_simulated` ของคะแนนนั้น (`null` ถ้ายังไม่เคยคำนวณ)

เวลาทั้งหมดเป็น UTC รูปแบบ ISO 8601

```bash
curl http://localhost:8000/api/v1/status
```

```json
{
  "checked_at": "2026-12-09T10:07:00Z",
  "stale_threshold_minutes": 90,
  "sources": [
    {"source": "mock", "configured": true, "latest_observed_at": "2026-12-09T10:00:00Z",
     "latest_forecast_issued_at": "2026-12-09T10:00:00Z", "observed_is_stale": false,
     "forecast_is_stale": false, "is_stale": false, "is_simulated": true}
  ],
  "areas": [
    {"area_id": 990101, "name_th": "ตำบลสมมติหนึ่ง", "latest_computed_at": "2026-12-09T10:02:11Z",
     "is_stale": false, "is_simulated": true, "missing_inputs": []}
  ]
}
```

## Endpoint ที่วางแผนไว้

รายการ `/api/v1/...` อยู่ใน `CLAUDE.md` หัวข้อ 9 เมื่อสร้างจริงแล้วให้ย้ายมาไว้ในตารางด้านบน
