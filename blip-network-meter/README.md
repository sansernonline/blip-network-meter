<img src="assets/blip-wordmark.png" width="320" alt="Blip">

แอปวัดความเร็วเน็ตบนถาดระบบของ Windows — แสดง ↓/↑ เรียลไทม์บนไอคอน
เก็บประวัติลง SQLite แล้วสรุปยอดใช้งาน 1 / 7 / 30 / 365 วัน

ออกแบบโดยยึดงบพลังงานเป็นข้อกำหนดหลัก เพราะเป็นโปรแกรมที่เปิดค้างไว้ทั้งวัน

## ติดตั้ง

ทุกคำสั่งในไฟล์นี้รันจากโฟลเดอร์ `blip-network-meter/` (ไม่ใช่รากโปรเจกต์)
สร้าง venv ของโปรเจกต์ก่อน อย่าลงแพ็กเกจทับ Python ของเครื่อง (`.gitignore` กัน `.venv/` ไว้แล้ว)

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

PowerShell ใช้ `.venv\Scripts\Activate.ps1` แทน และต้อง `activate` ใหม่ทุกครั้งที่เปิดหน้าต่างใหม่

## รัน

```bat
pythonw blip.py                REM ไม่มีหน้าต่างคอนโซล (python blip.py ถ้าอยากเห็น log)
python blip.py --report        REM สรุปยอด 1/7/30/365 วัน แล้วออก
python blip.py --headless 30   REM พิมพ์ความเร็วสด 30 วินาที ไม่เปิด UI
```

ไม่อยาก activate ทุกครั้งก็เรียกตรง ๆ ได้ `.venv\Scripts\pythonw.exe blip.py`

## ทดสอบ

```bat
pip install -r requirements-dev.txt
pytest
```

121 เทส ครอบ Store, ตัวจัดรูปแบบตัวเลข, ตรรกะของ Meter, บิตแมปไอคอน, Dashboard,
ตัว consumer ETW, การเริ่มอัตโนมัติตอนเปิดเครื่อง และ end-to-end
รันบน Linux ต้องมี X server (`xvfb-run pytest`) เพราะเทส Dashboard สร้าง Tk root จริง

## build เป็น .exe

```bat
pip install pyinstaller
build_exe.bat
```

