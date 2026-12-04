// Vyapo browser chat. Same look as BKAI Vanika's chat page.
// The browser keeps only a random visitor token. The server keeps the conversation.
const POLL_MS = 4000;

const bizId = (window.location.pathname.split("/").filter(Boolean)[1] || "").toLowerCase();
const TOKEN_KEY = `vyapo_visitor_${bizId}`;
const LAST_KEY = `vyapo_last_msg_${bizId}`;
let token = localStorage.getItem(TOKEN_KEY) || null;
let lastId = Number(localStorage.getItem(LAST_KEY) || 0);
let config = null;
let sending = false;
let timer = null;
const seen = new Set();

window.addEventListener("DOMContentLoaded", async () => {
    document.getElementById("sendBtn").addEventListener("click", () => sendMessage());
    const input = document.getElementById("userInput");
    input.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendMessage(); }
    });
    input.addEventListener("input", () => autoResize(input));

    await loadConfig();
    if (token) await poll(true);
    if (!seen.size) { renderWelcome(); showSuggestions(); }
    timer = setInterval(() => poll(false), POLL_MS);
});

async function loadConfig() {
    try {
        const res = await fetch(`/chat/${bizId}/config`);
        if (!res.ok) throw new Error("not found");
        config = await res.json();
    } catch {
        config = { name: "Chat", welcome_message: "Hi there! How can we help you?", status_text: "online",
                   avatar_image_url: "", contact_phone: "", suggestion_chips: [], agent_name: "Assistant" };
    }
    document.title = `${config.name} Chat`;
    document.getElementById("biz-name").textContent = config.name;
    const status = String(config.status_text || "online");
    document.getElementById("biz-status").textContent = status.charAt(0).toUpperCase() + status.slice(1);
    const avatar = document.getElementById("biz-avatar");
    const mono = document.getElementById("biz-monogram");
    const hasPhoto = !!config.avatar_image_url;
    if (hasPhoto) { avatar.src = config.avatar_image_url; avatar.alt = config.name; }
    avatar.hidden = !hasPhoto;
    mono.textContent = monogram(config.name);
    mono.hidden = hasPhoto;
    const phone = String(config.contact_phone || "").replace(/[^\d+]/g, "");
    const call = document.getElementById("callBtn");
    call.hidden = !phone;
    if (phone) call.href = `tel:${phone}`;
}

function monogram(name) {
    const words = String(name || "").split(/\s+/).filter(Boolean);
    return words.length ? (words[0][0] + (words[1] ? words[1][0] : "")).toUpperCase() : "C";
}

function renderWelcome() {
    addMessage("bot", config.welcome_message);
}

function showSuggestions() {
    const box = document.getElementById("suggestions");
    const chips = Array.isArray(config.suggestion_chips) ? config.suggestion_chips : [];
    if (!chips.length) { box.style.display = "none"; return; }
    box.innerHTML = "";
    chips.forEach((text) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "option-card";
        b.innerHTML = '<span class="option-text"></span>';
        b.querySelector(".option-text").textContent = text;
        b.addEventListener("click", () => sendMessage(text));
        box.appendChild(b);
    });
    document.getElementById("chatMessages").appendChild(box);
    box.style.display = "";
    scrollToBottom();
}

function hideSuggestions() {
    document.getElementById("suggestions").style.display = "none";
}

async function sendMessage(override) {
    const input = document.getElementById("userInput");
    const text = (override ?? input.value).trim();
    if (!text || sending) return;
    sending = true;
    document.getElementById("sendBtn").disabled = true;
    hideSuggestions();
    if (override === undefined) { input.value = ""; autoResize(input); }
    try {
        const res = await fetch(`/chat/${bizId}/messages`, {
            method: "POST",
            headers: { "Content-Type": "application/json", ...(token ? { "X-Visitor-Token": token } : {}) },
            body: JSON.stringify({ text }),
        });
        if (res.status === 429) { addMessage("bot", "You are sending messages too fast. Please wait a moment."); return; }
        if (!res.ok) throw new Error("send failed");
        const data = await res.json();
        if (data.token && data.token !== token) {
            token = data.token;
            localStorage.setItem(TOKEN_KEY, token);
        }
        await poll(false);
    } catch {
        addMessage("bot", "Sorry, your message could not be sent. Please try again.");
    } finally {
        sending = false;
        document.getElementById("sendBtn").disabled = false;
        input.focus();
    }
}

// Shows the visitor's own messages and any reply, from the server's copy of the conversation.
async function poll(initial) {
    if (!token) return;
    try {
        const res = await fetch(`/chat/${bizId}/messages?after=${lastId}`, { headers: { "X-Visitor-Token": token } });
        if (res.status === 401) { localStorage.removeItem(TOKEN_KEY); token = null; return; }
        if (!res.ok) return;
        const { messages } = await res.json();
        messages.forEach((m) => {
            if (seen.has(m.id)) return;
            seen.add(m.id);
            lastId = Math.max(lastId, m.id);
            addMessage(m.role, m.content, m.created_at);
        });
        if (messages.length) {
            localStorage.setItem(LAST_KEY, String(lastId));
            hideSuggestions();
        }
    } catch { /* offline: the next poll tries again */ }
}

function addMessage(role, text, createdAt) {
    const wrap = document.createElement("div");
    wrap.className = `message ${role === "user" ? "user" : role === "agent" ? "agent" : "bot"}`;
    if (role === "agent") {
        const label = document.createElement("div");
        label.className = "agent-label";
        label.textContent = (config && config.agent_name) || "Team";
        wrap.appendChild(label);
    }
    const content = document.createElement("div");
    content.className = "msg-content";
    if (role === "user") content.textContent = text;
    else content.innerHTML = renderMarkdown(text);
    const meta = document.createElement("div");
    meta.className = "msg-meta";
    const time = document.createElement("span");
    time.className = "msg-time";
    const d = createdAt ? new Date(createdAt) : new Date();
    time.textContent = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
    meta.appendChild(time);
    wrap.appendChild(content);
    wrap.appendChild(meta);
    document.getElementById("chatMessages").appendChild(wrap);
    scrollToBottom();
}

function renderMarkdown(text) {
    const lines = escapeHtml(text).split("\n");
    const out = [];
    let inList = false;
    for (const raw of lines) {
        const line = raw.trim();
        if (/^[-*]\s+/.test(line)) {
            if (!inList) { out.push("<ul>"); inList = true; }
            out.push(`<li>${inline(line.replace(/^[-*]\s+/, ""))}</li>`);
        } else {
            if (inList) { out.push("</ul>"); inList = false; }
            out.push(line === "" ? "<br>" : `<p>${inline(line)}</p>`);
        }
    }
    if (inList) out.push("</ul>");
    return out.join("");
}

function inline(text) {
    return text
        .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
        .replace(/\*(.+?)\*/g, "<em>$1</em>")
        .replace(/(https?:\/\/[^\s<]+)/g, '<a href="$1" target="_blank" rel="noopener noreferrer">$1</a>');
}

function escapeHtml(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function autoResize(el) {
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 120) + "px";
}

function scrollToBottom() {
    const c = document.getElementById("chatMessages");
    c.scrollTop = c.scrollHeight;
    setTimeout(() => { c.scrollTop = c.scrollHeight; }, 50);
}
