# ADR 001: image ของ PostgreSQL ที่มีทั้ง PostGIS และ pgvector

- สถานะ: ใช้อยู่
- วันที่: 2026-12-08

## บริบท

ระบบต้องใช้ PostgreSQL 16 ที่มีทั้ง PostGIS (ขอบเขตตำบล) และ pgvector (RAG ของแชทบอท) ในฐานข้อมูลเดียวกัน
image ทางการ `postgres:16` ไม่มี extension ทั้งสองตัว และสภาพแวดล้อมพัฒนาต้องใช้ได้ทั้งบน Mac (arm64) และ Linux (amd64)

## ทางเลือกที่พิจารณา

1. **`postgres:16-trixie` ทางการ + แพ็กเกจจาก apt repository ของ PostgreSQL (PGDG)**
   ติดตั้ง `postgresql-16-postgis-3` และ `postgresql-16-pgvector` เพิ่ม โดย image ทางการตั้งค่า repository นี้ไว้ให้แล้ว
2. **`postgis/postgis:16-3.x` + แพ็กเกจ pgvector**
   ณ วันที่ตัดสินใจ image นี้มีเฉพาะ `linux/amd64` บน Mac ต้องรันผ่าน emulation
3. **image สำเร็จรูปที่มีทั้งสองตัว** (เช่น `timescale/timescaledb-ha`)
   มีขนาดใหญ่ มี extension อื่นติดมา และผูกกับผู้ดูแลรายเดียว

## การตัดสินใจ

เลือกทางที่ 1 Dockerfile เขียนแบบ inline ไว้ใน `docker-compose.yml` (`services.db.build.dockerfile_inline`)
และสร้าง extension ตอนฐานข้อมูลถูกสร้างครั้งแรก ด้วยไฟล์ SQL ใน `/docker-entrypoint-initdb.d/`

เหตุผล:

- พึ่งเฉพาะ image ทางการของ Docker กับ repository ของโครงการ PostgreSQL เอง
- แพ็กเกจทั้งสองมีทั้ง arm64 และ amd64 (ตรวจเมื่อ 2026-12-08: PostGIS 3.7.0, pgvector 0.8.7)
- ระบุ `-trixie` เพื่อไม่ให้ฐาน Debian เปลี่ยนเองใต้ volume ข้อมูลที่มีอยู่
- ไม่ต้องเพิ่มโฟลเดอร์นอกโครงสร้างใน `CLAUDE.md` หัวข้อ 4

## ผลที่ตามมา

- เวอร์ชันของ extension ขึ้นกับสิ่งที่ PGDG มีในวันที่ build เครื่องที่ build ต่างวันกันอาจได้เวอร์ชันย่อยต่างกัน
  ถ้าต้องการให้ตรงกันทุกเครื่อง ให้ตรึงเวอร์ชันของแพ็กเกจใน Dockerfile
- สคริปต์สร้าง extension รันเฉพาะตอน volume `pgdata` ยังว่าง ถ้าการเริ่มครั้งแรกล้มเหลวกลางทาง
  ต้องลบ volume ด้วย `docker compose down -v` แล้วเริ่มใหม่ (ข้อมูลในฐานข้อมูลจะหายทั้งหมด)
- migration ใน Phase 1 ยังควรมี `CREATE EXTENSION IF NOT EXISTS` ของตัวเอง เพื่อให้ใช้กับฐานข้อมูลที่ไม่ได้สร้างจาก image นี้ได้
  (เช่น ฐานข้อมูลสำหรับ test หรือ production)
- Dockerfile แบบ inline ห้ามมีเครื่องหมายดอลลาร์ เพราะ Compose จะตีความเป็นตัวแปร
- ยังไม่ได้ทดสอบ build บน Linux amd64