build จากใน venv เสมอ ไม่งั้น PyInstaller เก็บแพ็กเกจที่ไม่เกี่ยวติดไปด้วยจนไฟล์บวม
ได้ `dist\Blip-v{เวอร์ชัน}\Blip.exe` ไฟล์เดียว (เวอร์ชันดึงมาจาก `blip.APP_VERSION`
อัตโนมัติ ไม่ต้องพิมพ์ซ้ำสองที่ — จะดูเวอร์ชันปัจจุบันก็รัน `blip.py --version` หรือ
`Blip.exe --version` ได้) ฝังไอคอนจาก `assets\blip.ico` แล้ว ไม่มีตัวติดตั้ง
ก๊อปไปวางที่ไหนก็เปิดได้เลย — โฟลเดอร์ `assets\` ถูกฝังเข้าไปในตัว .exe ด้วย ไม่ต้อง
แจกไฟล์แยก ส่วนไฟล์ข้อมูล (`usage.db`, `config.json`, `blip.log`) จะไปโผล่ข้าง ๆ ตัว
`.exe` เสมอ ไม่มีโฟลเดอร์ย่อย

ถ้า build แล้วเจอ `PermissionError: Access is denied` ที่ `Blip.exe` เดิม ให้ปิด Blip
ที่กำลังรันอยู่ก่อน (คลิกขวาที่ไอคอนถาดระบบ → Quit เช็ค Task Manager ด้วยว่าไม่มี
`Blip.exe`/`python.exe` ค้าง) แล้ว build ใหม่

ให้เปิดเองตอน login: คลิกขวาที่ไอคอนบนถาดระบบ แล้วติ๊ก **Start with Windows**
(ดูหัวข้อ [เริ่มอัตโนมัติตอนเปิดเครื่อง](#เริ่มอัตโนมัติตอนเปิดเครื่อง) ด้านล่าง) — ไม่ต้องสร้าง
shortcut ใน `shell:startup` เองอีกต่อไป

## ทำไมถึงเบา

| กลไก | ทำอะไร |
|---|---|
| thread เดียว | ทั้งแอปมี background thread เดียว tray รับค่าผ่าน callback |
| Adaptive polling | เน็ตเงียบ 5 วิ · มีทราฟฟิก 2 วิ · เปิดหน้าต่าง 1 วิ |
| วาดเท่าที่จำเป็น | เรนเดอร์ไอคอนใหม่เฉพาะตอนตัวเลขเปลี่ยน |
| ปิดหน้าต่าง = ไม่มี timer | loop วาดกราฟหยุดทันทีที่ซ่อนหน้าต่าง |
| เขียนดิสก์นาทีละครั้ง | สะสมใน RAM แล้ว flush ครั้งเดียว (WAL + synchronous NORMAL) |
| ตารางเดียว | 1 แถวต่อชั่วโมง ปีละ 8,760 แถว ไม่ต้องมี rollup หรือ prune |

เป้าหมายคือคอลัมน์ Power usage ใน Task Manager อ่านว่า **Very low** ตลอด
และระบบข้าม sample ที่ค่าติดลบ (การ์ดเน็ต reset) หรือห่างเกิน 60 วินาที (sleep/resume)

ข้อยกเว้นเดียวคือ `process_monitor` ดูหัวข้อถัดไป เปิดแล้วงบพลังงานข้างบนไม่เป็นจริง

## ที่เก็บข้อมูล

ค่าเริ่มต้นคือโฟลเดอร์เดียวกับตัวโปรแกรมเลย ไม่มีโฟลเดอร์ย่อย (ข้าง `blip.py` ตอนรันจาก
source หรือข้าง `Blip.exe` ตอนแพ็กแล้ว) มี `usage.db`, `config.json`, `blip.log`
(หมุนไฟล์ที่ 1 MB) อยู่ตรงนั้นเลย เปิดโฟลเดอร์ได้จากเมนูคลิกขวาบนไอคอน

(ฝังข้อมูลไว้ *ข้างใน* ตัว `.exe` จริง ๆ ทำไม่ได้ — ไบนารีที่แพ็กแล้วไม่ใช่ที่ที่เขียน
ไฟล์เพิ่มได้ระหว่างรัน — วางไว้ข้าง ๆ แบบนี้คือใกล้เคียงที่สุดที่ทำได้ ย้ายทั้งโฟลเดอร์ไปเครื่อง
ไหนหรือตำแหน่งไหนก็ตามตัว `.exe` ไปด้วยเสมอ)

ถ้าตำแหน่งนั้นเขียนไม่ได้ (เช่นวางไว้ใน Program Files) จะถอยไปใช้
`%LOCALAPPDATA%\Blip\` แทนโดยอัตโนมัติ ไม่ล้ม แค่เขียนเหตุผลลง `blip.log`

ย้ายที่เก็บไปที่อื่นเองได้ด้วย env var `BLIP_DATA_DIR` ซึ่งมีสิทธิ์เหนือกว่าทั้งสองแบบ

## เริ่มอัตโนมัติตอนเปิดเครื่อง

คลิกขวาที่ไอคอนบนถาดระบบ แล้วติ๊ก **Start with Windows** เพื่อให้ Blip เปิดขึ้นเองทุกครั้ง
ที่ล็อกอินเข้า Windows เอาติ๊กออกเพื่อยกเลิก เครื่องหมายถูกจะตรงกับสถานะจริงเสมอ (อ่านจาก
registry ทุกครั้งที่เปิดเมนู ไม่ใช่ค่าที่จำไว้)

ใช้ Windows Registry คีย์ของผู้ใช้ปัจจุบันเท่านั้น
(`HKEY_CURRENT_USER\...\CurrentVersion\Run`) ไม่ใช่ `HKEY_LOCAL_MACHINE` จึงไม่ต้องรัน
as administrator

ข้อควรระวัง: ถ้าเปิดใช้ไว้แล้วค่อยย้ายหรือเปลี่ยนชื่อไฟล์ `Blip.exe` ทีหลัง คำสั่งที่บันทึกไว้ใน
registry จะไม่ตรงกับตำแหน่งใหม่อีกต่อไป (เมนูจะโชว์ว่าไม่ได้ติ๊กไว้) แค่ติ๊กเปิดใหม่อีกครั้ง
จากตำแหน่งใหม่ก็พอ

| คีย์ใน config.json | ค่าเริ่มต้น | |
|---|---|---|
| `unit` | `"bytes"` | `"bits"` = แสดงเป็น Mbps |
| `skip` | `["loopback","isatap","teredo","pseudo"]` | interface ที่ไม่นับ |
| `poll_idle` / `poll_busy` / `poll_open` | `5` / `2` / `1` | จังหวะ sample (วินาที) ตั้ง `poll_idle` 10–15 ได้ถ้าอยากประหยัดกว่านี้ |
| `idle_bytes` | `2048` | ต่ำกว่านี้ต่อ sample = ถือว่าเงียบ |
| `process_monitor` | `false` | แยกยอดรายโปรเซส ดูข้างล่าง ต้องรันแบบ admin |

## ข้อจำกัด

- **ทราฟฟิกผ่าน VPN อาจถูกนับสองรอบ** เพราะวิ่งผ่านทั้ง virtual adapter และการ์ดจริง
  แก้ด้วยการเพิ่มชื่อ adapter ตัวใดตัวหนึ่งลงใน `skip`
- **ยอดยึดตามเวลาท้องถิ่น** ปรับนาฬิกาย้อนหลังหรือเปลี่ยนโซนเวลาแล้วยอดชั่วโมงนั้นคลาดเคลื่อน

## แยกข้อมูลรายโปรเซส

ปิดไว้เป็นค่าเริ่มต้น ตั้ง `process_monitor: true` แล้วเปิด Blip **แบบ Run as administrator**

Windows ไม่มี performance counter ที่บอกปริมาณเน็ตรายโปรเซส Task Manager เองก็อ่านจาก
ETW provider ชื่อ `Microsoft-Windows-Kernel-Network` ซึ่งยิง event ทุกแพ็กเก็ต Blip ทำแบบเดียวกัน
โค้ดอยู่ใน `etw.py` แยกจาก `blip.py` และถูก import ต่อเมื่อเปิดฟีเจอร์นี้เท่านั้น

| | |
|---|---|
| ต้องใช้ | สิทธิ์ administrator (การเปิด ETW session ต้องมี) |
| ราคา | +1 thread และ CPU ตามปริมาณแพ็กเก็ต Power usage จะไม่ใช่ Very low อีกต่อไป |
| ครอบคลุม | TCP และ UDP ทั้ง IPv4 และ IPv6 |
| เขียนดิสก์ | ยังนาทีละครั้งเหมือนเดิม ยอดสะสมใน RAM ก่อน |

ใน callback ทำแค่อ่าน uint32 สองตัว (PID กับ size) จาก offset คงที่แล้วบวกลง dict
งานแปลง PID เป็นชื่อโปรเซสและเขียน SQLite ไปทำตอน sample ปกติ ไม่ได้ทำต่อแพ็กเก็ต

ถ้าเปิดไม่สำเร็จ (ไม่ได้รัน as admin, session ค้างจากรอบก่อน) Blip ไม่ล้ม แค่ปิดฟีเจอร์
แล้วเขียนเหตุผลลง `blip.log` และโชว์บนตาราง Top processes

## หน้าตาแบบ Windows

- **ไอคอน** — หน้าต่างและแถบงานใช้โลโก้ Blip จริง (`assets/blip.ico` + PNG หลายขนาด)
  ไม่ใช่ไอคอนขนนกเริ่มต้นของ Tk อีกต่อไป
- **แถบชื่อเรื่องมืด + มุมโค้ง** — บน Windows 11 แถบชื่อเรื่องจะมืดตามธีมที่ตรวจพบตอนเปิด
  (DWM `DWMWA_USE_IMMERSIVE_DARK_MODE`) และมุมหน้าต่างโค้งแบบ Windows 11
  (`DWMWA_WINDOW_CORNER_PREFERENCE`) — บน Windows 10 หรือรุ่นเก่ากว่า ระบบเงียบ ๆ
  ข้ามไปเฉย ๆ ไม่ error
- **ปุ่มเลือกช่วงเวลา** — เปลี่ยนจากปุ่มบุ๋ม/นูนของ Tk เป็นบล็อกสีทึบตอนเลือก
  แบบ Windows 11 segmented control

ธีมสว่าง/มืดยังตรวจแค่ตอนเปิดโปรแกรมครั้งเดียว (ไม่ตามการสลับธีมสดขณะเปิดหน้าต่างอยู่)
และยังใช้ฟอนต์ Segoe UI ธรรมดา ไม่ใช่ Segoe UI Variable — ดูหัวข้อถัดไป

## ยังไม่ได้ทำ

- **FR-315** — ชิปบอกโหมด sample (idle/busy/open) ในแถบสถานะ
- **FR-316** — เปลี่ยนธีมสดตามการสลับ light/dark ของ Windows ระหว่างที่หน้าต่างเปิดอยู่
  ตอนนี้ตรวจแค่ตอนเปิดโปรแกรม
- **FR-317** — Mica/acrylic พื้นหลังจริงและฟอนต์ Segoe UI Variable ยังไม่ได้ทำ
  (ส่วนไอคอน, แถบชื่อเรื่องมืด, มุมโค้ง และปุ่มแบบ segmented ทำแล้วด้านบน)

ออกแบบไว้ใน `mockup/mockup.html` (ที่รากโปรเจกต์) แล้วทั้งหมด

## โครงสร้าง

```
blip-network-meter/        โค้ดทั้งหมด (คำสั่งในไฟล์นี้รันจากโฟลเดอร์นี้)
  blip.py                  แกนหลัก: Config / Store / Meter / Tray / Dashboard (เพดาน 800 บรรทัด)
  etw.py                   ETW consumer สำหรับแยกรายโปรเซส โหลดเมื่อเปิดใช้เท่านั้น (เพดาน 400)
  tests/                   pytest 121 เทส
  assets/                  โลโก้ svg + png ทุกขนาด และ blip.ico (≤32 px ใช้ blip-small.svg)
                           อยู่ข้าง blip.py เพราะโปรแกรมโหลดไอคอนจาก assets/ ข้างตัวมันเอง
  build_exe.bat            แพ็กเป็น .exe ไฟล์เดียว
