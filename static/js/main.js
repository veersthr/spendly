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

    const chatErrors = {
        400: "Please type a question.",
        401: "Your session has ended. Please sign in again.",
        413: "That message is too long. Please shorten it."
    };
    const chatUnavailable =
        "The assistant is unavailable right now. Please try again in a minute.";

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
            headers: { "Content-Type": "application/json" },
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
