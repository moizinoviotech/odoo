# Full Database Restore (pg_basebackup format)

Ye folder PURI PostgreSQL cluster ki backup hai (saare databases ek saath).

## Restore (Windows):
1. PostgreSQL band ho (agar chal raha ho).
2. Purana data folder hatayein/ rename karein (e.g. C:\pgmain -> C:\pgmain_old).
3. `db-dumps\pgmain-backup\base.part.aa + base.part.ab (join karke)` ko `C:\pgmain` me extract karein:
   `mkdir C:\pgmain && tar -xzf db-dumps\pgmain-backup\base.part.aa + base.part.ab (join karke) -C C:\pgmain`
   (pg_wal.tar.gz ki zaroorat nahi — backup clean shutdown pe liya gaya.)
4. PostgreSQL start karein:
   `C:\pg16fresh\pgsql\bin\postgres.exe -D C:\pgmain -p 5432`
   (ya apna pg-start wrapper)
5. Role banao agar machine alag ho: login `postgres` / `odoo` (password 1234)
   — backup me roles included hain (pg_authid table me), bas same passwords.

## Isme Kya Hai
odoo (mirror) · odoo_demo (SaaS) · odoopc (backup) · trial_template
· enttest4 (enterprise demo) · saare trials — FULL data ke saath.
