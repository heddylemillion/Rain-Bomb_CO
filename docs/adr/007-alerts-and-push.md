# ADR 007: นโยบายแจ้งเตือน การส่ง Web Push และ PWA

- สถานะ: ใช้อยู่
- วันที่: 2026-12-09

## บริบท

Phase 6 ต้องเปลี่ยนคะแนนจาก Risk Engine เป็นการเตือนที่ถึงมือถือจริง ตาม CLAUDE.md หัวข้อ 7: เตือนสองระดับ (ด่วน high / ล่วงหน้า medium),
ผู้ดูแลอนุมัติการเตือนด่วนก่อน (`URGENT_REQUIRES_APPROVAL`), กันเตือนถี่ด้วย cooldown และ hysteresis, ส่งซ้ำการเตือนด่วนที่ไม่มีใครกดรับทราบ
และลบ subscription ที่ push service บอกว่าไม่มีแล้ว โดยไม่ต้องล็อกอินและไม่เก็บข้อมูลส่วนบุคคล (กฎเหล็กข้อ 8)
ข้อความเตือนต้องมาจาก template ที่ผู้เชี่ยวชาญตรวจ และตัวเลขทุกตัวต้องมาจาก Risk Engine (กฎเหล็กข้อ 1)

การตัดสินใจหลายข้อด้านล่างมาจากหัวหน้างาน (lead) ของ Phase 6 ซึ่งระบุไว้ว่าเป็นข้อตกลง

## การตัดสินใจ (backend)

1. **นโยบายเป็นฟังก์ชันบริสุทธิ์** (`services/alerts/policy.py`: `decide` และ `delivery_due`) ไม่แตะฐานข้อมูล นาฬิกา หรือ settings
   ผู้เรียกส่งทุกอย่างเข้าไป เขียน test ก่อนโค้ด (`tests/alerts/test_alert_policy.py`) ครบทุกกฎและทุกขอบ
   - **tier ปัจจุบันของตำบล** = tier สูงสุดของการเตือนที่ยังมีผล (`sent` หรือ `pending_review`) ถ้าไม่มีคือ `low` ไม่ต้องเก็บสถานะแยก
   - **hysteresis:** tier ขึ้นทันที แต่ลงได้เมื่อคะแนน ≤ เกณฑ์ล่างของ tier นั้น − `ALERT_HYSTERESIS_POINTS` (เช่น high ลงเมื่อ ≤ 65)
     ลงทีละขั้น เกณฑ์มาจาก `tiers` ใน `risk_weights.yaml` ไม่ฝังในโค้ด
   - **หมดอายุ:** การเตือนที่ยังมีผลซึ่งสูงกว่า tier หลัง hysteresis เปลี่ยนเป็น `expired` (รวมที่ยังรอตรวจ เพราะไม่ต้องอนุมัติแล้ว)
   - **ออกการเตือนใหม่:** เป็น tier ของคะแนนเท่านั้น (ไม่สูงกว่าที่ Risk Engine ให้ hysteresis มีไว้ยืดอายุการเตือนเดิม ไม่ใช่สร้างใหม่) เมื่อ
     tier หลัง hysteresis เท่ากับ tier ของคะแนน, ยังไม่มีการเตือน tier นั้นที่มีผลอยู่ และไม่มีการเตือน tier นั้นของตำบลนั้นที่สร้างภายใน
     `ALERT_COOLDOWN_MINUTES` (ไม่ว่าตอนนี้สถานะอะไร รวมที่ถูกยกเลิกหรือหมดอายุ) การขึ้นจาก medium เป็น high ไม่ติด cooldown ของ medium
   - การเตือน medium ที่มีผลอยู่ไม่หมดอายุเมื่อมี high ขึ้นมา (อยู่ซ้อนกัน) เมื่อ high ลดลงมา medium จึงยังมีผลต่อโดยไม่ต้องส่งใหม่
   - **ต้องให้คนตรวจ (`pending_review`):** high เมื่อ `URGENT_REQUIRES_APPROVAL=true` ส่วน medium เมื่อคะแนนมี `stale_inputs`
     หรือ `missing_inputs` ตั้งแต่ 3 ตัวขึ้นไป (**ASSUMPTION** `REVIEW_MISSING_INPUTS_MIN = 3`: ทุก feed ล่มแล้ว fallback ทำให้ได้ medium
     ตาม RISK_METHOD.md หัวข้อ 6 ส่วนตำบลที่ไม่มีสถานีน้ำทะเลขาด 2 ตัวเสมอจึงยังเตือนได้ตามปกติ) high ขึ้นกับ `URGENT_REQUIRES_APPROVAL` อย่างเดียว
   - คะแนนจากข้อมูลจำลองผ่านกฎเดียวกันทุกข้อ (การซ้อมจึงทดสอบเส้นทางจริง) ป้าย "ข้อมูลจำลอง" ไปอยู่ในข้อความ push แทน
