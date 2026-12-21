# API

สรุป endpoint ของ backend ต้องอัปเดตไฟล์นี้ทุกครั้งที่เพิ่มหรือเปลี่ยน endpoint
เมื่อ backend รันอยู่ ดูเอกสารแบบโต้ตอบ (OpenAPI) ได้ที่ `/docs` ส่วน frontend เรียกผ่าน typed client ที่ `frontend/lib/api.ts` (ดูหัวข้อท้ายไฟล์)

## Endpoint ที่มีอยู่

ไม่มี endpoint ไหนต้องล็อกอิน (กฎเหล็กข้อ 8: ไม่เก็บชื่อหรือเบอร์โทร)

response JSON ทุก endpoint ยกเว้น `/health` และ `POST /api/v1/chat` สืบทอด metadata จาก `ResponseMeta`: `computed_at` เป็น UTC ISO 8601 และ
`is_simulated` เป็น boolean สำหรับ collection ใช้เวลา `computed_at` ล่าสุดในรายการ และเป็นข้อมูลจำลองเมื่อมีรายการใดรายการหนึ่ง
เป็นข้อมูลจำลอง สำหรับคะแนนความเสี่ยงและการเตือน `computed_at` มาจาก `risk_score.computed_at` ไม่ใช่เวลาที่เรียก API
เมื่อ collection ว่าง หรือรายการสถานะไม่มีข้อมูลอ้างอิง `computed_at` ใช้เวลาตรวจสอบ response; ฟิลด์เฉพาะเช่น
`latest_computed_at` ยังคงเป็น `null` เพื่อบอกว่าไม่มีคะแนนจริง

ข้อมูลพื้นที่อ้างอิงใช้เวลาสร้าง response เพราะไม่มีเวลา compute ในตาราง `area` โดย GeoJSON ใส่ metadata ทั้งที่ root,
แต่ละ feature และ `properties` ส่วน push endpoints ใช้เวลารับคำขอและ `is_simulated: false` เพราะไม่มี observation เป็น input

อ่านอย่างเดียว (`GET`)

| Path | ใช้ทำอะไร | Response schema | Client |
|---|---|---|---|
| `/health` | ตรวจว่า process ของ API ยังรับ request ได้ | `HealthResponse` | – |
| `/api/v1/areas` | ขอบเขตทุกตำบลเป็น GeoJSON (สำหรับแผนที่) | `AreaCollection` | `listAreas()` |
| `/api/v1/areas/{area_id}` | ตำบลเดียว พร้อมพารามิเตอร์ที่ Risk Engine ใช้ | `AreaDetail` | `getArea(id)` |
| `/api/v1/risk/latest` | คะแนนล่าสุดของทุกตำบล | `RiskLatestResponse` | `getLatestRisk()` |
| `/api/v1/risk/{area_id}` | คะแนนล่าสุดของตำบลเดียว พร้อมเหตุผล (`components`) | `RiskDetail` | `getRisk(id)` |
| `/api/v1/risk/{area_id}/history` | คะแนนย้อนหลัง | `RiskHistory` | `getRiskHistory(id, {hours})` |
| `/api/v1/alerts/active` | การเตือนที่ยังมีผล พร้อมรายการเตรียมตัว | `ActiveAlerts` | `getActiveAlerts({areaId})` |
| `/api/v1/status` | ความสดของข้อมูลแต่ละแหล่งและคะแนนล่าสุดของแต่ละตำบล | `StatusResponse` | `getStatus()` |
| `/api/v1/push/vapid-public-key` | กุญแจสาธารณะ VAPID สำหรับ `PushManager.subscribe()` | `VapidPublicKey` | `getVapidPublicKey()` |

เขียนข้อมูล (body เป็น JSON)

| Method และ Path | ใช้ทำอะไร | Request → Response | Client |
|---|---|---|---|
| `POST /api/v1/alerts/{alert_id}/ack` | รับทราบการเตือนบนเครื่องนี้ (หยุดส่งซ้ำ) | `AckRequest` (ไม่ส่งก็ได้) → `AckResponse` | `ackAlert(id, {endpoint})` |
| `POST /api/v1/push/subscribe` | บันทึก push subscription และตำบลที่ติดตาม | `PushSubscribeRequest` → `PushSubscribeResponse` | `subscribePush(body)` |
| `DELETE /api/v1/push/subscribe` | ยกเลิก subscription | `PushEndpointRequest` → `PushUnsubscribeResponse` | `unsubscribePush({endpoint})` |
| `POST /api/v1/push/test` | ส่งการแจ้งเตือนทดสอบไปที่ subscription นี้เท่านั้น | `PushEndpointRequest` → `PushTestResponse` | `sendTestPush({endpoint})` |
| `POST /api/v1/chat` | ส่งข้อความและรหัสตำบล (ถ้ามี); SSE ส่ง `token`, `done` หรือ `error` | `ChatRequest` → SSE | `streamChat(body)` |