docs/                      blip-srs-v1.6.docx, blip-test-cases-v1.5.docx
docs/figures/              รูปในเอกสาร (srs-architecture.png, srs-sampling-states.png) + ภาพปก cover.jpg
docs/figures/doc/          รูปฉบับวางในเอกสาร (ไม่มีหัวรูป) ที่ฝังใน SRS
docs/figures/src/          ต้นฉบับ HTML ของรูปข้างบน (รูปที่ 1 มาจากแม่แบบ figure-flow ของ skill diagrams) · สร้างใหม่ด้วย python docs/figures/render.py srs-architecture srs-sampling-states
mockup/                    mockup.html แบบกดได้จริง
```

ข้อยกเว้นจากกติกาโครงสร้าง: `.gitignore` อยู่ที่รากโปรเจกต์ (ราก git) ไม่ได้อยู่ในโฟลเดอร์โค้ด

สีแบรนด์: `#4ADE80` (down) · `#60A5FA` (up) · พื้น `#171A21`

ธีมเอกสาร Word: ฟอนต์ Leelawadee UI · หัวตารางพื้น `#1B1E24` ตัวขาว · หัวข้อระดับ 1 มีเส้นใต้เขียว
ภาพปกสร้างใหม่ได้จาก `docs/figures/src/cover.html` ด้วย Edge แบบ headless (คำสั่งอยู่ในหัวไฟล์)