2. **ใช้นโยบายกับฐานข้อมูล** (`services/alerts/raising.py`) worker เรียกหลังบันทึกคะแนนของแต่ละตำบล อ่านการเตือนที่มีผลและที่สร้างใน cooldown
   (`SELECT ... FOR UPDATE` กันชนกับการอนุมัติที่เกิดพร้อมกัน) แล้วเขียนผล `created_at` และ `sent_at` เป็นเวลาของรอบ
   `message_th` เก็บข้อความที่เติมแล้ว**ไม่มี**ป้ายข้อมูลจำลอง (หน้าเว็บแสดง `SimulatedBadge` เอง) policy ทำใน transaction แยกจากคะแนน
   ถ้า policy ล้ม คะแนนยังอยู่ และ cycle นับใน `alert_failures`
3. **ส่งซ้ำ (`delivery_due`):** การเตือน high ที่ `sent` ถูกส่งซ้ำไปที่แต่ละ subscription ที่ยังไม่รับทราบทุก `ACK_RESEND_MINUTES`
   รวมแล้วไม่เกิน 1 + `MAX_RESENDS` ครั้งต่อ subscription **ครั้งที่ล้มเหลวนับรวมด้วย** (ครั้งที่ล้มถูกลองใหม่ในรอบถัดไปทันที ทั้ง medium และ high)
   จึงไม่มีทางส่งไม่รู้จบแม้ push service ปฏิเสธตลอด medium ไม่ส่งซ้ำและไม่ต้องรับทราบ การรับทราบ (ก่อนหรือหลัง push แรก) หยุดทุกการส่งไปที่เครื่องนั้น
4. **ตาราง `alert_delivery`** (migration `0003`): หนึ่งแถวต่อ (alert, subscription) ที่เคยลองส่ง `attempts` (ทุกครั้งที่ลอง),
   `last_sent_at` (เวลาที่ลองล่าสุด), `last_status` (`sent` push service รับแล้ว / `failed` / `gone` ได้ 404 หรือ 410)
   `subscription_id` เป็น `NULL` เมื่อ subscription ถูกลบ แถวยังอยู่เพื่อสถิติ (เหมือน `alert_ack`) การรับทราบใช้ตาราง `alert_ack` เดิม
5. **dispatcher** (`services/alerts/dispatcher.py`): ทุกการเตือน `sent` (high ก่อน) ส่งไปที่ทุก subscription ที่ `area_ids` มีตำบลนั้น (GIN index)
   ถ้า `delivery_due` บอกว่าถึงเวลา commit หลัง push แต่ละครั้ง (เครื่องล่มกลางทางจะไม่ส่งซ้ำสิ่งที่ส่งไปแล้ว)
   - high: `Urgency: high` และ `require_interaction` ใน payload, medium: `Urgency: normal` ทุก push มี `TTL` (`PUSH_TTL_SECONDS`
     **ASSUMPTION** 1 ชั่วโมง) และ `Topic: alert-<id>` payload เป็น JSON ไม่เกิน 3500 ไบต์ (รูปแบบอยู่ใน docs/API.md หัวข้อ "Push payload")
   - 404/410 → ลบ subscription, ความล้มเหลวอื่น → บันทึก `failed` แล้วลองใหม่รอบหน้า, sender ที่ throw ไม่ทำให้ push อื่นหยุด
   - สำเร็จ → อัปเดต `push_subscription.last_success_at`
   - log ระบุแค่ host ของ push service และ id ของ subscription ไม่ log endpoint (endpoint เป็น URL ลับที่ใช้ส่งถึงเครื่องนั้นได้)
6. **pywebpush อยู่หลัง interface** (`services/alerts/webpush.py`: `PushSender.send(target, payload, urgency, ttl, topic) -> PushResult`)
   `WebPushSender` เรียก `pywebpush.webpush` แบบ sync (timeout 10 วินาที, `aes128gcm`) และสร้าง VAPID claims ใหม่ทุกครั้ง
   (pywebpush เขียน `aud` ของ push service ลงใน dict ที่รับมา ถ้าใช้ dict เดียวกัน push ไป service อื่นจะถูกปฏิเสธ) test ใช้ sender ปลอมเสมอ
   ส่วน test ของ `WebPushSender` แทนเฉพาะ HTTP POST จึงทดสอบการเข้ารหัสและลายเซ็น VAPID จริงโดยไม่ออกเน็ต