เวลาทั้งหมดเป็น UTC รูปแบบ ISO 8601 (`2026-12-09T10:07:00Z`) error ตอบเป็น `{"detail": "..."}` (ภาษาอังกฤษ ข้อความภาษาไทยอยู่ฝั่ง frontend)
พารามิเตอร์หรือ body ผิดชนิดหรือนอกช่วงได้ `422` ซึ่ง `detail` เป็นรายการ `[{"loc": [...], "msg": "...", "type": "..."}]` (รหัสตำบลต้องอยู่ระหว่าง 1 ถึง 2147483647)
ตำบลที่ไม่มีได้ `404`

Chatbot ใช้ `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` และ `OPENROUTER_BASE_URL`; เหตุฉุกเฉินตอบจาก `EMERGENCY_NUMBERS`
ก่อนเรียก LLM. เอกสาร Markdown/TXT ที่ผู้ดูแลตรวจสอบแล้ววางใน `backend/data/knowledge/`
และสั่ง `cd backend && uv run python -m app.scripts.index_knowledge` เพื่อสร้าง embeddings ใน pgvector.
หากยังไม่มีเอกสารหรือข้อมูลศูนย์พักพิง ระบบจะแจ้งว่าไม่มีข้อมูลแทนการแต่งแหล่งอ้างอิงหรือสถานที่ขึ้นเอง.
`ChatRequest.session_id` ต้องเป็น UUID สำหรับแยกบทสนทนา; ระบบกรองชื่อและเบอร์โทรออกก่อนบันทึกหรือส่งข้อความไปยัง LLM.

## ข้อมูลจำลองและข้อมูลล่าช้า (กฎเหล็กข้อ 2 และ 3)

ทุกรายการที่มีตัวเลขความเสี่ยง (`RiskSummary`, `RiskDetail`, `RiskHistoryItem`, `ActiveAlert`) มี `computed_at` และ `is_simulated` เสมอ
ข้อมูลความเสี่ยงใช้เวลาจากคะแนนจริงที่เก็บไว้ ส่วน collection ระบุ metadata ที่ root ด้วย โดยรวมจากรายการ
(ถ้าไม่มีรายการจะใช้เวลาตรวจสอบ response และ `is_simulated: false`) ส่วนข้อมูลพื้นที่อ้างอิงมี metadata ทั้งที่ root,
แต่ละ GeoJSON feature และ `properties`; `computed_at` เป็นเวลาสร้าง response เนื่องจากไม่มีเวลา compute ในฐานข้อมูล

- `is_simulated: true` → ต้องแสดงป้าย "ข้อมูลจำลอง" บนการ์ดหรือแผนที่นั้น
- `is_stale: true` → ต้องแสดง "ข้อมูลล่าช้า" เป็นจริงเมื่อ
  1. คะแนนคำนวณไว้นานกว่า `STALE_THRESHOLD_MINUTES` (worker หยุดคำนวณ) **หรือ**
  2. ข้อมูลบางตัวที่อยู่เบื้องหลังคะแนนล่าช้าตอนคำนวณ (`stale_inputs` ไม่ว่าง) คือแหล่งนั้น**เคย**ส่งข้อมูลแต่ข้อมูลล่าสุดเก่ากว่าเกณฑ์
     ไม่ว่าจะเก่ามากแค่ไหน (แหล่งที่ล่มหลายวันยังนับว่าล่าช้า)
  กติกานี้คำนวณที่เดียว (`app/services/risk_view.py`) และใช้เหมือนกันใน `/risk`, `/alerts/active` และ `/status`
- `missing_inputs`: input ที่ใช้ค่า fallback ไม่ว่าจะเพราะล่าช้า ไม่เคยมีข้อมูล หรือถูกปฏิเสธ ใช้บอกว่าคะแนนนี้ "ข้อมูลไม่ครบ"
  ตำบลที่ไม่มีสถานีน้ำทะเลจะมี `tide_*` ใน `missing_inputs` ตลอดแต่ไม่นับว่าล่าช้า

ตัวเลขทุกตัวมาจาก Risk Engine (`risk_score`) API ไม่คำนวณหรือปรับคะแนนเอง (กฎเหล็กข้อ 1)

### GET /health

