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

    // Limits (Step 14): the server enforces them; this only helps the user.
    // chat.html always renders both data attributes; the fallbacks only keep
    // the counter readable if one were missing.
    const messageMax = Number(chatForm.dataset.messageMax) || 500;
    const dailyLimit = Number(chatForm.dataset.dailyLimit) || 0;
    const chatCounter = chatForm.querySelector("[data-chat-counter]");
    const messagesLeft = chatForm.querySelector("[data-messages-left]");
    const limitNotice = document.querySelector("[data-limit-notice]");
    // Set once the daily limit is reached, so setBusy(false) keeps the form off.
    let limitReached = "limitReached" in chatForm.dataset;

    const chatErrors = {
        400: "Please type a question.",
        401: "Your session has ended. Please sign in again.",
        403: "Please reload the page and try again.",
        413: "That message is too long. Keep it under " + messageMax + " characters."
    };
    // 429 bodies say which limit was hit.
    const limitErrors = {
        daily_limit: "You've reached today's message limit.",
        busy: "Please wait for the reply to your last message.",
        // Step 16: Groq's own rate limits, not the user's daily limit.
        rate_limited: "The assistant is busy right now. Please try again in a minute."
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
        chatInput.disabled = busy || limitReached;
        chatSend.disabled = busy || limitReached;
    }

    function updateCounter() {
        if (!chatCounter) {
            return;
        }
        // UTF-16 units, like maxlength; the server counts characters, so an
        // emoji-heavy message is stopped here slightly early, never late.
        const length = chatInput.value.length;
        chatCounter.textContent = length + " / " + messageMax;
        chatCounter.classList.toggle("chat-counter--near", length >= messageMax * 0.9);
    }

    function showMessagesLeft(left) {
        if (messagesLeft) {
            messagesLeft.textContent =
                left + " of " + dailyLimit + " messages left today";
        }
        if (left <= 0) {
            limitReached = true;
            setBusy(false);
            if (limitNotice) {
                limitNotice.hidden = false;
            }
        }
    }

    // Saved chats (Step 13): the open thread's id lives on the form.
    const threadList = document.querySelector("[data-thread-list]");
    const deleteFailed = "Couldn't delete the chat. Please try again.";

    function currentThreadId() {
        const id = parseInt(chatForm.dataset.threadId, 10);
        return Number.isNaN(id) ? null : id;
    }

    function findThreadItem(id) {
        if (!threadList) {
            return null;
        }
        return threadList.querySelector(
            '[data-thread-item][data-thread-id="' + String(id) + '"]'
        );
    }

    // A sidebar entry for a new thread, built with textContent only.
    function buildThreadItem(data) {
        const item = document.createElement("li");
        item.className = "chat-thread";
        item.setAttribute("data-thread-item", "");
        item.dataset.threadId = String(data.thread_id);

        const link = document.createElement("a");
        link.className = "chat-thread-link";
        link.href = data.thread_url;
        link.setAttribute("aria-current", "page");
        addText(link, "span", "chat-thread-title", data.thread_title);
        addText(link, "span", "chat-thread-date", "Today");
        item.appendChild(link);

        const remove = addText(item, "button", "chat-thread-delete", "Delete");
        remove.type = "button";
        remove.dataset.deleteUrl = data.thread_delete_url;
        remove.setAttribute("aria-label", "Delete chat: " + data.thread_title);
        return item;
    }

    function showThreadsEmpty() {
        if (!threadList || threadList.children.length) {
            return;
        }
        const empty = document.createElement("p");
        empty.className = "chat-threads-empty";
        empty.setAttribute("data-thread-empty", "");
        empty.textContent = "No saved chats yet.";
        threadList.after(empty);
    }

    // After a reply: remember a new thread, or move the open one to the top.
    function noteThread(data) {
        if (!threadList || !data.thread_id) {
            return;
        }
        if (currentThreadId() === null) {
            chatForm.dataset.threadId = String(data.thread_id);
            if (data.thread_url) {
                window.history.replaceState(null, "", data.thread_url);
            }
            const examples = document.querySelector("[data-example-list]");
            if (examples) {
                examples.remove();
            }
            const empty = document.querySelector("[data-thread-empty]");
            if (empty) {
                empty.remove();
            }
            threadList.prepend(buildThreadItem(data));
            return;
        }
        const item = findThreadItem(data.thread_id);
        if (item) {
            threadList.prepend(item);
        }
    }

    function deleteThread(button) {
        const item = button.closest("[data-thread-item]");
        const old = item.querySelector(".chat-thread-error");
        if (old) {
            old.remove();
        }
        button.disabled = true;
        fetch(button.dataset.deleteUrl, { method: "POST", headers: chatHeaders(false) })
            .then(function (response) {
                return response.json().catch(function () {
                    return {};
                }).then(function (data) {
                    if (!response.ok) {
                        const known = response.status === 401 || response.status === 403;
                        const failure = new Error("delete failed");
                        failure.userMessage = known ? chatErrors[response.status] : deleteFailed;
                        throw failure;
                    }
                    const isOpen = item.dataset.threadId === String(currentThreadId());
                    if (isOpen) {
                        window.location.assign(data.chat_url);
                        return;
                    }
                    item.remove();
                    showThreadsEmpty();
                });
            })
            .catch(function (error) {
                button.disabled = false;
                const text = (error && error.userMessage) || deleteFailed;
                addText(item, "p", "chat-thread-error", text);
            });
    }

    if (threadList) {
        threadList.addEventListener("click", function (event) {
            const button = event.target.closest(".chat-thread-delete");
            if (button && !button.disabled) {
                deleteThread(button);
            }
        });
    }

    // A reopened thread starts scrolled to its latest message.
    if (chatList.children.length) {
        chatList.scrollTop = chatList.scrollHeight;
    }

    chatForm.addEventListener("submit", function (event) {
        event.preventDefault();
        const message = chatInput.value.trim();
        if (!message || chatSend.disabled) {
            return;
        }

        addBubble("user", message);
        chatInput.value = "";
        updateCounter();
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
            body: JSON.stringify({ message: message, thread_id: currentThreadId() })
        })
            .then(function (response) {
                if (response.status === 429) {
                    return response.json().catch(function () {
                        return {};
                    }).then(function (body) {
                        // An unknown 429 body is treated as the daily limit.
                        const kind = Object.prototype.hasOwnProperty.call(limitErrors, body.error)
                            ? body.error
                            : "daily_limit";
                        showError(limitErrors[kind]);
                        if (kind === "daily_limit") {
                            showMessagesLeft(0);
                        } else if (kind === "rate_limited" && !chatInput.value) {
                            // Give the text back so it can be sent again.
                            chatInput.value = message;
                            updateCounter();
                        }
                    });
                }
                if (!response.ok) {
                    showError(chatErrors[response.status] || chatUnavailable);
                    return;
                }
                return response.json().then(function (data) {
                    pending.classList.remove("chat-bubble--pending");
                    pending.textContent = data.reply;
                    noteThread(data);
                    if (typeof data.messages_left === "number") {
                        showMessagesLeft(data.messages_left);
                    }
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

    chatInput.addEventListener("input", updateCounter);

    document.querySelectorAll("[data-chat-example]").forEach(function (button) {
        button.addEventListener("click", function () {
            chatInput.value = button.textContent.trim();
            updateCounter();
            chatInput.focus();
        });
    });
}