7. **VAPID:** `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` (base64url แบบ raw ที่ browser ใช้) สร้างด้วย `python -m app.scripts.generate_vapid`
   ซึ่งพิมพ์บรรทัดสำหรับ `.env` เท่านั้น ไม่เขียนไฟล์ ถ้าไม่ตั้งทั้งคู่ push ปิด: worker ยังสร้างการเตือน และ dispatch log คำเตือนว่ามีการเตือนที่ไม่ได้ส่ง
   ถ้าตั้งไม่ครบ กุญแจผิดรูป กุญแจสองตัวไม่เข้าคู่กัน หรือ `VAPID_SUBJECT` ไม่ใช่ `mailto:`/`https://` ก็ถือว่า push ปิดและ log สาเหตุ
   (API และ worker ไม่ล่มเพราะเรื่องนี้) `VAPID_SUBJECT` ค่าเริ่มต้นเป็น placeholder (`mailto:alerts@example.invalid`) worker เตือนให้เปลี่ยน
8. **กัน SSRF:** ใครก็ subscribe ได้ และ dispatcher จะ POST ไปที่ endpoint ที่เก็บไว้ จึงรับเฉพาะ `https://` ที่ host อยู่ใน `PUSH_ENDPOINT_HOSTS`
   (ค่าเริ่มต้น FCM, Mozilla, Apple, Windows; `*.x.com` = subdomain ใด ๆ แต่ไม่รวม `x.com` เอง) รูปแบบ URL เข้มงวด
   (ไม่มี user info, fragment, IP ในวงเล็บ, backslash หรือช่องว่าง, port ต้องเป็น 443) เพื่อไม่ให้ parser ต่างตัวตีความ host ต่างกัน
   dispatcher ตรวจซ้ำก่อนส่งทุกครั้ง (ถ้าภายหลังตัด host ออกจากรายการ subscription เดิมจะไม่ถูกติดต่อ)
   กุญแจ `p256dh` ต้องเป็นจุดบนเส้นโค้ง P-256 และ `auth` 16 ไบต์
9. **ข้อความ** มาจาก `backend/data/seed/action_templates_th.yaml` เท่านั้น (`services/alerts/templates_th.py`) ตอนนี้เป็น**ร่าง**
   (`review_status: draft`, **ASSUMPTION** ต้องให้ผู้เชี่ยวชาญตรวจก่อนนำร่อง) โค้ดเติมได้แค่ `{area_name}`, `{time}` (HH:MM เวลากรุงเทพ), `{score}`
   ไฟล์ที่ขอ placeholder อื่น format spec หรือ key ซ้ำถูกปฏิเสธตอนโหลด worker ไม่ยอมเริ่มถ้าไฟล์เสีย มี template ต่อ tier ต่อ user type
   (ตอนนี้มีแค่ `general`) ข้อความไม่สั่งอพยพ (กฎเหล็กข้อ 4) แต่ให้ปฏิบัติตามประกาศทางการ ยังไม่ใส่เบอร์โทรจนกว่าจะตรวจสอบแล้ว
   ป้าย "ข้อมูลจำลอง" (`simulated_prefix` ในไฟล์เดียวกัน) นำหน้าทั้งหัวข้อและข้อความของ push เมื่อคะแนนเป็นข้อมูลจำลอง (กฎเหล็กข้อ 2)
10. **worker มีสองงาน:** รอบคำนวณเดิมทุก `INGEST_INTERVAL_MINUTES` (ตามด้วย policy ของแต่ละตำบล) และ dispatch ทุก 1 นาที
    (`max_instances=1`, `coalesce`, `misfire_grace_time=None` เหมือนงานแรก) การอนุมัติและการส่งซ้ำจึงไม่ต้องรอรอบ 15 นาที
    ทั้งสองงานตรวจ migration ก่อน `--once` รันหนึ่งรอบแล้ว dispatch หนึ่งครั้ง