ตอบ `200` เมื่อ process ของ API ทำงานอยู่ **ไม่ตรวจฐานข้อมูลหรือแหล่งข้อมูลภายนอก**
สถานะของระบบและความสดของข้อมูลอยู่ที่ `GET /api/v1/status`

```bash
curl http://localhost:8000/health
```

```json
{"status": "ok"}
```

### GET /api/v1/areas

ทุกตำบลเป็น GeoJSON `FeatureCollection` ใช้กับ MapLibre ได้ทันที `geometry` เป็น `MultiPolygon` (WGS 84, ลองจิจูดก่อน)
`id` ของ feature คือรหัสตำบล properties: `area_id`, `name_th`, `district_th`, `province_th`, `computed_at`, `is_simulated`

```json
{"type": "FeatureCollection", "computed_at": "2026-12-09T10:07:00Z", "is_simulated": true, "features": [
  {"type": "Feature", "id": 990101, "computed_at": "2026-12-09T10:07:00Z", "is_simulated": true,
   "geometry": {"type": "MultiPolygon", "coordinates": [[[[100.5, 13.0], ...]]]},
   "properties": {"area_id": 990101, "name_th": "ตำบลสมมติหนึ่ง", "district_th": "อำเภอสมมติ",
                  "province_th": "จังหวัดสมมติ", "computed_at": "2026-12-09T10:07:00Z",
                  "is_simulated": true}}
]}
```

### GET /api/v1/areas/{area_id}

ตำบลเดียวเป็น GeoJSON `Feature` มี `computed_at` และ `is_simulated` ที่ root ด้วย; properties เพิ่มจากด้านบน: `cn`, `soil_group`, `elevation_pctile`, `drain_capacity_mm_hr`,
`bank_height_m`, `exposure`, `tide_station_id`, `canal_station_id` (สองตัวหลัง `null` ถ้ายังไม่ทราบ) ไม่พบ → `404`

### GET /api/v1/risk/latest

คะแนนล่าสุดของทุกตำบลที่เคยคำนวณ ใช้ระบายสีแผนที่

| field | ความหมาย |
|---|---|
| `checked_at` | เวลาที่ตอบ |
| `computed_at` | เวลา compute ล่าสุดใน `items`; เวลาตรวจสอบ response เมื่อไม่มีคะแนน |
| `is_simulated` | `true` เมื่อมีคะแนนรายการใดรายการหนึ่งเป็นข้อมูลจำลอง |
| `stale_threshold_minutes` | เกณฑ์ "ล่าช้า" ที่ใช้ |
| `items[]` | `RiskSummary` หนึ่งรายการต่อตำบล เรียงตามรหัสตำบล |
| `areas_without_score` | รหัสตำบลที่ worker ยังไม่เคยคำนวณ (ให้แสดงว่า "ยังไม่มีข้อมูล") |

`RiskSummary`: `area_id`, `name_th`, `score` (0–100), `tier` (`low` / `medium` / `high`), `computed_at`, `valid_for`,
`compound_flag` (น้ำทะเลหนุนพร้อมฝนเกินการระบาย), `is_simulated`, `is_stale`, `stale_inputs`, `missing_inputs`, `engine_version`

```json
{"checked_at": "2026-12-09T10:07:00Z", "computed_at": "2026-12-09T10:02:00Z", "is_simulated": true,
 "stale_threshold_minutes": 90, "areas_without_score": [],
 "items": [{"area_id": 990101, "name_th": "ตำบลสมมติหนึ่ง", "score": 100, "tier": "high",
            "computed_at": "2026-12-09T10:02:00Z", "valid_for": "2026-12-09T10:02:00Z", "compound_flag": true,
            "is_simulated": true, "is_stale": false, "stale_inputs": [], "missing_inputs": [],
            "engine_version": "rules-1.1.0"}]}
```

### GET /api/v1/risk/{area_id}

`RiskSummary` ของตำบลนั้น และเพิ่ม
- `data_version`: ลายนิ้วมือของ observation ที่ใช้ (ข้อมูลชุดเดียวกันได้ค่าเดียวกัน)
- `components`: ทุกค่าเบื้องหลังคะแนน (ปัจจัย น้ำหนัก ส่วนที่แต่ละปัจจัยเพิ่ม compound เกณฑ์ tier และที่มาของ input แต่ละตัวใน `input_sources`)
  โครงสร้างละเอียดอยู่ใน [RISK_METHOD.md หัวข้อ 7](RISK_METHOD.md) ใช้สร้างข้อความเหตุผลภาษาไทยและให้แชทบอทอธิบาย

