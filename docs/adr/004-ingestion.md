# ADR 004: การดึงข้อมูล (ingestion), สัญญาของ adapter และรอบคำนวณของ worker

- สถานะ: ใช้อยู่
- วันที่: 2026-12-09

## บริบท

Phase 3 ต้องดึงข้อมูลฝน น้ำทะเล และน้ำคลองจากหลายแหล่ง เก็บลง `observation` แล้วคำนวณคะแนนลง `risk_score` เป็นรอบ
แหล่งข้อมูลจริงทั้งสี่ (X-Weather, TMD, กรมอุทกศาสตร์, thaiwater) ยังไม่ทราบ endpoint จึงต้องมีข้อมูลจำลองที่สมจริงไปก่อน
และในอนาคตต้องเพิ่มเซนเซอร์ได้โดยไม่ต้องแก้ Risk Engine (CLAUDE.md หัวข้อ 5)

## การตัดสินใจ

1. **Adapter interface** (`services/ingestion/base.py`): `fetch(area, since) -> list[Observation]` คืน `Observation` ของ ORM ที่ยังไม่ได้บันทึก
   worker ตรวจทุกแถวด้วย `validate_observations` ก่อนเก็บ (source และ area ตรง, variable ที่รู้จัก, ค่าเป็นตัวเลขจำกัด, เวลามี time zone,
   `is_simulated` และ `is_forecast` ระบุชัด, พยากรณ์ต้องมี `valid_for`) แถวผิดแม้แถวเดียวทำให้ผลของ adapter นั้นสำหรับตำบลนั้นในรอบนั้นถูกทิ้ง
   แถวของแต่ละ adapter บันทึกใน savepoint ของตัวเอง ถ้าฐานข้อมูลปฏิเสธ จะย้อนเฉพาะแถวของ adapter นั้น
2. **ตัวแปรและเวลา:** `rain_mm` (ฝนของชั่วโมงที่สิ้นสุด ณ เวลาที่ประทับ), `tide_m`, `tide_pctile`, `canal_level_m`
   ค่าที่วัดได้: `observed_at` = เวลาวัด, `valid_for` = NULL ค่าพยากรณ์: `observed_at` = เวลาออกพยากรณ์, `valid_for` = เวลาที่พยากรณ์ถึง
3. **`tide_pctile` มาจาก adapter** (เจ้าของโครงการเลือก) mock คำนวณจากแบบจำลองน้ำทะเลของตัวเองหนึ่งปี adapter จริงต้องใช้ค่าพยากรณ์ทั้งปีของสถานี
4. **กันข้อมูลซ้ำ:** unique index `uq_observation_reading` บน `(area_id, source, variable, observed_at, valid_for)` แบบ `NULLS NOT DISTINCT`
   และ insert แบบ `ON CONFLICT DO NOTHING` การดึงช่วงเวลาซ้อนกันจึงไม่สร้างแถวซ้ำ แต่ละรอบถาม adapter เฉพาะค่าหลังค่าล่าสุดที่เก็บไว้
5. **รอบคำนวณ** (`app/workers/cycle.py`): ทุกตำบล ดึงจากทุก adapter → สร้าง input (`risk_engine/inputs.py`) → คำนวณ → บันทึก `risk_score`
   - `computed_at` = `valid_for` = เวลาเริ่มรอบ
   - `data_version` = `obs-` + 16 ตัวแรกของ sha256 ของ id observation ที่ใช้ (`obs-none` ถ้าไม่มี) ข้อมูลเดียวกันได้ค่าเดียวกัน
   - `is_simulated` = ตำบลเป็นข้อมูลจำลอง **หรือ** observation ใดที่ใช้เป็นข้อมูลจำลอง (กฎเหล็กข้อ 2)
   - `components.input_sources` บันทึกที่มา ความสด และสถานะจำลองของแต่ละ input
6. **ความล้มเหลวไม่ลามข้ามกัน:** adapter ที่ error หรือส่งข้อมูลผิดสัญญาถูก log แล้วข้าม (input ที่เกี่ยวข้องกลายเป็นขาด/ล่าช้า)
   แต่ละตำบล commit แยกกัน ตำบลที่คำนวณไม่ได้ถูก rollback และ log เป็น error โดยตำบลอื่นยังทำงานต่อ รอบที่ล้มทั้งรอบไม่ทำให้ worker หยุด
7. **Scheduler:** APScheduler 3 (`BlockingScheduler`) งานเดียวทุก `INGEST_INTERVAL_MINUTES` เริ่มทันที `max_instances=1`,
   `coalesce=True` และ `misfire_grace_time=None` (หลังเครื่องค้าง รอบที่พลาดรวมเป็นรอบเดียวและยังรัน ค่าเริ่มต้นของไลบรารี 1 วินาทีจะทิ้งรอบนั้น)
   (เวอร์ชัน 4 ยังเป็น alpha) มีตัวเลือก `--once` และ `--scenario`
   ก่อนทุกรอบ worker ตรวจว่าฐานข้อมูลอยู่ที่ migration ล่าสุด ถ้าไม่ใช่จะข้ามรอบ (ไม่เช่นนั้นจะเก็บข้อมูลซ้ำได้)
   `risk_weights.yaml` ที่ผิดทำให้ worker ไม่ยอมเริ่ม session ฐานข้อมูลใช้ time zone UTC เสมอ