11. **endpoint ไม่ต้องล็อกอิน** (`/api/v1/push/*`, `POST /api/v1/alerts/{id}/ack`) subscription เก็บแค่ endpoint กุญแจ และรหัสตำบล
    การรับทราบบันทึกเมื่อ endpoint ตรงกับ subscription เท่านั้น ไม่เช่นนั้นตอบ `recorded: false` ให้หน้าเว็บจำไว้ในเครื่อง
    `/alerts/active` เพิ่ม `actions_th` (รายการเตรียมตัวจาก template) เพื่อไม่ให้ข้อความที่ต้องตรวจโดยผู้เชี่ยวชาญซ้ำอยู่สองที่
12. **อนุมัติก่อนมีหน้า admin:** `python -m app.scripts.alerts list | approve ID | cancel ID | dispatch` ใช้ฟังก์ชันใน
    `services/alerts/review.py` ซึ่งหน้า admin ใน Phase 8 จะเรียกซ้ำ การอนุมัติจาก CLI มี `approved_by = NULL`

## ผลที่ตามมา

- เพิ่ม dependency `pywebpush>=2.5,<3` (lead อนุมัติ) ซึ่งดึง `requests`, `aiohttp`, `cryptography`, `http-ece`, `py-vapid` มาด้วย
  pywebpush และ py-vapid ไม่มี type hints จึงตั้ง mypy ให้ข้าม `pywebpush.*` และ `py_vapid.*`
- **cooldown ตัดการเตือนซ้ำแม้คะแนนขึ้นอีก:** ถ้า high หมดอายุ (คะแนน ≤ 65) แล้วกลับขึ้น ≥ 70 ภายใน `ALERT_COOLDOWN_MINUTES` ของการเตือน high ก่อนหน้า
  จะไม่มีการเตือนใหม่ (แผนที่และหน้าตำบลยังแสดง high และ worker log ว่าถูก cooldown กันไว้) เช่นเดียวกับ high ที่ผู้ดูแลยกเลิก
  ต้องให้ผู้เชี่ยวชาญยืนยันว่ายอมรับได้ หรือเปลี่ยนเป็น "การขึ้น tier ไม่ติด cooldown" ซึ่งต้องนิยามใหม่ว่าอะไรคือการขึ้น
- เมื่อ `URGENT_REQUIRES_APPROVAL=false` การเตือน high ถูกส่งทันทีแม้ข้อมูลเบื้องหลังจะล่าช้าหรือขาด (ตามที่ lead กำหนด)
- การส่งซ้ำนับครั้งที่ล้มเหลวด้วย ถ้า push แรกล้มแล้วรอบถัดไปสำเร็จ เครื่องนั้นจะได้รับการส่งซ้ำน้อยลงหนึ่งครั้ง
- ใครที่รู้ endpoint ของเครื่องหนึ่งก็กดรับทราบแทนเครื่องนั้นได้ (endpoint เป็นความลับที่อยู่ใน browser ของเครื่องนั้นเท่านั้น)
- ยังไม่มี rate limit ที่ subscribe, test และ ack (Phase 9) และ dispatcher ส่งทีละ push แบบ sync ในเธรดเดียว (ไม่เกิน 10 วินาทีต่อ push)
  ต้องทำ load test กับจำนวนผู้ใช้ของตำบลนำร่องใน Phase 9 (BUILD_PLAN)
- `alert_delivery` โตตามจำนวนการเตือน × subscription ต้องมีนโยบายลบข้อมูลเก่าพร้อมตารางอื่นใน Phase 9
- dispatch ควรรันที่เดียว (worker) ถ้าสั่ง `alerts dispatch` พร้อมกับที่ worker กำลังส่ง เครื่องหนึ่งอาจได้ push ซ้ำหนึ่งครั้ง
  (tag เดียวกันจึงแทนอันเดิม) จำนวนครั้งยังนับถูกเพราะบันทึกด้วย upsert ที่บวก `attempts` ในฐานข้อมูล
- เปลี่ยน VAPID keys เมื่อไร ทุก subscription ใช้ไม่ได้ (push service ตอบ 403 ซึ่งนับเป็น `failed`) ผู้ใช้ต้องเปิดแอปเพื่อ subscribe ใหม่
- การทดสอบกับมือถือจริงต้องใช้ HTTPS (เช่น tunnel ชั่วคราวไปที่ dev server) และ iPhone ต้องติดตั้งเป็นแอปบนหน้าจอโฮมก่อน (iOS 16.4 ขึ้นไป)
  ขั้นตอนอยู่ใน README

## ฝั่ง PWA (frontend)

สัญญาระหว่าง backend กับ service worker คือ payload ใน docs/API.md หัวข้อ "Push payload"