ถ้ามีหลายคะแนนเวลาเดียวกันพอดี ทุก endpoint เลือกคะแนนที่เป็นข้อมูลจำลองก่อน (ป้ายที่ปลอดภัยกว่า) แล้วจึงแถวที่ใหม่กว่า

`404` มีสองกรณีที่ข้อความต่างกัน: `area 1 not found` (ไม่มีตำบลนี้) และ `area 990101 has no risk score yet` (ยังไม่เคยคำนวณ)

### GET /api/v1/risk/{area_id}/history

คะแนนที่คำนวณในช่วงเวลาที่กำหนด เรียงจากเก่าไปใหม่ สำหรับกราฟ รองรับ `since` และ `until` (เวลา ISO 8601 ที่มี timezone, inclusive)
และ `limit` (ค่าเริ่มต้น 100, ช่วง 1–500; เมื่อเกิน limit เก็บรายการใหม่ที่สุด) หากไม่ระบุ `since` จะใช้ `hours` ย้อนหลัง
(`hours` ค่าเริ่มต้น 48, ช่วง 1–720); ถ้าระบุ `since` จะ override `hours` และ `until` ในอนาคตจะถูกจำกัดเป็นเวลาปัจจุบัน.
ตอบ `area_id`, `hours` (ความยาวหน้าต่างปัดขึ้นเป็นชั่วโมง), `since`, `until`, collection metadata และ `items[]` ที่มี `computed_at`, `valid_for`, `score`, `tier`, `compound_flag`, `is_simulated`, `engine_version`,
`stale_inputs` และ `missing_inputs` (input ที่ล่าช้า / ใช้ fallback **ตอนที่คำนวณจุดนั้น** ใช้แสดงป้ายรายจุดบนกราฟ)
จุดในอดีตไม่มี `is_stale` เพราะความเก่าเป็นธรรมชาติของประวัติ

```bash
curl "http://localhost:8000/api/v1/risk/990101/history?since=2026-12-09T00:00:00Z&until=2026-12-09T10:00:00Z&limit=100"
```

### GET /api/v1/alerts/active

การเตือนที่สถานะ `sent` เรียงจากส่งล่าสุด กรองตำบลได้ด้วย `?area_id=` (ไม่มีตำบลนั้น → รายการว่าง)
การเตือนที่รอผู้ดูแลอนุมัติ (`pending_review`) ยังไม่อยู่ในรายการ การเตือนหลุดจากรายการเมื่อ tier ของตำบลลดลง (ตาม hysteresis)
หรือผู้ดูแลยกเลิก กติกาทั้งหมดอยู่ใน [ADR 007](adr/007-alerts-and-push.md)

response root มี `computed_at` (เวลาคะแนนล่าสุดที่เชื่อมกับรายการ หรือเวลาตรวจสอบ response ถ้าไม่มีรายการ) และ `is_simulated` (มีรายการใดเป็นข้อมูลจำลองหรือไม่)
แต่ละรายการ: `id`, `area_id`, `name_th`, `tier` (`medium` / `high`), `message_th`, `created_at`, `sent_at`, `risk_score_id`,
`actions_th` (รายการเตรียมตัวของ tier นั้น จาก `backend/data/seed/action_templates_th.yaml` ใช้ทำการ์ดเตรียมตัวของการเตือน medium)
และจากคะแนนที่ทำให้เกิดการเตือน: `computed_at`, `is_simulated`, `is_stale`
`message_th` ไม่มีป้ายข้อมูลจำลอง (หน้าเว็บแสดง `SimulatedBadge` จาก `is_simulated` เอง) ส่วนการแจ้งเตือนบนมือถือมีป้ายนำหน้า

### POST /api/v1/alerts/{alert_id}/ack

รับทราบการเตือนบนเครื่องนี้ body: `{"endpoint": "<PushSubscription.endpoint ของเครื่องนี้>"}` หรือไม่ส่ง body ก็ได้
ถ้า endpoint ตรงกับ subscription ที่บันทึกไว้ จะบันทึกลง `alert_ack` และ**หยุดส่งซ้ำ**การเตือนด่วนไปที่เครื่องนั้น

```json
{"alert_id": 12, "recorded": true, "acked_at": "2026-12-09T10:09:00Z",
 "computed_at": "2026-12-09T10:07:00Z", "is_simulated": true}
```

- เรียกซ้ำได้ ได้คำตอบเดิม (`acked_at` เป็นเวลาที่บันทึกครั้งแรก)
- ไม่มี endpoint หรือ endpoint ไม่ตรงกับ subscription ใด → `200` และ `recorded: false` (ไม่บันทึกอะไร) ให้หน้าเว็บจำไว้ในเครื่องเอง
- `404` เมื่อไม่มีการเตือนนี้หรือการเตือนไม่ได้มีผลแล้ว (รอตรวจ ยกเลิก หรือหมดอายุ) ให้หน้าเว็บซ่อนการเตือนนั้นไปเลย

