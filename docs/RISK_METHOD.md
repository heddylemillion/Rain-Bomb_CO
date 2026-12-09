# RISK_METHOD.md — วิธีคำนวณคะแนนความเสี่ยง

- **engine_version ปัจจุบัน: `rules-1.0.1`** (Phase 1: rule-based) ดูประวัติการเปลี่ยนแปลงในหัวข้อ 9
- โค้ด: `backend/app/services/risk_engine/`
- พารามิเตอร์ทุกตัว: `backend/config/risk_weights.yaml` (ไม่มีค่าใดฝังในโค้ด)
- เอกสารนี้ต้องตรงกับโค้ดและ YAML เสมอ ถ้าพบว่าไม่ตรง ให้ถือว่าเป็นบั๊กและแจ้งผู้ดูแลโครงการ

> ค่าหลายตัวในเวอร์ชันนี้เป็น **ค่าสมมติ** (ดูหัวข้อ "สิ่งที่ต้องยืนยันก่อน pilot") ห้ามใช้ผลกับประชาชนจริงจนกว่าจะได้รับการตรวจสอบ

## 1. ภาพรวม

คะแนนความเสี่ยงคือจำนวนเต็ม 0–100 ต่อหนึ่งตำบลต่อหนึ่งรอบคำนวณ คิดจาก 5 ปัจจัย ได้แก่ น้ำผิวดินจากฝน (SCS-CN), ความสามารถในการระบายน้ำ,
น้ำทะเลหนุน, ระดับน้ำคลอง และความเป็นที่ลุ่ม แล้วปรับด้วยความเปราะบางของพื้นที่ (exposure) และบวกคะแนนเพิ่มเมื่อเกิดเหตุการณ์ซ้อน (compound)

Engine เป็นฟังก์ชันล้วน ไม่อ่านหรือเขียนฐานข้อมูล ผู้เรียก (worker ใน Phase 3) เป็นผู้เตรียมข้อมูลและบันทึกผลลง `risk_score`

```python
from app.services.risk_engine.scorer import compute
from app.services.risk_engine.types import RiskInputs

result = compute(area, RiskInputs(
    rain_mm=250, rain_intensity_mm_hr=80,
    tide_max_next6h_m=1.9, tide_pctile=0.92, canal_level_m=1.6,
))
result.score, result.tier, result.components, result.compound_flag, result.engine_version
```

`area` คือ model `Area` จากฐานข้อมูล หรือ object ใดก็ได้ที่มี `cn`, `elevation_pctile`, `drain_capacity_mm_hr`, `bank_height_m`, `exposure`

## 2. ข้อมูลเข้า

| ข้อมูล | ที่มา | หน่วย | ความหมาย |
|---|---|---|---|
| `rain_mm` | input | มม. | ปริมาณฝนสะสม P ในช่วงเหตุการณ์ ใช้กับ SCS-CN (ช่วงเวลาจะกำหนดใน Phase 3) |
| `rain_intensity_mm_hr` | input | มม./ชม. | ความเข้มฝนสูงสุด |
| `tide_max_next6h_m` | input | ม. | ระดับน้ำทะเลสูงสุดที่คาดใน 6 ชม. ข้างหน้า ติดลบได้ (ต่ำกว่า datum) |
| `tide_pctile` | input | 0–1 | ระดับน้ำทะเลข้างบนอยู่ที่เปอร์เซ็นไทล์เท่าไรของสถิติสถานี ใช้กับกฎ compound เท่านั้น ผู้เรียกเป็นผู้คำนวณ |
| `canal_level_m` | input | ม. | ระดับน้ำคลองปัจจุบัน ติดลบได้ |
| `cn` | ตาราง `area` | – | Curve Number (0 < CN ≤ 100) จาก `cn_table.csv` |
| `elevation_pctile` | ตาราง `area` | 0–1 | เปอร์เซ็นไทล์ความสูง (0 = ต่ำสุด) |
| `drain_capacity_mm_hr` | ตาราง `area` | มม./ชม. | ศักยภาพระบายน้ำ |
| `bank_height_m` | ตาราง `area` | ม. | ความสูงตลิ่ง |
| `exposure` | ตาราง `area` | 0–1 | ความเปราะบางของพื้นที่ |

input ทุกตัวต้องส่งมาเสมอ ถ้าไม่มีข้อมูลต้องส่ง `None` อย่างชัดเจน (ลืมใส่ไม่ได้) ดูหัวข้อ 6

## 3. สูตร

### 3.1 SCS Curve Number (มม.)