### การตัดสินใจ

1. **manifest และไอคอน:** `public/manifest.json` แบบ static (lead กำหนด) ชื่อ `display: standalone`, `start_url`/`scope` = `/`,
   ไอคอน 192/512 (`any`) และ maskable 192/512 (รูปอยู่ในวงกลม safe zone 80%) ส่วน iPhone ใช้ `apple-touch-icon` 180 px และ
   `appleWebApp` ใน metadata ของ layout ไอคอนเป็น PNG ที่ commit ไว้ วาดด้วย `frontend/scripts/generate-icons.mjs`
   (Node ล้วน: `zlib` ทำ deflate และ CRC ไม่มี dependency ใหม่) และ `badge-96.png` สีขาวโปร่งใสสำหรับแถบสถานะ Android
   ชื่อแอปภาษาไทยใน manifest ซ้ำกับ `app.title`/`app.shortName`/`app.description` ใน `messages/th.json`
   (manifest เป็น JSON นำเข้าข้อความไม่ได้) `lib/service-worker.test.ts` fail ถ้าไม่ตรงกัน
2. **service worker (`public/sw.js`):**
   - **ไม่มี fetch handler** ทุก request ไปที่ network เสมอ หน้าเตือนจึงไม่มีทางแสดงคะแนนเก่าจาก cache และ `/ping`
     (ADR 006) ถึง server จริงเสมอ ไม่ทำ offline cache ใน MVP
   - `push` → `showNotification` ตาม payload: `tag` = `alert-<id>` (การส่งซ้ำแทนอันเดิม), `renotify` ตาม payload,
     `requireInteraction` สำหรับ high, รูปแบบการสั่น high/medium (ซ้ำกับ `lib/sound.ts` test ตรวจว่าตรงกัน)
     push ที่ไม่ใช่ JSON ยังแสดง notification ภาษาไทยสำรอง (`sw.fallbackTitle/fallbackBody` ซ้ำกับ th.json test ตรวจเช่นกัน)
     เพราะ browser บังคับให้ทุก push มี notification แล้ว `postMessage` ไปทุกหน้าที่เปิดอยู่ แบนเนอร์จึงขึ้นทันทีไม่ต้องรอรอบ 30 วินาที
   - `notificationclick` → ถ้ามีหน้าต่างของแอปอยู่ focus แล้วส่ง `navigate` ให้หน้านั้นเปลี่ยนหน้าเอง (`router.push` ใน `PwaSetup`)
     ไม่เช่นนั้น `openWindow` ลิงก์ต้องเป็น path ในแอป (`/...` ไม่ใช่ `//host` หรือ URL อื่น) มิฉะนั้นใช้ `/alerts`
   - `skipWaiting` + `clients.claim` และเสิร์ฟด้วย `Cache-Control: no-cache` (`next.config.ts` `headers()`) ลงทะเบียนด้วย
     `updateViaCache: "none"` มือถือจึงได้ worker ใหม่ในการเปิดครั้งถัดไป
   - ไม่จัดการ `pushsubscriptionchange` (worker ไม่รู้ว่าเครื่องติดตามตำบลไหน) แทนด้วย **ส่ง subscription ซ้ำทุกครั้งที่เปิดแอป**
     (`PwaSetup` → `POST /push/subscribe` แบบ upsert พร้อมตำบลที่จำไว้) ซ่อมทั้ง endpoint ที่ browser เปลี่ยนเองและ subscription ที่ server ลบไปแล้ว
