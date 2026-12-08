# sensors/

พื้นที่สำหรับเฟสอนาคต: firmware ของเซนเซอร์ ESP32 ตอนนี้ยังไม่มีโค้ด

เมื่อเพิ่มเซนเซอร์ มันจะเข้าระบบในฐานะ ingestion adapter อีกตัวหนึ่งที่เขียนลงตาราง `observation`
(`source='sensor:<device_id>'`) โดยไม่ต้องแก้ Risk Engine (ดู `CLAUDE.md` หัวข้อ 5)
