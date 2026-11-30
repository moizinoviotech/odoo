/** Bootstrap-style dropdowns when mirroring odoo.com on another host. */
(function () {
    function closeAllDropdowns(except) {
        document.querySelectorAll(".dropdown-menu.show").forEach((menu) => {
            if (menu !== except) {
                menu.classList.remove("show");
            }
        });
        document.querySelectorAll('.dropdown-toggle[aria-expanded="true"]').forEach((btn) => {
            if (!except || !btn.closest(".dropdown")?.contains(except)) {
                btn.setAttribute("aria-expanded", "false");
            }
        });
    }

    function toggleDropdown(toggle) {
        const parent = toggle.closest(".dropdown") || toggle.parentElement;
        const menu = parent?.querySelector(":scope > .dropdown-menu, .dropdown-menu");
        if (!menu) {
            return;
        }
        const willOpen = !menu.classList.contains("show");
        closeAllDropdowns(willOpen ? menu : null);
        if (willOpen) {
            menu.classList.add("show");
            toggle.setAttribute("aria-expanded", "true");
        } else {
            menu.classList.remove("show");
            toggle.setAttribute("aria-expanded", "false");
        }
    }

    function initNavbar() {
        document.querySelectorAll(".o_menu_loading").forEach((el) => {
            el.classList.remove("o_menu_loading");
        });

        document.querySelectorAll('[data-bs-toggle="dropdown"], a.dropdown-toggle').forEach((toggle) => {
            if (toggle.dataset.odooNavBound) {
                return;
            }
            toggle.dataset.odooNavBound = "1";
            toggle.addEventListener("click", (event) => {
                if (toggle.getAttribute("href") === "#") {
                    event.preventDefault();
                }
                event.stopPropagation();
                toggleDropdown(toggle);
            });
        });

        const mobile = document.querySelector(".o_mobile_menu_toggle");
        if (mobile && !mobile.dataset.odooNavBound) {
            mobile.dataset.odooNavBound = "1";
            mobile.addEventListener("click", (event) => {
                event.preventDefault();
                const nav =
                    document.querySelector(".o_primary_nav") ||
                    document.querySelector("#top_menu") ||
                    document.querySelector(".top_menu");
                if (nav) {
                    nav.classList.toggle("o_mobile_nav_open");
                    nav.style.display = nav.classList.contains("o_mobile_nav_open") ? "block" : "";
                }
            });
        }

        document.addEventListener("click", (event) => {
            if (!event.target.closest(".dropdown")) {
                closeAllDropdowns(null);
            }
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initNavbar);
    } else {
        initNavbar();
    }
})();