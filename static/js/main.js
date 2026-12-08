// main.js — students will add JavaScript here as features are built

// Navbar account menu: the <details> element opens and closes on its own
// (so it works without JS). This only adds closing on an outside click
// and on Escape.
document.querySelectorAll("[data-account-menu]").forEach(function (menu) {
    document.addEventListener("click", function (event) {
        if (menu.open && !menu.contains(event.target)) {
            menu.open = false;
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && menu.open) {
            menu.open = false;
            menu.querySelector("summary").focus();
        }
    });
});
