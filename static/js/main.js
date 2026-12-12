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

// Chat page: send a question with fetch() and show the reply. Every message
// is inserted with textContent, never innerHTML, so replies and stored
// descriptions can't inject HTML.
const chatForm = document.querySelector("[data-chat-form]");
if (chatForm) {
    const chatList = document.querySelector("[data-chat-messages]");
    const chatInput = chatForm.querySelector("textarea");
    const chatSend = chatForm.querySelector("button[type='submit']");
    const chatUrl = chatForm.dataset.chatUrl;

    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const csrfToken = csrfMeta ? csrfMeta.content : "";

    const chatErrors = {
        400: "Please type a question.",
        401: "Your session has ended. Please sign in again.",
        403: "Please reload the page and try again.",
        413: "That message is too long. Please shorten it."
    };
    const actionErrors = {
        401: chatErrors[401],
        403: chatErrors[403],
        409: "This change was already handled.",
        410: "This change expired. Ask again to prepare it."
    };
    const actionFailed = "Couldn't save the change. Please try again.";
    const chatUnavailable =
        "The assistant is unavailable right now. Please try again in a minute.";

    // Every chat POST carries the CSRF token from the page's meta tag.
    function chatHeaders(json) {
        const headers = { "X-CSRF-Token": csrfToken };
        if (json) {
            headers["Content-Type"] = "application/json";
        }
        return headers;
    }

    function addText(parent, tag, className, text) {
        const node = document.createElement(tag);
        if (className) {
            node.className = className;
        }
        node.textContent = text;
        parent.appendChild(node);
        return node;
    }

    // "Expires in 10 minutes." from the card's expires_at (SQLite UTC time).
    function expiryLabel(expiresAt) {
        const expires = Date.parse(String(expiresAt).replace(" ", "T") + "Z");
        if (Number.isNaN(expires)) {
            return "Expires soon.";
        }
        const minutes = Math.max(1, Math.round((expires - Date.now()) / 60000));
        return "Expires in " + minutes + (minutes === 1 ? " minute." : " minutes.");
    }

    // Text for the card after Confirm / Cancel, from the response.
    function actionResult(response, data, isConfirm) {
        if (response.ok) {
            return isConfirm
                ? ["confirmed", data.message || "Saved."]
                : ["cancelled", "Cancelled. Nothing was changed."];
        }
        if (response.status === 409 && data.message) {
            return ["error", data.message];
        }
        return ["error", actionErrors[response.status] || actionFailed];
    }

    // A Confirm card for a prepared change. Built with textContent only.
    function renderActionCard(action) {
        const card = document.createElement("div");
        card.className = "chat-action";
        card.setAttribute("role", "group");
        card.setAttribute("aria-label", action.title);
        addText(card, "p", "chat-action-title", action.title);

        const list = document.createElement("dl");
        list.className = "chat-action-fields";
        action.fields.forEach(function (field) {
            addText(list, "dt", "", field.label);
            const value = document.createElement("dd");
            if (field.old !== null) {
                addText(value, "span", "chat-action-old", field.old);
            }
            addText(value, "span", "chat-action-new", field.new);
            list.appendChild(value);
        });
        card.appendChild(list);
        addText(card, "p", "chat-action-expiry", expiryLabel(action.expires_at));

        const buttons = document.createElement("div");
        buttons.className = "chat-action-buttons";
        const confirm = addText(buttons, "button", "chat-action-confirm", "Confirm");
        const cancel = addText(buttons, "button", "chat-action-cancel", "Cancel");
        confirm.type = "button";
        cancel.type = "button";
        card.appendChild(buttons);

        function finish(state, text) {
            card.classList.add("chat-action--" + state);
            addText(card, "p", "chat-action-status", text);
            chatList.scrollTop = chatList.scrollHeight;
        }

        function send(url, isConfirm) {
            confirm.disabled = true;
            cancel.disabled = true;
            fetch(url, { method: "POST", headers: chatHeaders(false) })
                .then(function (response) {
                    return response.json().catch(function () {
                        return {};
                    }).then(function (data) {
                        const result = actionResult(response, data, isConfirm);
                        finish(result[0], result[1]);
                    });
                })
                .catch(function () {
                    finish("error", actionFailed);
                });
        }

        confirm.addEventListener("click", function () {
            send(action.confirm_url, true);
        });
        cancel.addEventListener("click", function () {
            send(action.cancel_url, false);
        });

        chatList.appendChild(card);
        chatList.scrollTop = chatList.scrollHeight;
    }

    function addBubble(role, text) {
        const bubble = document.createElement("div");
        bubble.className = "chat-bubble chat-bubble--" + role;
        bubble.textContent = text;
        chatList.appendChild(bubble);
        chatList.scrollTop = chatList.scrollHeight;
        return bubble;
    }

    function setBusy(busy) {
        chatInput.disabled = busy;
        chatSend.disabled = busy;
    }

    chatForm.addEventListener("submit", function (event) {
        event.preventDefault();
        const message = chatInput.value.trim();
        if (!message || chatSend.disabled) {
            return;
        }

        addBubble("user", message);
        chatInput.value = "";
        setBusy(true);
        const pending = addBubble("assistant", "Thinking…");
        pending.classList.add("chat-bubble--pending");

        function showError(text) {
            pending.className = "chat-bubble chat-bubble--error";
            pending.textContent = text;
        }

        fetch(chatUrl, {
            method: "POST",
            headers: chatHeaders(true),
            body: JSON.stringify({ message: message })
        })
            .then(function (response) {
                if (!response.ok) {
                    showError(chatErrors[response.status] || chatUnavailable);
                    return;
                }
                return response.json().then(function (data) {
                    pending.classList.remove("chat-bubble--pending");
                    pending.textContent = data.reply;
                    if (data.action) {
                        renderActionCard(data.action);
                    }
                });
            })
            .catch(function () {
                showError(chatUnavailable);
            })
            .finally(function () {
                setBusy(false);
                chatList.scrollTop = chatList.scrollHeight;
                chatInput.focus();
            });
    });

    // Enter sends; Shift+Enter adds a new line.
    chatInput.addEventListener("keydown", function (event) {
        if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            chatForm.requestSubmit();
        }
    });

    document.querySelectorAll("[data-chat-example]").forEach(function (button) {
        button.addEventListener("click", function () {
            chatInput.value = button.textContent.trim();
            chatInput.focus();
        });
    });
}