3. **onboarding (`/onboarding`)** แสดงทั้ง 3 ขั้นพร้อมกันพร้อมสถานะ "เสร็จแล้ว" (ไม่ใช่ wizard ที่ต้องกดถัดไป) รายชื่อตำบลมาจาก server
   ขั้นตอนขึ้นกับเครื่อง จึง render ใน browser เท่านั้น (`use(browser())` ของ React 19.3 ตามคู่มือของ Next 16.5)
   - **แยกเครื่องจาก user agent** (`lib/pwa.ts`, unit test): iPhone/iPad (iPadOS ที่บอกว่าเป็น Mac แยกด้วยจอสัมผัส), Android, อื่น ๆ
     เวอร์ชัน iOS อ่านจาก `Version/x.y` ของ Safari ก่อน เพราะตั้งแต่ iOS 26 ค่า `OS x_y` ถูกตรึงไว้ iOS ต่ำกว่า 16.4 บอกให้อัปเดต
     iOS ที่ไม่ได้เปิดจากหน้าจอโฮม (`navigator.standalone` / `display-mode: standalone`) บอกวิธี แชร์ → เพิ่มไปยังหน้าจอโฮม
     และขั้นที่ 2 ปิดไว้ เปิดในแอปอื่น (LINE, Facebook, Chrome บน iOS) บอกให้เปิดใน Safari
   - Android/Chrome: เก็บ `beforeinstallprompt` ไว้ตั้งแต่ layout (event มาก่อนเปิดหน้า onboarding) แล้วแสดงปุ่ม "ติดตั้งแอป"
     ถ้าไม่มี event บอกวิธีผ่านเมนู ⋮
   - **เปิดการแจ้งเตือน:** กดแล้วขออนุญาตเป็นอย่างแรก (iOS ปฏิเสธการขออนุญาตที่ไม่ได้ตามหลังการแตะทันที) โหลด VAPID key ไว้ตั้งแต่เปิดหน้า
     ถ้า subscription เดิมสร้างด้วย VAPID key อื่น (เปลี่ยน keys) ยกเลิกแล้วสร้างใหม่ ทุกผลลัพธ์ (ไม่อนุญาต, ปิดหน้าต่าง, server ปิด push 503,
     เน็ตหลุด) เป็นข้อความภาษาไทย ตำบลที่เลือกจำไว้ใน `localStorage` (ไม่มีข้อมูลส่วนบุคคล)
   - **ทดสอบ:** `POST /push/test` ตาม endpoint ของเครื่องนี้ แปลง 404/410/502/503 เป็นข้อความ (410 → ยกเลิกในเครื่องด้วย แล้วให้เปิดใหม่)
     เมื่อ worker ได้รับ push ทดสอบหน้าแสดง "ได้รับแล้ว" และมีปุ่มทดสอบไซเรนและการสั่น 3 วินาที (ซึ่งปลดล็อกเสียงไปด้วย)
4. **`PushStatus` ที่หัวทุกหน้า:** เปิดอยู่ / ยังไม่เปิด / ถูกปิดกั้น / ไม่รองรับ / iPhone: ติดตั้งแอปก่อน / ต้องใช้ iOS 16.4 ขึ้นไป
   มีไอคอนและคำเสมอ เป็นลิงก์ไป `/onboarding` server render เป็นลิงก์กลาง ๆ แล้วอัปเดตใน browser (`useSyncExternalStore`)
