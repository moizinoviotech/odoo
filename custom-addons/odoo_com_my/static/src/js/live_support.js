/**
 * Odoo-style live support chat for every mirrored/custom page.
 *
 * Self-contained (shadow DOM, own CSS) so the mirrored odoo.com assets cannot
 * remove it or clash with it. The conversation and open/closed state persist
 * in localStorage, so the toggle stays put across reloads. Replies come from
 * the local /odoo_com_my/livechat/chat endpoint (OpenAI backed, .env key).
 */
(function () {
    "use strict";

    if (window.__odooLocalLiveSupportLoaded) {
        return;
    }
    window.__odooLocalLiveSupportLoaded = true;

    var HOST_ID = "odoo-local-live-support";
    var CHAT_URL = "/odoo_com_my/livechat/chat";
    var LS_OPEN = "odoo_local_livechat_open_v1";
    var LS_MSGS = "odoo_local_livechat_messages_v1";
    var LS_SEEN = "odoo_local_livechat_seen_v1";

    var QUICK_REPLIES = [
        "I have a pricing question",
        "I am looking for your documentation",
        "I am just looking around",
        "I want to start a free trial",
    ];

    function greeting() {
        return [
            {
                role: "assistant",
                text:
                    "Hi! 👋 Welcome to Odoo. I'm your AI assistant. " +
                    "How can I help you today?",
                ts: Date.now(),
            },
        ];
    }

    function readJSON(key, fallback) {
        try {
            var raw = localStorage.getItem(key);
            return raw ? JSON.parse(raw) : fallback;
        } catch (e) {
            return fallback;
        }
    }

    function writeJSON(key, value) {
        try {
            localStorage.setItem(key, JSON.stringify(value));
        } catch (e) {
            /* storage may be blocked; chat still works for this page */
        }
    }

    var stored = readJSON(LS_MSGS, null);
    var state = {
        open: readJSON(LS_OPEN, false) === true,
        messages: Array.isArray(stored) && stored.length ? stored : greeting(),
        typing: false,
        lastSeenTs: readJSON(LS_SEEN, 0) || 0,
    };

    function save() {
        writeJSON(LS_OPEN, state.open);
        writeJSON(LS_MSGS, state.messages.slice(-120));
        writeJSON(LS_SEEN, state.lastSeenTs);
    }

    function timeText(ts) {
        try {
            return new Date(ts || Date.now()).toLocaleTimeString([], {
                hour: "2-digit",
                minute: "2-digit",
            });
        } catch (e) {
            return "";
        }
    }

    var ICON_CHAT =
        '<svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true">' +
        '<path fill="currentColor" d="M12 3C6.48 3 2 6.94 2 11.8c0 2.42 1.13 4.6 2.96 6.2-.12 1.03-.53 2.2-1.4 3.2-.18.2.02.52.27.45 1.9-.52 3.3-1.36 4.2-2.06 1.24.36 2.58.56 3.97.56 5.52 0 10-3.94 10-8.35S17.52 3 12 3Z"/></svg>';
    var ICON_CLOSE =
        '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">' +
        '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M6 6l12 12M18 6L6 18"/></svg>';
    var ICON_RESTART =
        '<svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true">' +
        '<path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M20 11a8 8 0 1 0-2.34 5.66M20 4v7h-7"/></svg>';
    var ICON_SEND =
        '<svg viewBox="0 0 24 24" width="19" height="19" aria-hidden="true">' +
        '<path fill="currentColor" d="M3.4 20.4 21.5 12 3.4 3.6l.01 6.53L15 12 3.41 13.87z"/></svg>';

    var CSS = `
        :host { all: initial; }
        * { box-sizing: border-box; }
        .ols-launcher {
            position: fixed; right: 22px; bottom: 22px; z-index: 2147483000;
            width: 60px; height: 60px; border: 0; border-radius: 50%;
            background: #714b67; color: #fff; cursor: pointer;
            display: flex; align-items: center; justify-content: center;
            box-shadow: 0 10px 28px rgba(40, 20, 38, .32);
            transition: transform .15s ease, filter .15s ease;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
        }
        .ols-launcher:hover { transform: scale(1.06); filter: brightness(1.06); }
        .ols-launcher:active { transform: scale(.98); }
        .ols-badge {
            position: absolute; top: -1px; right: -1px; width: 15px; height: 15px;
            border-radius: 50%; background: #e5484d; border: 2px solid #fff;
            display: none;
        }
        .ols-badge.show { display: block; }
        .ols-panel {
            position: fixed; right: 22px; bottom: 94px; z-index: 2147483000;
            width: 380px; max-width: calc(100vw - 32px);
            height: 560px; max-height: calc(100vh - 130px);
            display: flex; flex-direction: column; overflow: hidden;
            background: #fff; border-radius: 16px;
            box-shadow: 0 24px 70px rgba(30, 16, 28, .30);
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
            opacity: 0; visibility: hidden; pointer-events: none;
            transform: translateY(14px) scale(.98); transform-origin: bottom right;
            transition: opacity .18s ease, transform .18s ease, visibility .18s;
        }
        .ols-panel.open {
            opacity: 1; visibility: visible; pointer-events: auto;
            transform: translateY(0) scale(1);
        }
        .ols-header {
            flex: 0 0 auto; display: flex; align-items: center; gap: 11px;
            padding: 13px 14px; color: #fff;
            background: linear-gradient(135deg, #714b67 0%, #5c3a53 100%);
        }
        .ols-avatar {
            width: 38px; height: 38px; border-radius: 50%; flex: 0 0 auto;
            background: #fff; color: #714b67; font-weight: 800; font-size: 18px;
            display: flex; align-items: center; justify-content: center;
            box-shadow: 0 2px 6px rgba(0,0,0,.18);
        }
        .ols-titles { flex: 1 1 auto; min-width: 0; }
        .ols-title { font-size: 15px; font-weight: 700; line-height: 1.2; }
        .ols-subtitle {
            margin-top: 2px; font-size: 12px; color: rgba(255,255,255,.82);
            display: flex; align-items: center; gap: 5px;
        }
        .ols-dot {
            width: 7px; height: 7px; border-radius: 50%; background: #4ade80;
            box-shadow: 0 0 0 2px rgba(74,222,128,.28);
        }
        .ols-actions { display: flex; gap: 2px; flex: 0 0 auto; }
        .ols-iconbtn {
            width: 30px; height: 30px; border: 0; border-radius: 8px;
            background: transparent; color: #fff; cursor: pointer;
            display: flex; align-items: center; justify-content: center;
        }
        .ols-iconbtn:hover { background: rgba(255,255,255,.16); }
        .ols-body {
            flex: 1 1 auto; overflow-y: auto; padding: 16px 14px 10px;
            background: #f6f4f7; display: flex; flex-direction: column; gap: 12px;
        }
        .ols-body::-webkit-scrollbar { width: 7px; }
        .ols-body::-webkit-scrollbar-thumb {
            background: #cfc6d1; border-radius: 8px;
        }
        .ols-row { display: flex; align-items: flex-end; gap: 8px; }
        .ols-row.user { justify-content: flex-end; }
        .ols-mini {
            width: 27px; height: 27px; border-radius: 50%; flex: 0 0 auto;
            background: #714b67; color: #fff; font-size: 12px; font-weight: 800;
            display: flex; align-items: center; justify-content: center;
        }
        .ols-msgwrap { max-width: 80%; display: flex; flex-direction: column; }
        .ols-row.user .ols-msgwrap { align-items: flex-end; }
        .ols-bubble {
            padding: 9px 13px; border-radius: 14px; font-size: 14px;
            line-height: 1.42; white-space: pre-wrap; overflow-wrap: anywhere;
            color: #221c24; background: #fff; border: 1px solid #e7e1e9;
            border-bottom-left-radius: 4px;
            box-shadow: 0 1px 1px rgba(30,16,28,.04);
        }
        .ols-row.user .ols-bubble {
            color: #fff; background: #714b67; border-color: #714b67;
            border-bottom-left-radius: 14px; border-bottom-right-radius: 4px;
        }
        .ols-time { font-size: 10px; color: #918a95; margin: 4px 2px 0; }
        .ols-quick {
            display: flex; flex-wrap: wrap; gap: 7px; margin: 2px 0 2px 35px;
        }
        .ols-chip {
            border: 1px solid #714b67; color: #714b67; background: #fff;
            border-radius: 999px; padding: 6px 12px; font-size: 12.5px;
            cursor: pointer; transition: background .12s, color .12s;
            font-family: inherit;
        }
        .ols-chip:hover { background: #714b67; color: #fff; }
        .ols-typing {
            display: inline-flex; align-items: center; gap: 4px;
            padding: 12px 14px;
        }
        .ols-typing i {
            width: 6px; height: 6px; border-radius: 50%; background: #a99fab;
            display: block; animation: ols-bounce 1.1s infinite ease-in-out;
        }
        .ols-typing i:nth-child(2) { animation-delay: .15s; }
        .ols-typing i:nth-child(3) { animation-delay: .3s; }
        @keyframes ols-bounce {
            0%, 60%, 100% { transform: translateY(0); opacity: .55; }
            30% { transform: translateY(-4px); opacity: 1; }
        }
        .ols-composer {
            flex: 0 0 auto; display: flex; align-items: center; gap: 8px;
            padding: 11px 12px; background: #fff; border-top: 1px solid #ece7ee;
        }
        .ols-input {
            flex: 1 1 auto; min-width: 0; border: 1px solid #d9d1dc;
            border-radius: 999px; padding: 10px 15px; font-size: 14px;
            color: #221c24; background: #fff; outline: none;
            font-family: inherit;
        }
        .ols-input::placeholder { color: #9b939f; }
        .ols-input:focus {
            border-color: #714b67; box-shadow: 0 0 0 3px rgba(113,75,103,.13);
        }
        .ols-send {
            flex: 0 0 auto; width: 40px; height: 40px; border: 0;
            border-radius: 50%; background: #714b67; color: #fff;
            cursor: pointer; display: flex; align-items: center;
            justify-content: center; transition: filter .12s, opacity .12s;
        }
        .ols-send:hover { filter: brightness(1.08); }
        .ols-send:disabled { opacity: .45; cursor: default; }
        .ols-powered {
            flex: 0 0 auto; text-align: center; font-size: 10px;
            color: #a49da8; padding: 0 0 8px; background: #fff;
        }
        @media (max-width: 520px) {
            .ols-launcher { right: 15px; bottom: 15px; width: 56px; height: 56px; }
            .ols-panel {
                right: 12px; left: 12px; bottom: 84px;
                width: auto; max-width: none; height: 66vh; max-height: none;
            }
        }
    `;

    var host = null;
    var shadow = null;
    var els = {};

    function build() {
        host = document.createElement("div");
        host.id = HOST_ID;
        host.style.cssText =
            "position:fixed;right:0;bottom:0;width:0;height:0;" +
            "z-index:2147483000;overflow:visible;";
        shadow = host.attachShadow({ mode: "open" });
        shadow.innerHTML =
            "<style>" + CSS + "</style>" +
            '<button class="ols-launcher" type="button" title="Chat with us" ' +
            'aria-label="Chat with us">' +
            ICON_CHAT +
            '<span class="ols-badge"></span>' +
            "</button>" +
            '<section class="ols-panel" role="dialog" aria-label="Odoo Support">' +
            '<header class="ols-header">' +
            '<div class="ols-avatar">O</div>' +
            '<div class="ols-titles">' +
            '<div class="ols-title">Odoo Support</div>' +
            '<div class="ols-subtitle"><span class="ols-dot"></span>' +
            "We're online &middot; AI assistant</div>" +
            "</div>" +
            '<div class="ols-actions">' +
            '<button class="ols-iconbtn ols-restart" type="button" ' +
            'title="Restart conversation" aria-label="Restart conversation">' +
            ICON_RESTART +
            "</button>" +
            '<button class="ols-iconbtn ols-close" type="button" ' +
            'title="Close chat" aria-label="Close chat">' +
            ICON_CLOSE +
            "</button>" +
            "</div>" +
            "</header>" +
            '<div class="ols-body" aria-live="polite"></div>' +
            '<div class="ols-composer">' +
            '<input class="ols-input" type="text" autocomplete="off" ' +
            'placeholder="Say something..." aria-label="Message">' +
            '<button class="ols-send" type="button" title="Send" ' +
            'aria-label="Send">' +
            ICON_SEND +
            "</button>" +
            "</div>" +
            '<div class="ols-powered">Powered by Odoo</div>' +
            "</section>";

        els.launcher = shadow.querySelector(".ols-launcher");
        els.badge = shadow.querySelector(".ols-badge");
        els.panel = shadow.querySelector(".ols-panel");
        els.body = shadow.querySelector(".ols-body");
        els.input = shadow.querySelector(".ols-input");
        els.send = shadow.querySelector(".ols-send");
        els.restart = shadow.querySelector(".ols-restart");
        els.close = shadow.querySelector(".ols-close");

        els.launcher.addEventListener("click", function () {
            if (state.open) {
                close();
            } else {
                open();
            }
        });
        els.close.addEventListener("click", close);
        els.restart.addEventListener("click", restart);
        els.send.addEventListener("click", function () {
            send(els.input.value);
        });
        els.input.addEventListener("keydown", function (event) {
            if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                send(els.input.value);
            }
        });
    }

    function scrollBottom() {
        if (els.body) {
            els.body.scrollTop = els.body.scrollHeight;
        }
    }

    function lastAssistantTs() {
        for (var i = state.messages.length - 1; i >= 0; i--) {
            if (state.messages[i].role === "assistant") {
                return state.messages[i].ts || 0;
            }
        }
        return 0;
    }

    function render() {
        if (!els.body) {
            return;
        }
        els.panel.classList.toggle("open", !!state.open);
        var unread =
            !state.open && lastAssistantTs() > (state.lastSeenTs || 0);
        els.badge.classList.toggle("show", unread);

        els.body.innerHTML = "";
        var hasUser = false;
        state.messages.forEach(function (message) {
            if (message.role === "user") {
                hasUser = true;
            }
            var row = document.createElement("div");
            row.className = "ols-row " + (message.role === "user" ? "user" : "bot");

            var wrap = document.createElement("div");
            wrap.className = "ols-msgwrap";

            if (message.role !== "user") {
                var mini = document.createElement("div");
                mini.className = "ols-mini";
                mini.textContent = "O";
                row.appendChild(mini);
            }

            var bubble = document.createElement("div");
            bubble.className = "ols-bubble";
            bubble.textContent = message.text;
            wrap.appendChild(bubble);

            var time = document.createElement("div");
            time.className = "ols-time";
            time.textContent = timeText(message.ts);
            wrap.appendChild(time);

            row.appendChild(wrap);
            els.body.appendChild(row);
        });

        if (!hasUser) {
            var quick = document.createElement("div");
            quick.className = "ols-quick";
            QUICK_REPLIES.forEach(function (text) {
                var chip = document.createElement("button");
                chip.type = "button";
                chip.className = "ols-chip";
                chip.textContent = text;
                chip.addEventListener("click", function () {
                    send(text);
                });
                quick.appendChild(chip);
            });
            els.body.appendChild(quick);
        }

        if (state.typing) {
            var typingRow = document.createElement("div");
            typingRow.className = "ols-row bot";
            var typingMini = document.createElement("div");
            typingMini.className = "ols-mini";
            typingMini.textContent = "O";
            var typingBubble = document.createElement("div");
            typingBubble.className = "ols-bubble ols-typing";
            typingBubble.innerHTML = "<i></i><i></i><i></i>";
            typingRow.appendChild(typingMini);
            typingRow.appendChild(typingBubble);
            els.body.appendChild(typingRow);
        }

        els.send.disabled = !!state.typing;
        scrollBottom();
    }

    function open() {
        state.open = true;
        state.lastSeenTs = Date.now();
        save();
        render();
        setTimeout(function () {
            if (els.input) {
                els.input.focus();
            }
        }, 60);
    }

    function close() {
        state.open = false;
        state.lastSeenTs = Date.now();
        save();
        render();
    }

    function restart() {
        state.messages = greeting();
        state.typing = false;
        state.lastSeenTs = Date.now();
        save();
        render();
        setTimeout(function () {
            if (els.input) {
                els.input.focus();
            }
        }, 60);
    }

    function send(rawText) {
        var text = (rawText || "").trim();
        if (!text || state.typing) {
            return;
        }
        state.messages.push({ role: "user", text: text, ts: Date.now() });
        state.typing = true;
        if (els.input) {
            els.input.value = "";
        }
        save();
        render();

        var payload = {
            page: location.pathname + location.search,
            messages: state.messages.map(function (message) {
                return {
                    role: message.role === "user" ? "user" : "assistant",
                    content: message.text,
                };
            }),
        };

        fetch(CHAT_URL, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "same-origin",
            body: JSON.stringify(payload),
        })
            .then(function (response) {
                if (!response.ok) {
                    throw new Error("HTTP " + response.status);
                }
                return response.json();
            })
            .then(function (data) {
                var reply =
                    data && typeof data.reply === "string" && data.reply.trim()
                        ? data.reply.trim()
                        : "Thanks for your message! Could you tell me a little " +
                          "more about what you need?";
                state.messages.push({
                    role: "assistant",
                    text: reply,
                    ts: Date.now(),
                });
            })
            .catch(function () {
                state.messages.push({
                    role: "assistant",
                    text:
                        "Sorry, I couldn't reach the server just now. " +
                        "Please try again in a moment.",
                    ts: Date.now(),
                });
            })
            .then(function () {
                state.typing = false;
                save();
                render();
            });
    }

    function ensureHost() {
        if (!host) {
            return;
        }
        if (!host.isConnected && document.body) {
            document.body.appendChild(host);
        }
    }

    function hideNativeLauncher() {
        // If a local website page also loaded Odoo's own livechat embed,
        // hide its floating launcher: this widget is the single entry point.
        try {
            if (document.getElementById("odoo-local-live-support-style")) {
                return;
            }
            var style = document.createElement("style");
            style.id = "odoo-local-live-support-style";
            style.textContent =
                ".o-livechat-root{display:none !important;}" +
                ".o-livechat-LivechatButton{display:none !important;}";
            (document.head || document.documentElement).appendChild(style);
        } catch (e) {
            /* keep page unaffected */
        }
    }

    function start() {
        if (document.getElementById(HOST_ID)) {
            return;
        }
        hideNativeLauncher();
        build();
        if (document.body) {
            document.body.appendChild(host);
        } else {
            document.addEventListener("DOMContentLoaded", function () {
                document.body.appendChild(host);
            });
        }
        render();
        // Keep the toggle alive even if another script rewrites the page body.
        setInterval(ensureHost, 2000);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", start);
    } else {
        start();
    }
})();
