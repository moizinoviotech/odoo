"""Local "Meet an advisor" booking flow, like odoo.com's appointment pages.

The mirrored odoo.com appointment pages are static captures: their slot
calendar is empty, so nothing can be booked. This controller fills the
gap end-to-end and offline:

- /appointment/<slug>            mirrored page + injected upcoming slots
- /appointment/<slug>/info       booking form for the picked slot
- /appointment/<slug>/submit     saves the booking and confirms
- /appointment/<slug>/ics        downloadable calendar invite (.ics)

Bookings are stored in data/advisor_bookings.json and a confirmation
"email" is handed to the local mail sink when it is listening.
"""

import base64
import hashlib
import json
import re
import smtplib
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

from odoo import http
from odoo.http import request
from odoo.tools import config

_BOOKINGS_FILE = "advisor_bookings.json"

_SLOT_TIMES = ["09:00", "10:00", "11:00", "14:00", "15:00", "16:00"]
_DURATION_MIN = 60


def _data_file():
    return Path(config["data_dir"]) / _BOOKINGS_FILE


def _load_bookings():
    try:
        return json.loads(_data_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _save_bookings(rows):
    _data_file().write_text(json.dumps(rows, indent=1), encoding="utf-8")


def _slug_title(slug):
    name = re.sub(r"-\d+$", "", slug or "appointment")
    return " ".join(w.capitalize() for w in name.split("-"))


def _next_slots(count=6):
    """Upcoming business-day hours, local time, like an advisor calendar."""
    slots = []
    day = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    while len(slots) < count:
        day += timedelta(days=1)
        if day.weekday() >= 5:  # skip weekends
            continue
        for hhmm in _SLOT_TIMES:
            dt = day.replace(hour=int(hhmm[:2]), minute=int(hhmm[3:]))
            if dt > datetime.now() + timedelta(hours=2):
                slots.append(dt)
                if len(slots) >= count:
                    break
    return slots


def _page(title, body_html):
    return f"""<!DOCTYPE html><html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{title} | Odoo</title>
<style>
  body {{ margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
         font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
         background:#f8f9fa; color:#212529; }}
  .card {{ background:#fff; border:1px solid #dee2e6; border-radius:8px; padding:40px 44px;
          max-width:520px; width:90%; box-shadow:0 2px 8px rgba(0,0,0,.05); }}
  h1 {{ font-size:1.5rem; margin:0 0 6px; }}
  .sub {{ color:#6c757d; margin:0 0 24px; font-size:.95rem; }}
  label {{ display:block; font-size:.85rem; font-weight:600; margin:14px 0 6px; }}
  input {{ width:100%; padding:.6rem .75rem; border:1px solid #ced4da; border-radius:6px;
          font-size:.95rem; box-sizing:border-box; }}
  .slot {{ background:#f1f0f4; border-radius:6px; padding:10px 14px; margin:8px 0; font-weight:600; }}
  .btn {{ display:inline-block; width:100%; margin-top:22px; padding:.8rem; border:0; border-radius:6px;
         background:#714B67; color:#fff; font-size:1rem; font-weight:600; cursor:pointer; text-align:center;
         text-decoration:none; }}
  .btn:hover {{ background:#5d3a52; }}
  .ok {{ color:#198754; font-weight:600; }}
  .err {{ color:#dc3545; font-weight:600; }}
  a.back {{ color:#714B67; text-decoration:none; font-weight:600; }}
</style>
</head>
<body><div class="card">{body_html}</div></body>
</html>"""


def advisor_slots_section(slug):
    """Upcoming slot buttons injected into the mirrored appointment page."""
    title = _slug_title(slug)
    buttons = []
    btn_style = (
        "display:block;margin-top:10px;padding:.7rem 1rem;border-radius:6px;"
        "background:#714B67;color:#fff;font-weight:600;text-decoration:none;"
        "font-size:.95rem"
    )
    for dt in _next_slots():
        params = f"date_time={dt.strftime('%Y-%m-%d %H:%M:%S')}&duration={_DURATION_MIN}"
        label = dt.strftime("%A, %B %d - %H:%M")
        buttons.append(
            f'<a style="{btn_style}" '
            f'href="/appointment/{slug}/info?{params}">{label}</a>'
        )
    return f"""
<div id="local_advisor_slots" style="max-width:520px;margin:2rem auto;padding:0 1rem;text-align:center">
  <h2 style="font-size:1.3rem">Meet an advisor - {title}</h2>
  <p style="color:#6c757d">Pick a time that suits you (60 minutes, online meeting):</p>
  {''.join(buttons)}
</div>
<script>
// The captured page keeps its content hidden behind a loading state while
// its availability RPC (which only exists on odoo.com) fails. Reveal the
// content and drop connection-error toasts so the local slots above show.
document.addEventListener('DOMContentLoaded', function () {{
    var tries = 0;
    var timer = setInterval(function () {{
        document.querySelectorAll('.o_appointment_info_loading').forEach(function (el) {{
            el.classList.remove('o_appointment_info_loading');
        }});
        document.querySelectorAll('.o_notification, .o_notification_manager').forEach(function (el) {{
            if (/connection|lost|cors/i.test(el.textContent)) {{ el.remove(); }}
        }});
        if (++tries > 10) {{ clearInterval(timer); }}
    }}, 800);
}});
</script>"""


def _advisor_shell(slug, content_html):
    """Render content inside the mirrored odoo.com appointment page (real
    navbar, footer, fonts and CSS) so local pages look exactly like
    odoo.com. Returns None when the shell is unavailable."""
    try:
        from odoo.addons.odoo_com_my.mirror.fetcher import get_mirror_page

        shell, _ctype = get_mirror_page(
            f"/appointment/{slug}", "", request.httprequest.url_root
        )
        text = shell.decode("utf-8", errors="replace")
        anchor = text.find('id="wrap"')
        if anchor > 0:
            tag_end = text.find(">", anchor)
            text = text[:tag_end + 1] + content_html + text[tag_end + 1:]
        else:
            text = text.replace("</body>", content_html + "</body>", 1)
        reveal = (
            "<script>document.addEventListener('DOMContentLoaded',function(){"
            "var t=0;var i=setInterval(function(){"
            "document.querySelectorAll('.o_appointment_info_loading')"
            ".forEach(function(e){e.classList.remove('o_appointment_info_loading')});"
            "if(++t>10){clearInterval(i)}},800)});</script>"
        )
        text = text.replace("</body>", reveal + "</body>", 1)
        return request.make_response(
            text.encode("utf-8"),
            headers=[("Content-Type", "text/html; charset=utf-8")],
        )
    except Exception:
        return None


class AdvisorBooking(http.Controller):
    @http.route(
        "/appointment/<slug>/info",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
        sitemap=False,
    )
    def info(self, slug, date_time="", duration=str(_DURATION_MIN), **kw):
        """Booking form rendered inside odoo.com's own appointment page
        shell (mirrored navbar/footer/design), so it looks exactly like
        the real odoo.com booking flow."""
        title = _slug_title(slug)
        try:
            when = datetime.strptime(date_time, "%Y-%m-%d %H:%M:%S")
            when_label = when.strftime("%A, %B %d, %Y at %H:%M")
        except (TypeError, ValueError):
            when_label = date_time or "To be scheduled"

        form_html = f"""
<div style="max-width:640px;margin:2.5rem auto;padding:0 1rem" id="local_booking_form">
  <h1 class="mb-1" style="font-size:1.6rem">Book your meeting</h1>
  <p class="text-muted mb-4">{title} - 60 minutes, online</p>
  <div class="mb-4 p-3 rounded" style="background:#f1f0f4;font-weight:600">&#128197; {when_label}</div>
  <form method="post" action="/appointment/{slug}/submit" class="o_appointment_form">
    <input type="hidden" name="date_time" value="{date_time}"/>
    <input type="hidden" name="duration" value="{duration}"/>
    <div class="mb-3">
      <label class="form-label fw-bold">Full name</label>
      <input class="form-control" name="name" required="required" placeholder="John Doe"/>
    </div>
    <div class="mb-3">
      <label class="form-label fw-bold">Email</label>
      <input class="form-control" name="email" type="email" required="required" placeholder="name@company.com"/>
    </div>
    <div class="mb-4">
      <label class="form-label fw-bold">Phone</label>
      <input class="form-control" name="phone" placeholder="+1 555 123 4567"/>
    </div>
    <button class="btn btn-primary btn-lg w-100" style="background:#714B67;border-color:#714B67"
            type="submit">Confirm Booking</button>
  </form>
</div>"""

        shell = _advisor_shell(slug, form_html)
        if shell is not None:
            return shell
        # Fallback: plain card if the shell is unavailable.
        body = f"""
<h1>Book your meeting</h1>
<p class="sub">{title} - 60 minutes with an Odoo advisor</p>
<div class="slot">&#128197; {when_label}</div>
<form method="post" action="/appointment/{slug}/submit">
  <input type="hidden" name="date_time" value="{date_time}"/>
  <input type="hidden" name="duration" value="{duration}"/>
  <label for="name">Full Name</label>
  <input id="name" name="name" required="required" placeholder="John Doe"/>
  <label for="email">Email</label>
  <input id="email" name="email" type="email" required="required" placeholder="name@company.com"/>
  <label for="phone">Phone</label>
  <input id="phone" name="phone" placeholder="+1 555 123 4567"/>
  <button class="btn" type="submit">Confirm Booking</button>
</form>"""
        return request.make_response(
            _page("Book your meeting", body),
            headers=[("Content-Type", "text/html; charset=utf-8")],
        )

    @http.route(
        "/appointment/<slug>/submit",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        sitemap=False,
    )
    def submit(self, slug, **kw):
        name = (kw.get("name") or "").strip()
        email = (kw.get("email") or "").strip()
        phone = (kw.get("phone") or "").strip()
        date_time = (kw.get("date_time") or "").strip()
        if not name or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            body = """
<h1>Almost there</h1>
<p class="sub err">Please provide your name and a valid email address.</p>
<p><a class="back" href="javascript:history.back()">&larr; Back to the booking form</a></p>"""
            return request.make_response(
                _page("Booking", body), headers=[("Content-Type", "text/html; charset=utf-8")]
            )
        rows = _load_bookings()
        booking_id = hashlib.sha256(
            f"{slug}|{email}|{date_time}|{len(rows)}".encode()
        ).hexdigest()[:12]
        rows.append(
            {
                "id": booking_id,
                "advisor_page": slug,
                "name": name,
                "email": email,
                "phone": phone,
                "date_time": date_time,
                "booked_at": datetime.now().isoformat(timespec="seconds"),
            }
        )
        try:
            _save_bookings(rows)
        except OSError:
            pass
        _send_confirmation(email, name, slug, date_time, booking_id)
        title = _slug_title(slug)
        ics_url = f"/appointment/{slug}/ics?booking={booking_id}"
        confirm_html = f"""
<div style="max-width:640px;margin:3rem auto;padding:0 1rem;text-align:center" id="local_booking_done">
  <div style="font-size:3rem">&#9989;</div>
  <h1 class="mt-2" style="font-size:1.7rem">You're booked!</h1>
  <p class="text-muted">An Odoo advisor will meet you online.</p>
  <div class="my-4 p-3 rounded" style="background:#f1f0f4;font-weight:600">&#128197; {date_time}</div>
  <p class="text-muted">Advisor page: {title}<br/>Booking reference: <b>{booking_id}</b></p>
  <p style="color:#198754;font-weight:600">A confirmation email is on its way to {email}.</p>
  <a class="btn btn-primary btn-lg w-100" style="background:#714B67;border-color:#714B67"
     href="{ics_url}">Add to your calendar (.ics)</a>
  <p class="mt-4"><a href="/" style="color:#714B67;font-weight:600;text-decoration:none">&larr; Back to odoo.com</a></p>
</div>"""
        shell = _advisor_shell(slug, confirm_html)
        if shell is not None:
            return shell
        body = f"""
<h1>You're booked!</h1>
<p class="sub">An Odoo advisor will meet you online.</p>
<div class="slot">&#128197; {date_time}</div>
<p class="sub" style="margin-top:16px">Advisor page: {title}<br/>Booking reference: <b>{booking_id}</b></p>
<p class="ok">A confirmation email is on its way to {email}.</p>
<a class="btn" href="{ics_url}">Add to your calendar (.ics)</a>
<p style="margin-top:18px"><a class="back" href="/">&larr; Back to odoo.com</a></p>"""
        return request.make_response(
            _page("Booking confirmed", body),
            headers=[("Content-Type", "text/html; charset=utf-8")],
        )

    @http.route(
        "/appointment/<slug>/ics",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
        sitemap=False,
    )
    def ics(self, slug, booking="", **kw):
        rows = _load_bookings()
        entry = next((r for r in rows if r.get("id") == booking), None)
        when = entry["date_time"] if entry else datetime.now().strftime("%Y-%m-%d 09:00:00")
        try:
            start = datetime.strptime(when, "%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError):
            start = datetime.now()
        end = start + timedelta(minutes=_DURATION_MIN)
        stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        ics = "\r\n".join(
            [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "PRODID:-//Odoo Local//Advisor Meeting//EN",
                "BEGIN:VEVENT",
                f"UID:{booking or 'advisor'}@odoo.local",
                f"DTSTAMP:{stamp}",
                f"DTSTART:{start.strftime('%Y%m%dT%H%M%S')}",
                f"DTEND:{end.strftime('%Y%m%dT%H%M%S')}",
                f"SUMMARY:Odoo advisor meeting ({_slug_title(slug)})",
                "DESCRIPTION:Online meeting with an Odoo advisor (local demo booking).",
                "LOCATION:Online",
                "END:VEVENT",
                "END:VCALENDAR",
            ]
        )
        return request.make_response(
            ics.encode("utf-8"),
            headers=[
                ("Content-Type", "text/calendar; charset=utf-8"),
                ("Content-Disposition", 'attachment; filename="advisor-meeting.ics"'),
            ],
        )


def _send_confirmation(email, name, slug, date_time, booking_id):
    """Drop a confirmation into the local mail sink when it listens."""
    try:
        msg = EmailMessage()
        msg["From"] = "Odoo Advisors <advisors@127.0.0.1>"
        msg["To"] = email
        msg["Subject"] = f"Your Odoo advisor meeting is confirmed ({booking_id})"
        msg.set_content(
            f"Hi {name},\n\n"
            f"Your meeting with an Odoo advisor is confirmed for {date_time}.\n"
            f"Booking reference: {booking_id}\n\n"
            f"- The local Odoo demo team"
        )
        with smtplib.SMTP("127.0.0.1", int(config.get("smtp_port") or 1025), timeout=3) as smtp:
            smtp.send_message(msg)
    except Exception:
        pass
