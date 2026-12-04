/**
 * Odoo.com website pages proxied to localhost must NOT call odoo.com for live
 * chat. Map live-chat RPCs to this local Odoo server's /im_livechat/cors/*
 * and /chatbot/cors/* routes; /im_livechat serves a local chatbot.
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
        const localOrigin = location.origin;
        let path = url;
        let prefix = "";
        if (url.startsWith(ODOO_ORIGIN)) {
            // Mirrored pages run on localhost: send live chat to THIS server,
            // not to odoo.com.
            prefix = localOrigin;
            path = url.slice(ODOO_ORIGIN.length);
        } else if (url.startsWith(localOrigin)) {
            prefix = localOrigin;
            path = url.slice(localOrigin.length);
        }
        const qIndex = path.indexOf("?");
        const pathOnly = qIndex === -1 ? path : path.slice(0, qIndex);
        const query = qIndex === -1 ? "" : path.slice(qIndex);
        const mapped = CORS_MAP[pathOnly];
        if (mapped) {
            // Native local Odoo 20 live chat uses /chatbot/* and /mail/*;
            // don't rewrite those to the legacy CORS aliases. Only rewrite
            // odoo.com's cached embed and its /im_livechat/* calls.
            if (pathOnly.startsWith("/chatbot/") && !url.startsWith(ODOO_ORIGIN)) {
                return url;
            }
            // Relative URLs stay relative; absolute odoo.com/local URLs become
            // absolute localhost URLs. Never hit odoo.com for live chat.
            return prefix + mapped + query;
        }
        return url;
    }

    // Ensure the mirrored session info also uses this local Odoo as chat server.
    try {
        if (window.odoo && window.odoo.__session_info__ && window.odoo.__session_info__.livechatData) {
            window.odoo.__session_info__.livechatData.serverUrl = location.origin;
        }
    } catch {
        /* keep original session info */
    }

    // NOTE: do not load /im_livechat/assets_embed.js here. The mirrored
    // odoo.com bundles already register the same Owl services, and the
    // duplicate "bottom_sheet" service used to remove the chat button after
    // a moment. The self-contained live_support.js widget handles the UI.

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