5. **การเตือนในแอป (`AlertBanner` ใน layout):** ข้อมูลจาก `GET /alerts/active` ทุก 30 วินาทีขณะเปิดอยู่ ทันทีที่แท็บกลับมาให้เห็นหรือกลับมาออนไลน์
   และทันทีที่ service worker ได้รับ push `lib/alerts.ts` เก็บรายการ การรับทราบ และการซ่อนไว้ที่เดียวให้แบนเนอร์และหน้า `/alerts` ใช้ร่วมกัน
   - **เตือนด่วน:** `<dialog>` แบบ modal เต็มจอสีแดง อยู่บน top layer เหนือทุกอย่าง (รวมแผนที่) หน้าข้างหลังกดไม่ได้ ปุ่ม Escape ปิดไม่ได้
     (ต้องรับทราบ) focus ไปที่หัวข้อ ไม่ใช่ปุ่มรับทราบ (กันการกดพลาด) แสดงทีละรายการ ใหม่สุดก่อน พร้อมป้ายข้อมูลจำลอง/ล่าช้าและเวลาอัปเดต
   - **ไซเรน (`lib/sound.ts`):** Web Audio ไม่มีไฟล์เสียง sawtooth 600–1300 Hz กวาดขึ้นลงด้วย triangle 0.5 Hz ความดัง 0.22 fade 50 ms
     browser เล่นเสียงได้เฉพาะหลังผู้ใช้แตะหน้าเว็บ ถ้า `resume()` ไม่สำเร็จใน 400 ms ถือว่าถูกบล็อกและแสดงปุ่มใหญ่ "เปิดเสียงเตือน"
     ปิดเสียงได้โดยไม่ต้องรับทราบ (เฉพาะการเตือนนั้น) บน Safari ตั้ง `navigator.audioSession.type = "playback"` ถ้ามี
     เพื่อให้ดังแม้เปิดโหมดเงียบ (best effort)
   - **การสั่น:** `navigator.vibrate` เมื่อการเตือนด่วนขึ้นและเมื่อกด "เปิดเสียงเตือน" Chrome ไม่สั่นถ้าผู้ใช้ยังไม่เคยแตะหน้าเว็บ Safari ไม่มี API นี้
   - **เตือนล่วงหน้า:** การ์ดสีเหลืองใต้หัวหน้า พร้อมรายการเตรียมตัว (`actions_th`) ไม่บังหน้า ไม่มีเสียง กด "ซ่อน" ได้ (จำในเครื่อง)
     ไม่แสดงการ์ด medium ของตำบลที่มีการเตือนด่วนอยู่
   - **หน้า `/alerts`** เป็นที่จัดการการเตือน: แสดงทุกการเตือน (ด่วนก่อน) แต่ละรายการมีปุ่มรับทราบของตัวเอง แบนเนอร์จึงไม่บังหน้านี้
     แต่แสดงแถบแดงพร้อมปุ่มเสียงแทนจนกว่าจะรับทราบครบ (ถ้าให้หน้าจอแดงบังหน้านี้ด้วย ปุ่มรับทราบในรายการจะกดไม่ได้เลย)
     การแตะ notification เปิดหน้านี้ที่ `?alert=<id>` แล้วเลื่อนไปที่การเตือนนั้น
   - **ตำบลที่ติดตาม:** เครื่องที่เลือกตำบลใน onboarding เห็นหน้าจอแดง/การ์ดเฉพาะของตำบลนั้น (ตรงกับ push ที่ได้) เครื่องที่ยังไม่เลือกเห็นทุกตำบล
     หน้า `/alerts` และแผนที่แสดงทุกตำบลเสมอ (กันไม่ให้ไซเรนของอีกตำบลดังที่เครื่องที่ไม่ได้อยู่ที่นั่น ซึ่งจะถูกมองว่าเตือนผิด)
   - **การรับทราบ:** มีผลบนเครื่องทันที (หน้าจอแดงและไซเรนหยุด) แล้วส่ง `POST /alerts/{id}/ack` พร้อม endpoint ของ push ถ้ามี
     ถ้าส่งไม่สำเร็จ (เน็ตหลุด) เก็บไว้ว่า "ยังไม่ถึง server" แล้วส่งใหม่ทุกครั้งที่ดึงรายการ 404 ถือว่าการเตือนจบแล้ว
     การรับทราบและการซ่อนถูกลืมเมื่อการเตือนนั้นไม่อยู่ในรายการแล้ว (รหัสการเตือนที่จบไม่กลับมาอีก) จำไม่เกิน 100 รายการ
6. **Client Components** เพิ่มเฉพาะส่วน push และเสียงตาม CLAUDE.md หัวข้อ 10: `PwaSetup`, `PushStatus`, `AlertBanner`, `Onboarding`
   และ `AlertList` (รายการใน `/alerts` เป็น client เพราะสถานะรับทราบอยู่ในเครื่องและต้องตรงกับแบนเนอร์) หน้า `/alerts` และ `/onboarding`
   เป็น Server Component ที่ห่อส่วนเหล่านี้ Client Components เรียก API ผ่าน `lib/browser-api.ts` (`/api/v1` บน origin เดียวกัน timeout 10 วินาที)
7. **ทดสอบกับมือถือจริงผ่าน HTTPS tunnel:** Next.js 16 บล็อก request ของ dev server จาก host อื่นนอกจาก localhost
   จึงเพิ่ม `FRONTEND_ALLOWED_DEV_ORIGINS` (ว่างโดยค่าเริ่มต้น) ส่งต่อเป็น `allowedDevOrigins` ขั้นตอนอยู่ใน README
8. **test:** ส่วนที่ตัดสินใจเป็นฟังก์ชันล้วนพร้อม unit test (`lib/pwa.ts`, `lib/push.ts`, `lib/sound.ts`, `lib/alerts.ts`)
   `sw.js` รันใน scope ปลอมด้วย `node:vm` e2e (Playwright) แทนเฉพาะสิ่งที่ Chromium แบบ headless ทำไม่ได้ (push service, สิทธิ์แจ้งเตือน,
   ลำโพงตามนโยบาย autoplay, มอเตอร์สั่น) ส่วน service worker, Next.js และ rewrite เป็นของจริง การรับ push บนมือถือจริงต้องทดสอบด้วยมือ

### ผลที่ตามมา (frontend)