### GET /api/v1/push/vapid-public-key

```json
{"public_key": "BNXkhwwHDiDEdH3DLSg8C5Agq1zElIvPDXTodZnJW4epEa7scO7TPs3ctVCT0WV05IOZSxOG2dnDSAjI02tML6Q",
 "computed_at": "2026-12-12T08:30:00Z", "is_simulated": false}
```

ใช้เป็น `applicationServerKey` ของ `PushManager.subscribe()` (base64url ต้องแปลงเป็น `Uint8Array` ก่อน)
`503` เมื่อ server ยังไม่ได้ตั้ง VAPID keys (หน้าเว็บควรบอกว่ายังเปิดรับแจ้งเตือนไม่ได้)

### POST /api/v1/push/subscribe

body คือ `PushSubscription.toJSON()` บวก `area_ids` (key อื่นเช่น `expirationTime` ไม่ถูกใช้)

```json
{"endpoint": "https://fcm.googleapis.com/fcm/send/...",
 "keys": {"p256dh": "BNXk...", "auth": "90Jf..."},
 "area_ids": [990101]}
```

ตอบ `{"area_ids": [990101], "created": true, "computed_at": "2026-12-12T08:30:00Z", "is_simulated": false}`
(`created: false` เมื่อ endpoint นี้มีอยู่แล้ว ระบบอัปเดตกุญแจและตำบลแทน)
เก็บแค่ endpoint กุญแจ และรหัสตำบล ไม่มีข้อมูลส่วนบุคคล `422` เมื่อ

- `endpoint` ไม่ใช่ `https://` บน push service ที่อนุญาต (`PUSH_ENDPOINT_HOSTS` ค่าเริ่มต้น: `fcm.googleapis.com`, `updates.push.services.mozilla.com`,
  `web.push.apple.com`, `*.notify.windows.com`) มี user/password, port อื่นนอกจาก 443, fragment หรือยาวเกิน 2048 ตัวอักษร
  (กันไม่ให้ใครใช้ server ส่ง request ไปที่อื่น)
- `keys.p256dh` ไม่ใช่จุดบนเส้นโค้ง P-256 แบบ 65 ไบต์ หรือ `keys.auth` ไม่ใช่ 16 ไบต์ (base64url)
- `area_ids` ว่าง มีมากกว่า 50 ตัว หรือมีรหัสตำบลที่ไม่มีในระบบ

### DELETE /api/v1/push/subscribe

body `{"endpoint": "..."}` ตอบ `{"deleted": true, "computed_at": "...", "is_simulated": false}` หรือ `{"deleted": false, ...}`
ถ้าไม่มี subscription นั้น (เรียกซ้ำได้)

### POST /api/v1/push/test

body `{"endpoint": "..."}` ส่งการแจ้งเตือนทดสอบ (ข้อความภาษาไทยจาก `action_templates_th.yaml`) ไปที่ subscription นี้**เท่านั้น** สำหรับขั้นทดสอบในหน้า onboarding
ตอบ `{"sent_at": "...", "computed_at": "...", "is_simulated": false}` เมื่อ push service รับแล้ว

| status | ความหมาย | หน้าเว็บควรทำอะไร |
|---|---|---|
| `404` | ไม่มี subscription นี้ | subscribe ก่อน |
| `410` | push service บอกว่า subscription นี้ไม่มีแล้ว ระบบลบทิ้งแล้ว | subscribe ใหม่ |
| `502` | push service ปฏิเสธ (`detail` มีรหัสหรือสาเหตุ) | ลองใหม่ภายหลัง |
| `503` | server ยังไม่ได้ตั้ง VAPID keys | บอกว่ายังเปิดรับแจ้งเตือนไม่ได้ |

## Push payload (สิ่งที่ service worker ได้รับ)

ทุก push เป็น JSON (UTF-8 ไม่เกิน 3500 ไบต์ ข้อความยาวเกินถูกตัดพร้อม "…") ข้อความมาจาก `action_templates_th.yaml` เท่านั้น
ผู้อ่านคือ service worker `frontend/public/sw.js` (test: `frontend/lib/service-worker.test.ts`) ถ้าเปลี่ยน field ต้องแก้ทั้งสองฝั่ง

การเตือน (`type: "alert"`)

