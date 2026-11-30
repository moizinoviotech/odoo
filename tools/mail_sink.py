"""Local demo mail sink: accepts every outgoing email from the demo
Odoo server (127.0.0.1:1025) and appends it to data/demo_mails.log,
so trial emails and notifications "send" successfully like on odoo.com.

Run:  .venv/Scripts/python tools/mail_sink.py
"""
import asyncio
from datetime import datetime
from pathlib import Path

from aiosmtpd.controller import Controller

LOG_FILE = Path(__file__).resolve().parent.parent / "data" / "demo_mails.log"


class Sink:
    async def handle_DATA(self, server, session, envelope):
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "ab") as f:
            f.write(
                f"\n===== {datetime.now().isoformat()} "
                f"from={envelope.mail_from} to={envelope.rcpt_tos} =====\n".encode()
            )
            f.write(envelope.content)
        print(f"mail accepted: to={envelope.rcpt_tos}", flush=True)
        return "250 OK"


if __name__ == "__main__":
    Controller(Sink(), hostname="127.0.0.1", port=1025).start()
    print("mail sink listening on 127.0.0.1:1025", flush=True)
    asyncio.get_event_loop().run_forever()