- ไซเรนดังเฉพาะตอนเปิดแอป ถ้าปิดแอปอยู่ เสียงและการสั่นของ notification เป็นไปตามการตั้งค่าของเครื่อง (โหมดห้ามรบกวนปิดได้)
- iPhone ไม่สั่นจากเว็บ และถ้า Safari ไม่มี Audio Session API สวิตช์เงียบอาจปิดเสียงไซเรน
- ล้างข้อมูลเว็บไซต์ในเครื่อง = ลืมการรับทราบ หน้าจอแดงของการเตือนที่ยังมีผลจะกลับมา (ผิดในทางปลอดภัย) และลืมตำบลที่ติดตาม (กลับไปเห็นทุกตำบล)
- ถ้า browser เปลี่ยน subscription เองขณะที่ไม่ได้เปิดแอป เครื่องนั้นไม่ได้ push จนกว่าจะเปิดแอปอีกครั้ง (server ลบ endpoint เดิมเมื่อได้ 404/410)
  ถ้าเกิดบ่อยในการนำร่อง ให้จัดการ `pushsubscriptionchange` ใน worker โดยเก็บตำบลไว้ใน IndexedDB (Phase 9)
- เครื่องที่ติดตามตำบลหนึ่งจะไม่เห็นหน้าจอแดงของอีกตำบล (ยังเห็นบนแผนที่และ `/alerts`) ต้องให้ผู้เชี่ยวชาญ/เจ้าของยืนยันว่าเหมาะสม
- ข้อความ fallback และรูปแบบการสั่นซ้ำอยู่ใน `sw.js` (test กันไม่ให้ต่างกัน) แก้ใน th.json แล้วต้องแก้ใน sw.js ด้วย

### ทางเลือกที่ไม่เลือก (frontend)

- **`app/manifest.ts`** (นำชื่อจาก th.json ได้โดยตรง): lead กำหนด `public/manifest.json` ใช้ test ตรวจว่าตรงกันแทน
- **ไฟล์เสียงไซเรน** (`public/sounds/siren.mp3` ใน CLAUDE.md หัวข้อ 4): lead กำหนดให้สังเคราะห์ ไม่มีไฟล์ที่ต้องหาสิทธิ์ใช้งานและไม่ต้องโหลด
- **ปุ่ม "รับทราบ" ใน notification (Android):** worker จะต้องเก็บการรับทราบให้หน้าเว็บรู้ด้วย ไม่เช่นนั้นเปิดแอปแล้วหน้าจอแดงกลับมา ไว้พิจารณาภายหลัง
- **offline cache (เช่น Serwist):** เสี่ยงแสดงคะแนนเก่าเป็นของใหม่ และ ADR 006 ต้องการให้ `/ping` ถึง server เสมอ
- **หน้าจอแดงบัง `/alerts` ด้วย:** ปุ่มรับทราบในรายการจะกดไม่ได้ จึงใช้แถบแดงพร้อมปุ่มเสียงแทนเฉพาะหน้านี้

## ทางเลือกที่ไม่เลือก

- **เก็บ tier ปัจจุบันของตำบลไว้ในตารางใหม่:** ไม่จำเป็น การเตือนที่มีผลบอกได้อยู่แล้ว และจะมีสองที่ที่ต้องตรงกัน
- **ส่ง push จากรอบคำนวณ:** การอนุมัติและการส่งซ้ำต้องรอรอบ 15 นาที และ push service ที่ช้าจะทำให้รอบคำนวณช้าด้วย
- **คิวงาน (Celery, RQ) หรือ `webpush_async` (aiohttp):** เร็วกว่าเมื่อผู้ใช้มาก แต่เพิ่มบริการหรือความซับซ้อน ยังไม่คุ้มสำหรับตำบลนำร่อง 1–2 แห่ง
- **นับเฉพาะการส่งที่สำเร็จเป็นการส่งซ้ำ:** ต้องเพิ่มคอลัมน์และยังต้องมีเพดานแยกสำหรับครั้งที่ล้ม จึงใช้เพดานรวมเพดานเดียว
- **ตรวจ host ด้วย `urllib.parse` อย่างเดียว:** parser ของ `requests` อาจตีความ URL แปลก ๆ ต่างออกไป จึงบังคับรูปแบบด้วย regex ที่เข้มงวดก่อน
- **ปฏิเสธการรับทราบที่ไม่มี subscription:** เครื่องที่ไม่ได้เปิดแจ้งเตือนก็ยังเห็นแบนเนอร์ในแอป จึงตอบ `recorded: false` ให้จำในเครื่องแทน