| field | ความหมาย |
|---|---|
| `type` | `"alert"` |
| `alert_id`, `area_id`, `tier` | การเตือน ตำบล และระดับ (`medium` / `high`) |
| `title`, `body` | หัวข้อ (ชื่อตำบล) และข้อความ ถ้าคะแนนมาจากข้อมูลจำลองจะขึ้นต้นด้วย `[ข้อมูลจำลอง] ` ทั้งสองอย่าง (กฎเหล็กข้อ 2) |
| `tag` | `alert-<id>` ใช้เป็น tag ของ notification การส่งซ้ำจะแทนอันเดิม |
| `url` | `/alerts?alert=<id>` หน้าที่ต้องเปิดเมื่อแตะ notification |
| `require_interaction` | `true` สำหรับ `high` (notification ค้างจนผู้ใช้แตะ) |
| `renotify` | `true` เมื่อเป็นการส่งซ้ำ (ให้สั่นและมีเสียงอีกครั้งแม้ tag เดิม) |
| `attempt` | ครั้งที่ส่ง (1 = ครั้งแรก) |
| `is_simulated`, `computed_at` | จากคะแนนที่ทำให้เกิดการเตือน (แสดงป้ายและเวลาอัปเดต) |

push ระดับ `high` ส่งด้วย header `Urgency: high` ระดับ `medium` ใช้ `Urgency: normal` ทุก push มี `TTL` = `PUSH_TTL_SECONDS`
และ `Topic: alert-<id>` (push ที่ยังค้างอยู่สำหรับเครื่องที่ออฟไลน์ถูกแทนด้วยอันใหม่ ไม่สะสม)

การแจ้งเตือนทดสอบ (`type: "test"`): `title`, `body`, `tag: "test"`, `url: "/onboarding"`, `require_interaction: false`, `renotify: true`, `sent_at`

ตัวอย่าง

```json
{"type": "alert", "alert_id": 12, "area_id": 990101, "tier": "high",
 "title": "[ข้อมูลจำลอง] เตือนด่วน: เสี่ยงน้ำท่วมสูง ตำบลสมมติหนึ่ง",
 "body": "[ข้อมูลจำลอง] ย้ายของมีค่า ยา และเอกสารสำคัญขึ้นที่สูงทันที ...",
 "tag": "alert-12", "url": "/alerts?alert=12", "require_interaction": true,
 "renotify": false, "attempt": 1, "is_simulated": true, "computed_at": "2026-12-09T10:07:00Z"}
```

### GET /api/v1/status

ตอบ `200` เมื่อ `mode` เป็น `ok` หรือ `degraded`; ตอบ `503` เมื่อฐานข้อมูลใช้ไม่ได้และ `mode` เป็น `down`
ใช้ทำหน้าสถานะสาธารณะ (`/status`) โดยไม่ยิง probe ไปยัง LLM หรือ push provider แต่ใช้ health result ล่าสุดที่ API/worker บันทึกไว้; ตรวจ Redis สำหรับ rate limit โดยตรง

- `components`: สถานะ `database`, `scheduler`, `rain_data`, `llm`, `push` และ `rate_limit_store`; แต่ละรายการมี `status`, `detail` จากชุดค่าที่กำหนดไว้ และ `checked_at`
- `mode`: `ok` เมื่อทุกส่วนปกติ, `degraded` เมื่อมีบางส่วนไม่ปกติ, `down` เมื่อฐานข้อมูลใช้ไม่ได้
- `data_as_of`: เวลาของข้อมูลฝนล่าสุด หรือ `null` เมื่อยังไม่มีข้อมูลฝน
- `SCHEDULER_STALE_MINUTES` (ค่าเริ่มต้น 30) กำหนดอายุสูงสุดของ health result จาก worker; `RAIN_DATA_STALE_MINUTES` (ค่าเริ่มต้น 90) กำหนดอายุสูงสุดของข้อมูลฝน
- `computed_at` เป็นเวลาข้อมูลล่าสุด หรือเวลา check เมื่อยังไม่มีข้อมูล และ `is_simulated` เป็น `true` เมื่อข้อมูลแหล่งใดหรือคะแนนใดเป็นข้อมูลจำลอง; แต่ละ source/area มี metadata ของตัวเองด้วย

