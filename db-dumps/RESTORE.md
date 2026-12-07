# Full Database Restore (pg_basebackup format)

Ye folder PURI PostgreSQL cluster ki backup hai (saare databases ek saath).
Backup `pg_basebackup -Ft -z -X fetch` se li gayi hai (WAL included) — clean restore ke liye ready.

## Restore (Windows)
1. PostgreSQL band ho (agar chal raha ho).
2. Purana data folder hatao/rename karo (e.g. `C:\pgmain` -> `C:\pgmain_old`).
3. Parts join karke extract karo:
   ```powershell
   mkdir C:\pgmain
   $parts = Get-ChildItem db-dumps\pgmain-backup\base.part.* | Sort-Object Name
   $joined = "$env:TEMP\pgmain-base.tar.gz"
   $fs=[System.IO.File]::Open($joined,'Create'); foreach($p in $parts){$b=[System.IO.File]::ReadAllBytes($p.FullName);$fs.Write($b,0,$b.Length)}; $fs.Close()
   tar -xzf $joined -C C:\pgmain
   Remove-Item $joined
   ```
4. PostgreSQL start karo (port 5433 is project me use hota hai):
   ```bat
   "C:\Program Files\PostgreSQL\16\bin\pg_ctl.exe" start -D "C:\pgmain" -o "-p 5433 -h 127.0.0.1"
   ```
5. DB creds: user `odoo` / password `1234` (cluster backup me roles included hain).

## Isme Kya Hai
odoo (mirror) + odoo_demo (SaaS) + odoopc + trial_template
+ enttest4 (enterprise demo) + saare trials — FULL data ke saath.