```
S  = 25400 / CN - 254
Ia = r * S                         r = scs_cn.initial_abstraction_ratio (0.2)
Q  = (P - Ia)^2 / (P - Ia + S)     ถ้า P > Ia, ไม่เช่นนั้น Q = 0
```

เมื่อ r = 0.2 ตัวหารคือ `P + 0.8 S` ตรงกับ CLAUDE.md หัวข้อ 6 ทุกประการ โค้ดเขียนในรูปทั่วไปเพื่อให้ค่า r อยู่ใน config ได้

### 3.2 ปัจจัย (normalize แล้ว clip ให้อยู่ในช่วง 0–1 ทุกตัว)

```
runoff   = clip(Q / runoff_norm_mm)                           runoff_norm_mm = 150
drainage = clip(rain_intensity_mm_hr / drain_capacity_mm_hr)
tide     = clip(tide_max_next6h_m / tide_max_ref_m)           tide_max_ref_m = 2.0 (ASSUMPTION)
canal    = clip(canal_level_m / bank_height_m)
lowland  = 1 - elevation_pctile
```

### 3.3 คะแนน

```
hazard = 0.30*runoff + 0.25*drainage + 0.20*tide + 0.15*canal + 0.10*lowland
base   = round(100 * hazard * (0.7 + 0.3*exposure))

if tide_pctile >= 0.80 and drainage_ratio >= 1.0:     # compound event
    score = base + 15; compound_flag = True
else:
    score = base

score = min(score, 100)
```

ค่าทุกตัวในสูตรข้างบน (น้ำหนัก, 0.7/0.3, เกณฑ์ compound, โบนัส 15, เพดาน 100) มาจาก `risk_weights.yaml`

### 3.4 ระดับ (tier)

| คะแนน | tier | ความหมาย |
|---|---|---|
| 0–39 | `low` | ความเสี่ยงต่ำ |
| 40–69 | `medium` | เตือนล่วงหน้า (~1 วัน) |
| 70–100 | `high` | เตือนด่วน (1–3 ชม.) |

เกณฑ์มาจาก `tiers.medium_min` (40) และ `tiers.high_min` (70) ใน YAML
การลด tier แบบ hysteresis เป็นหน้าที่ของ alert policy (Phase 6) ไม่ใช่ของ engine

## 4. ลำดับการคำนวณและการปัดเศษ

1. ตรวจพารามิเตอร์ของพื้นที่ (ผิด → `AreaParameterError`)
2. คัดกรอง input (ขาดหรือใช้ไม่ได้ → fallback ดูหัวข้อ 6)
3. คำนวณปัจจัยทั้ง 5 และ clip แต่ละตัวให้อยู่ใน 0–1
4. hazard = ผลรวมถ่วงน้ำหนัก (คำนวณด้วยความละเอียดเต็ม ไม่ปัดระหว่างทาง)
5. คูณ exposure multiplier แล้วปัดเป็นจำนวนเต็มด้วย `round()` ของ Python
   ซึ่งปัดค่า .5 พอดีไปหาเลขคู่ (เช่น 12.5 → 12, 37.5 → 38) ตามที่ CLAUDE.md เขียนไว้ตรงตัว
   ก่อนปัดจะตัดทศนิยมเหลือ 9 ตำแหน่ง เพื่อตัดความคลาดเคลื่อนของเลขทศนิยมฐานสอง
   (เช่น 0.5 × 0.79 × 100 ซึ่งควรเป็น 39.5 แต่คอมพิวเตอร์ได้ 39.49999999999999 จะถูกปัดเป็น 40 ไม่ใช่ 39)
6. บวกโบนัส compound (ถ้าเข้าเงื่อนไข)
7. ตัดที่ `max_score` (100)
8. หา tier จากคะแนนสุดท้าย (หลังบวกโบนัสและตัดเพดานแล้ว)

## 5. กฎ compound

เกิดเมื่อน้ำทะเลหนุนสูง **และ** ฝนตกหนักเกินกว่าที่ท่อจะระบายทันในเวลาเดียวกัน

- เงื่อนไข: `tide_pctile >= 0.80` และ `drainage_ratio >= 1.0` (เท่ากับเกณฑ์ถือว่าเข้า)
- `drainage_ratio` คือ `rain_intensity / drain_capacity` **ก่อน clip** ที่เกณฑ์ 1.0 ผลเหมือนใช้ค่าหลัง clip ทุกประการ
  แต่ถ้าวันหน้าตั้งเกณฑ์เกิน 1 ค่าที่ clip แล้วจะไม่มีวันถึง กฎจะไม่ทำงานโดยไม่มีใครรู้