- `sources`: แหล่งที่ตั้งไว้ใน `INGEST_ADAPTERS` (ตามลำดับ) ตามด้วยแหล่งอื่นที่เคยมีข้อมูลในฐานข้อมูล
  - `latest_observed_at`: เวลาของค่าที่วัดได้ล่าสุด, `latest_forecast_issued_at`: เวลาออกพยากรณ์ล่าสุด
  - `observed_is_stale` / `forecast_is_stale`: ค่าวัด / พยากรณ์ล่าสุดเก่ากว่า `STALE_THRESHOLD_MINUTES` นาที (`null` ถ้าแหล่งนี้ไม่เคยส่งข้อมูลชนิดนั้น)
  - `is_stale`: ไม่มีข้อมูลเลย หรือข้อมูลชนิดใดชนิดหนึ่งที่แหล่งนี้ส่งล่าช้า
  - `computed_at`: เวลาข้อมูลล่าสุดของแหล่งนี้ หรือเวลา check เมื่อยังไม่มีข้อมูล
  - `is_simulated`: แหล่งนี้มีข้อมูลจำลองเก็บอยู่ (`false` ถ้ายังไม่มีข้อมูล)
  - `configured`: เป็นชื่อที่ worker เขียนตาม `INGEST_ADAPTERS` และ `MOCK_SCENARIO` (ช่วงซ้อมฝนระเบิดคือ `mock_rain_bomb`)
    API มองไม่เห็นตัวเลือก `--scenario` ที่สั่ง worker โดยตรง
- `areas`: ทุกตำบล พร้อม
  - `computed_at`: เวลา score ล่าสุด หรือเวลา check ถ้ายังไม่มีคะแนน
  - `latest_computed_at`: คะแนนล่าสุดคำนวณเมื่อไร (`null` ถ้ายังไม่เคย)
  - `is_stale` และ `stale_inputs`: **กติกาเดียวกับ `/risk`** ใช้แสดงป้าย "ข้อมูลล่าช้า" (ยังไม่มีคะแนนก็นับว่าล่าช้า)
  - `missing_inputs`: input ของคะแนนล่าสุดที่ใช้ fallback ไม่ว่าด้วยเหตุใด ใช้บอก "ข้อมูลไม่ครบ"
  - `is_simulated`: ข้อมูลคะแนนล่าสุดเป็นข้อมูลจำลอง (`false` ถ้ายังไม่มีคะแนน)
  - `is_simulated` ของคะแนนนั้น (`false` ถ้ายังไม่เคยคำนวณ)

เวลาทั้งหมดเป็น UTC รูปแบบ ISO 8601

```bash
curl http://localhost:8000/api/v1/status
```

```json
{
  "mode": "degraded",
  "components": {
    "database": {"status": "ok", "detail": "healthy", "checked_at": "2026-12-09T10:07:00Z"},
    "scheduler": {"status": "degraded", "detail": "not_checked", "checked_at": "2026-12-09T10:07:00Z"},
    "rain_data": {"status": "degraded", "detail": "stale", "checked_at": "2026-12-09T10:07:00Z"},
    "llm": {"status": "degraded", "detail": "not_configured", "checked_at": "2026-12-09T10:07:00Z"},
    "push": {"status": "degraded", "detail": "not_configured", "checked_at": "2026-12-09T10:07:00Z"},
    "rate_limit_store": {"status": "ok", "detail": "healthy", "checked_at": "2026-12-09T10:07:00Z"}
  },
  "data_as_of": null,
  "computed_at": "2026-12-09T10:07:00Z",
  "is_simulated": false,
  "checked_at": "2026-12-09T10:07:00Z",
  "stale_threshold_minutes": 90,
  "sources": [
    {"source": "mock", "configured": true, "latest_observed_at": "2026-12-09T10:00:00Z",
     "latest_forecast_issued_at": "2026-12-09T10:00:00Z", "observed_is_stale": false,
     "forecast_is_stale": false, "is_stale": false, "is_simulated": true}
  ],
  "areas": [
    {"area_id": 990101, "name_th": "ตำบลสมมติหนึ่ง", "latest_computed_at": "2026-12-09T10:02:11Z",
     "is_stale": false, "is_simulated": true, "stale_inputs": [], "missing_inputs": []}
  ]
}
```

## Typed client (`frontend/lib/api.ts`)

OpenAPI ของ backend คือสัญญาเดียวระหว่าง backend กับ frontend ([ADR 005](adr/005-api-contract-and-client.md))

```ts
import { ApiError, createApiClient } from "@/lib/api";

const api = createApiClient({ baseUrl: "http://localhost:8000" });
const latest = await api.getLatestRisk({ next: { revalidate: 60 } });  // RiskLatestResponse
try {
  await api.getRisk(990101);
} catch (error) {
  if (error instanceof ApiError && error.status === 404) { /* ยังไม่มีคะแนน */ }
}
await api.ackAlert(12, { endpoint: subscription.endpoint });          // POST, body เป็น JSON
```

