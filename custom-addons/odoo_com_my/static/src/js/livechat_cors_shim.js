/**
 * Odoo.com website pages proxied to localhost call odoo.com for live chat RPC.
 * Those routes lack CORS on same-origin paths; /im_livechat/cors/* allows any origin.
 */
(function () {
    const ODOO_ORIGIN = "https://www.odoo.com";
    if (location.origin === new URL(ODOO_ORIGIN).origin) {
        return;
    }

    const CORS_MAP = {
        "/discuss/channel/notify_typing": "/im_livechat/cors/channel/notify_typing",
        "/discuss/channel/mark_as_read": "/im_livechat/cors/channel/mark_as_read",
        "/mail/attachment/delete": "/im_livechat/cors/attachment/delete",
        "/discuss/channel/ping": "/im_livechat/cors/channel/ping",
        "/mail/store": "/im_livechat/cors/store",
        "/mail/link_preview": "/im_livechat/cors/link_preview",
        "/mail/link_preview/hide": "/im_livechat/cors/link_preview/hide",
        "/mail/message/post": "/im_livechat/cors/message/post",
        "/mail/message/reaction": "/im_livechat/cors/message/reaction",
        "/mail/message/translate": "/im_livechat/cors/message/translate",
        "/mail/message/update_content": "/im_livechat/cors/message/update_content",
        "/mail/rtc/channel/join_call": "/im_livechat/cors/rtc/channel/join_call",
        "/mail/rtc/channel/leave_call": "/im_livechat/cors/rtc/channel/leave_call",
        "/mail/rtc/session/notify_call_members":
            "/im_livechat/cors/rtc/session/notify_call_members",
        "/mail/rtc/session/update_and_broadcast":
            "/im_livechat/cors/rtc/session/update_and_broadcast",
        "/im_livechat/visitor_leave_session": "/im_livechat/cors/visitor_leave_session",
        "/im_livechat/get_session": "/im_livechat/cors/get_session",
        "/im_livechat/init": "/im_livechat/cors/init",
        "/im_livechat/feedback": "/im_livechat/cors/feedback",
        "/im_livechat/history": "/im_livechat/cors/history",
        "/chatbot/restart": "/chatbot/cors/restart",
        "/chatbot/answer/save": "/chatbot/cors/answer/save",
        "/chatbot/step/trigger": "/chatbot/cors/step/trigger",
        "/chatbot/step/validate_contact_info": "/chatbot/cors/step/validate_contact_info",
    };

    const GUEST_STORAGE_KEY = "EXPIRABLE_STORAGE_im_livechat_guest_token";

    function guestToken() {
        try {
            const raw = localStorage.getItem(GUEST_STORAGE_KEY);
            return raw ? JSON.parse(raw).value : null;
        } catch {
            return null;
        }
    }

    function mapUrl(url) {
        if (typeof url !== "string") {
            return url;
        }
        let path = url;
        let prefix = "";
        if (url.startsWith(ODOO_ORIGIN)) {
            prefix = ODOO_ORIGIN;
            path = url.slice(ODOO_ORIGIN.length);
        }
        const qIndex = path.indexOf("?");
        const pathOnly = qIndex === -1 ? path : path.slice(0, qIndex);
        const query = qIndex === -1 ? "" : path.slice(qIndex);
        const mapped = CORS_MAP[pathOnly];
        if (mapped) {
            return (prefix || ODOO_ORIGIN) + mapped + query;
        }
        return url;
    }

    const originalOpen = XMLHttpRequest.prototype.open;
    const originalSend = XMLHttpRequest.prototype.send;

    XMLHttpRequest.prototype.open = function (method, url, ...rest) {
        this.__odooLivechatUrl = mapUrl(url);
        return originalOpen.call(this, method, this.__odooLivechatUrl, ...rest);
    };

    XMLHttpRequest.prototype.send = function (body) {
        let payload = body;
        const url = this.__odooLivechatUrl || "";
        if (typeof payload === "string" && url.includes("/im_livechat/cors/")) {
            const token = guestToken();
            if (token) {
                try {
                    const data = JSON.parse(payload);
                    if (data.params && !data.params.guest_token) {
                        data.params.guest_token = token;
                        payload = JSON.stringify(data);
                    }
                } catch {
                    /* keep original body */
                }
            }
        }
        return originalSend.call(this, payload);
    };

    if (window.fetch) {
        const originalFetch = window.fetch.bind(window);
        window.fetch = function (input, init) {
            if (typeof input === "string") {
                return originalFetch(mapUrl(input), init);
            }
            if (input && typeof input.url === "string") {
                const mapped = mapUrl(input.url);
                if (mapped !== input.url) {
                    return originalFetch(new Request(mapped, input), init);
                }
            }
            return originalFetch(input, init);
        };
    }
})();