- **ไม่ประเมินกฎนี้ถ้า `tide_pctile` หรือความเข้มฝนขาดหรือถูกปฏิเสธ** (`compound.evaluated = false`) แม้ค่า fallback จะสูงก็ตาม
  เพื่อไม่ให้โบนัส 15 คะแนนเกิดจากข้อมูลที่เดาเอง
- กฎนี้ทำให้คะแนนกระโดด 15 คะแนน เช่น ตำบล 990101 ที่ base 67 จะกลายเป็น 82 (high) ทันทีที่เข้าเงื่อนไข

## 6. ข้อมูลขาดหรือใช้ไม่ได้

engine **ไม่หยุดทำงาน** เพราะข้อมูลแหล่งเดียวเสีย แต่ **ไม่เงียบ**: ทุกกรณีถูกบันทึกใน `components`

| กรณี | การจัดการ |
|---|---|
| input เป็น `None` | ใช้ fallback ของปัจจัยนั้น, ใส่ชื่อใน `missing_inputs` |
| NaN หรือ infinity | ปฏิเสธ → เหมือน `None` และใส่ใน `rejected_inputs` พร้อมเหตุผล |
| ฝน (`rain_mm`, `rain_intensity_mm_hr`) ติดลบ | ปฏิเสธ |
| `tide_pctile` นอกช่วง 0–1 | ปฏิเสธ (มีผลแค่ปิดกฎ compound ไม่มี fallback) |
| ระดับน้ำทะเล/คลองติดลบ | **ใช้ได้** (ต่ำกว่า datum) ค่า ratio ติดลบจะถูก clip เป็น 0 |
| ระดับน้ำทะเล/คลองต่ำกว่า `screening.min_level_ratio` (−1) × ค่าอ้างอิง (`tide_max_ref_m` หรือ `bank_height_m`) | ปฏิเสธ ถือเป็นรหัส "ไม่มีข้อมูล" เช่น −9999 ไม่ใช่น้ำแห้ง |
| ค่าใหญ่จน ratio เกินขอบเขตตัวเลข | ปฏิเสธ (ฝนสะสมที่ใหญ่มากยังคำนวณได้ โดย runoff ถูก clip เป็น 1) |
| `tide_pctile` ขาด | ไม่มีปัจจัยใดใช้ fallback แต่กฎ compound ไม่ถูกประเมิน |
| พารามิเตอร์ของพื้นที่ผิด (เช่น CN = 0 หรือเล็กจน S ล้นขอบเขต, exposure 1.5) | `AreaParameterError` ทันที เพราะเป็นความผิดของข้อมูลตั้งต้น ต้องแก้ที่ seed |
| `risk_weights.yaml` ผิด (ผลรวมน้ำหนักไม่เท่ากับ 1, key ซ้ำ/เกิน/ขาด, ชนิดข้อมูลผิด) | `RiskConfigError` บอกชื่อ key ตั้งแต่ตอนโหลด |

input ต้องเป็นตัวเลขเท่านั้น `RiskInputs` ปฏิเสธ `True`/`False` และข้อความตั้งแต่ตอนสร้าง (strict) จำนวนเต็มใช้ได้
adapter ใน Phase 3 ควรแปลงรหัส "ไม่มีข้อมูล" ของแต่ละแหล่งเป็น `None` เอง การคัดกรองข้างบนเป็นด่านสุดท้ายเท่านั้น

ค่า fallback (normalized) ทุกตัว = **0.5** (`fallbacks.*` ใน YAML) ตามที่เจ้าของโครงการเลือกเมื่อ 2026-12-09
เหตุผล: ค่า 0 ทำให้คะแนนตกฮวบเมื่อ feed ล่มระหว่างพายุ ส่วนค่า 1 ทำให้เตือนผิดบ่อย

**ผลที่ต้องรู้:** ถ้าทุก feed ล่มพร้อมกัน ตำบลสมมติ 990101 ได้ 50 และ 990102 ได้ 41 ซึ่งเป็น **medium ทั้งคู่**
(medium ส่ง push ได้โดยไม่ต้องอนุมัติ) alert policy ใน Phase 6 ควรตรวจ `missing_inputs` ก่อนส่งการเตือน

## 7. โครงสร้าง `components`