- ทุก method ตอบ type ที่ generate จาก OpenAPI และชื่อพารามิเตอร์ path/query และ body ของ POST/DELETE ก็ตรวจกับ type ที่ generate เวลาเป็น ISO string ไม่แปลง
- `streamChat()` คืน `Response` สำหรับ SSE และโยน `ApiError` เมื่อ backend ตอบ HTTP error
- error จาก API (รวมถึงคำตอบ 200 ที่ไม่ใช่ JSON เช่นหน้า login ของ Wi-Fi สาธารณะ) เป็น `ApiError` (`status`, `detail`, `url`, `method`)
  ส่วนเครือข่ายล่มจะได้ error เดิมของ `fetch`
- **base URL** ([ADR 006](adr/006-frontend-data-and-map.md)): Server Components ใช้ `serverApi()` ใน `lib/backend.ts`
  ซึ่งเรียก `BACKEND_INTERNAL_URL` (server-only, ค่าเริ่มต้น `http://localhost:8000`, ใน docker compose คือ `http://backend:8000`)
  โดยไม่ cache และมี timeout 8 วินาที ส่วน Client Components เรียก `/api/v1/...` บน origin ของ frontend ซึ่ง `next.config.ts` ส่งต่อไปที่ backend
  ```ts
  const api = createApiClient({ baseUrl: window.location.origin });  // ใน Client Component
  ```
  ซึ่ง `browserApi()` ใน `lib/browser-api.ts` ทำให้แล้ว (ไม่ cache, timeout 10 วินาที) ใช้กับ push และการเตือนในแอป
- หน้าเว็บไม่ได้เรียก API ตรง ๆ แต่ผ่าน `lib/loaders.ts` ที่แปลง 404 และความผิดพลาดเป็นสถานะที่หน้าแสดงเป็นภาษาไทย

**เมื่อเพิ่มหรือแก้ endpoint ต้อง generate ใหม่** ถ้าลืม test ของ backend จะ fail (ทั้งบนเครื่องและใน container ของ backend
ซึ่ง mount `frontend/lib` แบบอ่านอย่างเดียวไว้ให้) และถ้าแก้ `openapi.json` แล้วไม่ `pnpm gen:api` test ของ frontend จะ fail:

```bash
cd backend && uv run python -m app.scripts.export_openapi ../frontend/lib/openapi.json
cd ../frontend && pnpm gen:api       # lib/openapi.json → lib/api-schema.d.ts (ห้ามแก้ไฟล์นี้เอง)
```

แล้วเพิ่ม method ใน `lib/api.ts` และ test ใน `lib/api.test.ts`

## Phase 8 — Community Reports และ Admin

- `POST /api/v1/reports` รับ multipart form: `area_id`, `flooded`, `depth_cm?`, `lat?`, `lon?`, `alert_id?`, `photo?`
- พิกัดถูกปัดเป็นทศนิยม 3 ตำแหน่งและต้องส่ง `lat/lon` พร้อมกัน รูปสูงสุด 5 MB รองรับ JPEG, PNG, WebP
- `area_id` ต้องมีอยู่จริง; `alert_id` ต้องเป็น alert ที่ส่งแล้วของพื้นที่เดียวกัน
- `POST /api/v1/admin/login` รับ `email/password` แล้วคืน Bearer JWT
- `GET /api/v1/admin/alerts/pending`
- `POST /api/v1/admin/alerts/{alert_id}/approve`
- `POST /api/v1/admin/alerts/{alert_id}/cancel`
- `GET /api/v1/admin/reports`
- `POST /api/v1/admin/reports/{report_id}/verify`
- `GET /api/v1/admin/reports/export` ดาวน์โหลดเฉพาะรายงานที่ verified เป็น CSV
- `GET /api/v1/admin/metrics`

JSON responses ของ report และ admin มี `computed_at` กับ `is_simulated` เช่นเดียวกับ endpoint อื่น
`flooded_report_count`, `not_flooded_report_count`, hit rate และ false-alarm rate ใช้เฉพาะรายงานที่
verify แล้วและผูกกับ alert ที่ส่งแล้ว; ack rate คำนวณจากคู่ alert–subscription ที่ push ส่งสำเร็จและได้รับ
การรับทราบ `is_simulated` ของ metrics เป็นจริงเมื่อข้อมูลที่นำมาคำนวณมี alert จากคะแนนจำลอง.

ทุก endpoint `/api/v1/admin/*` ยกเว้น `/login` ต้องส่ง `Authorization: Bearer <token>` สร้างบัญชีด้วย:

```bash
docker compose exec backend python -m app.scripts.create_admin
```