8. **แหล่งที่ยังไม่ทราบ API** เป็น `PendingAdapter` ที่ระบุใน docstring ว่าต้องการข้อมูลอะไร `fetch` raise `NotImplementedError`
   และ registry ไม่ยอมให้เปิดใช้ (CLAUDE.md กฎเหล็กข้อ 7)
9. **ข้อมูลของฉากจำลองแยก source:** mock ในฉาก `rain_bomb` บันทึกเป็น `source="mock_rain_bomb"` ไม่ใช่ `mock`
   เมื่อกลับไปโหมดปกติ ข้อมูลซ้อมจะไม่ถูกนำมาคิดคะแนนต่อ (ไม่เช่นนั้นฝนซ้อมจะค้างในหน้าต่าง 18 ชม.) และ `input_sources` บอกได้ว่าคะแนนมาจากการซ้อม
10. **ความสดเริ่มต้น 90 นาที:** ข้อมูลรายชั่วโมงประทับเวลาปลายชั่วโมง เกณฑ์ 60 นาทีจะทำให้ข้อมูลปกติถูกตัดว่าล่าช้าในบางช่วงของทุกชั่วโมง

## ผลที่ตามมา

- เพิ่ม dependency `apscheduler>=3.11,<4` (เจ้าของโครงการอนุมัติ) ซึ่งไม่มี type hints จึงตั้ง mypy ให้ข้าม `apscheduler.*`
- เพิ่ม migration `0002` และตัวแปร `INGEST_INTERVAL_MINUTES`, `STALE_THRESHOLD_MINUTES`, `INGEST_ADAPTERS`, `MOCK_SCENARIO`
- ช่วงเวลาของ input อยู่ใน `risk_weights.yaml` จึงเปลี่ยน `engine_version` เป็น `rules-1.1.0`
- เพิ่มเซนเซอร์ได้โดยไม่แก้ Risk Engine: เขียน adapter, เพิ่มใน registry และใส่ชื่อใน `INGEST_ADAPTERS`
  ถ้าจะให้ทุกอุปกรณ์ `sensor:<device_id>` นับรวมโดยไม่ต้องระบุทีละตัว ต้องเพิ่มการจับคู่แบบ prefix (`sensor:*`) ทั้งใน validation และลำดับแหล่งของ scorer
- `/api/v1/status` แยก "worker ยังคำนวณอยู่" (`areas[].is_stale` ดูจากเวลาคำนวณ) ออกจาก "ข้อมูลยังสด" (`areas[].missing_inputs` และ
  `sources[].observed_is_stale` / `forecast_is_stale`) หน้าแสดงผลต้องใช้อย่างหลังสำหรับป้าย "ข้อมูลล่าช้า"
- endpoint สถานะ GROUP BY ทั้งตาราง `observation` ทุกครั้ง พอรับได้สำหรับ MVP แต่ต้องทำ index หรือตารางสรุปพร้อมนโยบายลบข้อมูลใน Phase 9
- ถ้าแหล่งจริงเผยแพร่ข้อมูลช้า ชั่วโมงระหว่างค่าวัดล่าสุดกับ `now` จะไม่อยู่ในทั้งหน้าต่างข้อมูลวัดและพยากรณ์ (เห็นได้จากจำนวนชั่วโมงใน `input_sources`)
  ควรทบทวนเมื่อรู้ความล่าช้าจริงของแต่ละแหล่ง
- worker เก็บพยากรณ์ทุกรอบที่ออกใหม่ (หนึ่งรอบต่อชั่วโมงสำหรับ mock) ตาราง `observation` จะโตต่อเนื่อง ต้องมีนโยบายลบข้อมูลเก่าใน Phase 9

## ทางเลือกที่ไม่เลือก

- **adapter คืน dataclass ของตัวเองแทน ORM:** แยกชั้นได้ดีกว่า แต่ CLAUDE.md กำหนด `list[Observation]` ไว้ และต้องมีชั้นแปลงเพิ่ม
- **worker คำนวณ `tide_pctile` จากประวัติในฐานข้อมูล:** ต้องรอข้อมูลราว 30 วันก่อนกฎ compound จะใช้ได้
- **วนลูปเองด้วย `threading.Event`:** ไม่ต้องเพิ่ม dependency แต่ต้องเขียนการกันรอบซ้อนและการชดเชยรอบที่พลาดเอง
- **transaction เดียวทั้งรอบ:** ตำบลเดียวที่ผิดจะทำให้ทุกตำบลไม่มีคะแนนรอบนั้น