เก็บลง `risk_score.components` (JSONB) เพื่อให้ UI และแชทบอทอธิบายเหตุผลได้โดยไม่ต้องคำนวณเอง
ตัวเลขเก็บด้วยความละเอียดเต็ม การปัดเพื่อแสดงผลเป็นหน้าที่ของ API/UI key ทุกตัวมีเสมอ ค่าที่ขาดเป็น `null`

| key | ความหมาย |
|---|---|
| `engine_version` | เวอร์ชันของวิธีคำนวณ |
| `inputs` | input ที่ใช้จริง (`null` = ขาดหรือถูกปฏิเสธ) |
| `area` | พารามิเตอร์ของพื้นที่ที่ใช้ |
| `derived` | `retention_mm` (S), `initial_abstraction_mm` (Ia), `runoff_mm` (Q), และ ratio ก่อน clip: `runoff_ratio`, `drainage_ratio`, `tide_ratio`, `canal_ratio` (`null` ถ้า input ที่เกี่ยวข้องขาด) |
| `factors.<ชื่อ>` | `value` (0–1 หลัง clip), `weight`, `contribution` (= weight × value), `source` (`observed` / `fallback` / `area`) |
| `hazard` | ผลรวม contribution |
| `exposure_multiplier` | 0.7 + 0.3 × exposure |
| `base_score` | คะแนนก่อนบวก compound |
| `compound` | `evaluated`, `triggered`, `bonus` และค่าที่ใช้เทียบกับเกณฑ์: `tide_pctile` / `tide_pctile_min`, `drainage_ratio` / `drainage_ratio_min` |
| `score` | คะแนนสุดท้าย (หลังบวก compound และตัดเพดาน) ตรงกับ `risk_score.score` |
| `max_score`, `capped` | เพดานคะแนน และ `true` ถ้า base + bonus เกินเพดานจนถูกตัด |
| `tiers` | เกณฑ์ `medium_min`, `high_min` ที่ใช้ตัดสิน tier |
| `missing_inputs` | ชื่อ input ที่ขาดหรือถูกปฏิเสธ (ว่าง = ครบ) |
| `rejected_inputs` | รายการ `{input, value, reason}` ของค่าที่ถูกปฏิเสธ |

## 8. ตัวอย่างการคำนวณ

### 8.1 SCS-CN (unit test บังคับ)

P = 250 มม., CN = 85

```
S  = 25400/85 - 254        = 44.82 มม.
Ia = 0.2 × 44.82           =  8.96 มม.
Q  = (250 - 8.96)^2 / (250 + 0.8 × 44.82) = 203.24 มม.
```

CLAUDE.md ระบุ S ≈ 44.8, Q ≈ 203.3 (tolerance 0.5) ผ่าน

### 8.2 ฝนระเบิดและน้ำทะเลหนุน ที่ตำบลสมมติ 990101

พื้นที่: CN 83, elevation_pctile 0.15, ระบายน้ำ 40 มม./ชม., ตลิ่ง 1.8 ม., exposure 0.8
input: ฝน 250 มม., 80 มม./ชม., น้ำทะเลสูงสุด 1.9 ม. (เปอร์เซ็นไทล์ 0.92), น้ำคลอง 1.6 ม.

| ปัจจัย | คำนวณ | ค่าหลัง clip | น้ำหนัก | contribution |
|---|---|---|---|---|
| runoff | S = 52.02, Ia = 10.40, Q = 196.85 → 196.85/150 = 1.31 | 1.00 | 0.30 | 0.300 |
| drainage | 80/40 = 2.00 | 1.00 | 0.25 | 0.250 |
| tide | 1.9/2.0 = 0.95 | 0.95 | 0.20 | 0.190 |
| canal | 1.6/1.8 = 0.889 | 0.889 | 0.15 | 0.133 |
| lowland | 1 − 0.15 | 0.85 | 0.10 | 0.085 |

```
hazard     = 0.9583
multiplier = 0.7 + 0.3 × 0.8 = 0.94
base       = round(100 × 0.9583 × 0.94) = round(90.08) = 90
compound   : 0.92 >= 0.80 และ 2.00 >= 1.0 → +15 = 105
score      = min(105, 100) = 100 → high, compound_flag = true, capped = true
```

### 8.3 ผลอ้างอิง (golden) ของตำบลสมมติทั้งสอง

