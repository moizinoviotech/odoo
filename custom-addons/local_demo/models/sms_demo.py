import logging

_logger = logging.getLogger(__name__)

try:
    from odoo.addons.sms.tools import sms_api
except ImportError:  # sms not in the addons path
    sms_api = None


if sms_api:

    def _send_sms_batch_demo(self, messages, delivery_reports_url=False):
        """Demo mode: there is no paid IAP SMS account locally, so every
        SMS is accepted and reported as sent, like a working provider."""
        results = [
            {"uuid": number.get("uuid"), "state": "success", "credit": 0}
            for message in messages
            for number in message.get("numbers", [])
        ]
        _logger.info("local_demo: demo-sent %s SMS", len(results))
        return results

    sms_api.SmsApi._send_sms_batch = _send_sms_batch_demo