| สถานการณ์ | ฝน มม. | มม./ชม. | น้ำทะเล ม. | pctile | คลอง ม. | 990101 | 990102 |
|---|---|---|---|---|---|---|---|
| วันแห้ง | 0 | 0 | 0.8 | 0.30 | 0.5 | 19 low | 14 low |
| ฝนต่อเนื่อง | 60 | 15 | 1.0 | 0.50 | 0.9 | 38 low | 32 low |
| ฝนหนัก น้ำทะเลต่ำ | 150 | 40 | 0.5 | 0.20 | 0.4 | 58 medium | 46 medium |
| ฝนระเบิด + น้ำหนุน | 250 | 80 | 1.9 | 0.92 | 1.6 | 100 high | 88 high |
| ทุก feed ล่ม | – | – | – | – | – | 50 medium | 41 medium |

ตารางนี้ถูก pin ไว้ใน `tests/risk_engine/test_risk_scorer.py`

ข้อสังเกตจากสูตร: ตำบลที่ exposure ต่ำ (เช่น 990102, 0.4) จะถึง high จากฝนอย่างเดียวได้ยาก (ฝนระเบิดได้ base 73 เพราะน้ำหนุนช่วย)
ถ้าผลจริงในพื้นที่ไม่สอดคล้อง ให้ปรับน้ำหนักหลังได้ข้อมูลจริง (และเพิ่ม engine_version)

## 9. การเปลี่ยนวิธีคำนวณ (engine_version)

### ประวัติ

| เวอร์ชัน | วันที่ | การเปลี่ยนแปลง |
|---|---|---|
| `rules-1.0.0` | 2026-12-09 | เวอร์ชันแรกตาม CLAUDE.md หัวข้อ 6 |
| `rules-1.0.1` | 2026-12-09 | ตัดความคลาดเคลื่อนทศนิยมก่อนปัด (39.5 → 40), ปฏิเสธระดับน้ำต่ำกว่า −1 × ค่าอ้างอิง (`screening.min_level_ratio`), ปฏิเสธค่าที่ทำให้ ratio ล้นขอบเขต, RiskInputs ไม่รับ boolean, เพิ่ม `score`/`max_score`/`capped`/`tiers` และรายละเอียด compound ใน components คะแนน golden ไม่เปลี่ยน |

### วิธีเปลี่ยน

`engine_version` อยู่ใน `risk_weights.yaml` รูปแบบ `rules-MAJOR.MINOR.PATCH` (prefix `rules-` แยกจากโมเดล ML ใน Phase 10)
ทุกคะแนนที่บันทึกจะเก็บเวอร์ชันไว้ จึงย้อนดูได้ว่าคะแนนเก่าคิดด้วยวิธีไหน

**ต้องเพิ่มเวอร์ชันทุกครั้งที่แก้สูตรในโค้ดหรือแก้ค่าใด ๆ ใน YAML** แล้วอัปเดต:
1. `PINNED` ใน `tests/risk_engine/test_risk_config.py` (test จะ fail ถ้าแก้ YAML โดยไม่แก้ pin)
2. golden scores ใน `tests/risk_engine/test_risk_scorer.py`
3. เอกสารนี้ (test ตรวจว่าเอกสารนี้ระบุเวอร์ชันปัจจุบัน)

worker และ API อ่าน YAML ครั้งเดียวตอนเริ่ม ต้อง restart หลังแก้

## 10. สิ่งที่ต้องยืนยันก่อน pilot

| ค่า | ค่าปัจจุบัน | สถานะ |
|---|---|---|
| `normalization.tide_max_ref_m` | 2.0 ม. | **ASSUMPTION** รอสถานีน้ำทะเลและ datum ของตำบลนำร่อง |
| `fallbacks.*` | 0.5 | **ASSUMPTION** เลือกโดยเจ้าของโครงการ ต้องให้นักอุทกวิทยาตรวจ |
| `screening.min_level_ratio` | −1.0 | **ASSUMPTION** ต้องตรวจกับ datum ของสถานีจริงว่าระดับน้ำต่ำสุดที่เป็นไปได้อยู่ที่เท่าไร |
| ตาราง CN (`data/seed/cn_table.csv`) | USDA TR-55 | ยังไม่ได้ตรวจว่าเหมาะกับประเทศไทย |
| `normalization.runoff_norm_mm` | 150 มม. | ค่าเริ่มต้นจาก CLAUDE.md ยังไม่ได้สอบเทียบกับเหตุการณ์จริง |
| น้ำหนักและเกณฑ์ทั้งหมด | ตาม CLAUDE.md | ยังไม่ได้สอบเทียบ จะทบทวนด้วย labels จากชุมชน (Phase 8–10) |
| วิธีคำนวณ `tide_pctile` และช่วงเวลาของ `rain_mm` | – | กำหนดใน Phase 3 ร่วมกับ adapter ของแต่ละแหล่ง |
