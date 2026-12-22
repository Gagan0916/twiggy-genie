"use strict";
const $ = (s) => document.querySelector(s);
const icons = {
  spark: "M10 3Q11 12 20 13Q11 14 10 23Q9 14 1 13Q9 12 10 3ZM19 1Q19 5 23 5Q19 6 19 10Q18 6 14 5Q18 5 19 1Z",
  pin: "M20 10C20 16 12 22 12 22S4 16 4 10a8 8 0 1 1 16 0M15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  down: "m6 9 6 6 6-6",
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2",
  user: "M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21v-2a8 5 0 0 1 16 0v2",
  bag: "M4 7h16l1 14H3L4 7zm4 3V6a4 4 0 0 1 8 0v4",
  x: "m5 5 14 14M19 5 5 19",
  diagonal: "M5 19 18 6M6 6h12v12",
  up: "M12 20V4m-7 7 7-7 7 7",
  shuffle: "M3 6h2c6 0 7 12 13 12h3m-3-3 3 3-3 3M3 18h2q2 0 4-3m5-6q2-3 4-3h3m-3-3 3 3-3 3",
  shield: "M12 2 3 6v5q0 7 9 11 9-4 9-11V6L12 2M8 12l3 3 5-6",
  wallet: "M4 6 17 2v4M5 6h15v15H5q-3 0-3-3V8q0-2 3-2M22 11h-6a2 2 0 0 0 0 5h6z",
  leaf: "M21 3C13 8 4 1 4 13Q4 21 12 20Q22 20 21 3M2 22l12-11",
  mic: "M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0V5M5 11v1a7 7 0 0 0 14 0v-1m-7 8v3",
  mute: "M3 9h4l6-5v16l-6-5H3zM17 10l5 5m0-5-5 5",
  sound: "M3 9h4l6-5v16l-6-5H3zM17 8q4 4 0 8m3-11q6 7 0 14",
};
const icon = (name) => `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${icons[name]}"/></svg>`;
document.querySelectorAll("[data-icon]").forEach((el) => (el.innerHTML = icon(el.dataset.icon)));
const esc = (s) =>
  String(s).replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const diets = { veg: "Vegetarian", jain: "Jain", eggetarian: "Eggetarian", nonveg: "Non-vegetarian" };
const cities = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const qty = (c) => c.items.reduce((n, i) => n + i.quantity, 0);
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const modal = $("#modal"),
  feed = $("#feed"),
  input = $("#input"),
  conversation = $("#conversation");
let token = sessionStorage.getItem("twiggy"),
  profile,
  email,
  cart,
  noticeTimer,
  busy = false,
  sound = false;
let statuses = new Map(),
  listening = false;
function notify(text) {
  clearTimeout(noticeTimer);
  $("#notice").textContent = text;
  $("#notice").hidden = false;
  noticeTimer = setTimeout(() => ($("#notice").hidden = true), 4500);
}
const headers = () => ({ Authorization: "Bearer " + token, "Content-Type": "application/json" });
async function request(path, method, body) {
  const res = await fetch("/api/" + path, { headers: headers(), method, body: JSON.stringify(body) });
  if (res.status === 401 && token && sessionStorage.getItem("twiggy") === token) {
    sessionStorage.setItem("twiggy-expired", "1");
    token = null;
    saveToken(null);
    throw Error("Session expired.");
  }
  return res;
}
async function api(path, method = "GET", body) {
  const res = await request(path, method, body);
  const data = await res.json();
  if (!res.ok) throw Error(data.detail || "Could not complete that request.");
  return data;
}
async function stream(path, method, body, callback) {
  const res = await request(path, method, body);
  if (!res.ok) throw Error((await res.json()).detail);
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  try {
    let buf = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += value;
      const blocks = buf.split("\n\n");
      buf = blocks.pop();
      for (const block of blocks) {
        if (!block.startsWith("event: ")) continue;
        const [kind, data] = block.slice(7).split("\ndata: ");
        await callback(kind, JSON.parse(data));
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
function cartView(c) {
  cart = c;
  $("#badge").textContent = $("#count").textContent = qty(c);
  $("#clear").hidden = !c.items.length;
  $("#cart").innerHTML = c.items.length
    ? `<div><h3>${esc(c.restaurant_name)}</h3><p>${c.eta_minutes} min · ${esc(c.city)}</p></div>` +
      c.items
        .map(
          (
            i,
          ) => `<div class="line"><div class="row"><strong>${esc(i.name)}</strong><b>₹${i.subtotal}</b></div>
   <small>Spice ${i.spice_level}/5 · ${i.allergens.length ? "Contains " + esc(i.allergens.join(", ")) : "No listed allergens"}</small>
   <div class="row"><div class="qty"><button aria-label="Decrease quantity" data-item="${esc(i.id)}" data-n="${i.quantity - 1}">−</button>${i.quantity}<button aria-label="Increase quantity" data-item="${esc(i.id)}" data-n="${i.quantity + 1}">+</button></div><small>₹${i.price} each</small></div></div>`,
        )
        .join("") +
      `<div class="row"><h3>Total</h3><h2>₹${c.total}</h2></div><button class="primary" data-prompt="Review cart">Review cart</button>`
    : '<div class="empty"><img src="/static/bag.svg" alt=""><h3>Your cart is empty</h3><p>Tell Genie what sounds good.<br>Your picks will appear here.</p></div>';
}
function info(data) {
  profile = data.profile;
  email = data.email;
  $("#diet").textContent = diets[profile.diet];
  $("#budget").textContent = "₹" + profile.budget;
  $("#city").textContent = profile.city;
  $("#allergy").textContent = profile.allergens.join(", ").replaceAll("_", " ") || "None set";
  $("#account").textContent = email ? email.split("@")[0] : "Sign in";
}
function clearActions() {
  document.querySelectorAll(".actions").forEach((el) => el.remove());
}
function add(tag, cls, parent, content) {
  const el = document.createElement(tag);
  el.className = cls;
  parent.append(el);
  if (content) el.textContent = content;
  return el;
}
function bottom() {
  feed.scrollTop = feed.scrollHeight;
}
function live(text) {
  $("#welcome").hidden = true;
  add("div", "live", conversation, text);
  bottom();
}
async function watch() {
  let first = true;
  for (;;) {
    try {
      await stream("events", "GET", undefined, async (kind, data) => {
        if (kind !== "state") return;
        if (data.revision !== cart.revision) {
          if (!busy) clearActions();
          cartView(await api("cart"));
          info(await api("profile"));
        }
        for (const order of data.orders) {
          const active = !["CANCELLED", "DELIVERED"].includes(order.status);
          if (statuses.get(order.id) !== order.status && (!first || active)) {
            live("Order " + order.id.slice(-6) + " · " + order.status.toLowerCase().replaceAll("_", " "));
          }
        }
        statuses = new Map(data.orders.map(({ id, status }) => [id, status]));
        first = false;
      });
    } catch {
      await pause(4000);
    }
    await pause(1200);
  }
}
function panel(open) {
  $("#panel").classList.toggle("open", open);
  $("#scrim").hidden = !open;
}
function speak(text) {
  if (!sound || !window.speechSynthesis) return;
  speechSynthesis.cancel();
  const msg = new SpeechSynthesisUtterance(text);
  msg.lang = "en-IN";
  speechSynthesis.speak(msg);
}
async function ask(text) {
  if (!cart) return notify("Please wait for your cart to load.");
  if (busy || !text.trim()) return;
  busy = true;
  panel(false);
  modal.close();
  $("#welcome").hidden = true;
  $("#send").disabled = true;
  input.value = "";
  input.rows = 1;
  clearActions();
  add("div", "user", conversation, text);
  const reply = add("div", "reply", conversation);
  reply.innerHTML =
    '<img alt="Genie" src="/static/genie.svg"><div><details><summary>Checking…</summary><div class="trace"></div></details><p></p><div class="actions"></div></div>';
  const p = reply.querySelector("p"),
    trace = reply.querySelector(".trace"),
    actions = reply.querySelector(".actions"),
    summary = reply.querySelector("summary");
  let calls = 0,
    complete = false;
  bottom();
  try {
    await stream("chat", "POST", { text }, (kind, data) => {
      if (kind === "tool") {
        summary.textContent = data.name.replaceAll("_", " ") + "…";
        const values = Object.entries(data.arguments).filter(
          ([key, value]) => value != null && String(value) !== "" && key !== "expected_revision",
        );
        add(
          "code",
          "",
          trace,
          data.name +
            (values.length
              ? " · " + values.map(([key, value]) => key.replaceAll("_", " ") + " " + value).join(", ")
              : ""),
        );
        calls++;
      }
      if (kind === "result") {
        const { name, ...output } = data;
        const details = Object.entries(output).map(([key, value]) => {
          if (key === "error") return value;
          if (key === "total") return "₹" + value;
          if (key === "requires_second_confirmation")
            return value ? "Second confirmation required" : "Preview ready";
          if (typeof value === "number") return value + " " + key;
          return value;
        });
        add("span", "", trace, details.join(" · ") || "Done");
      }
      if (kind === "error") throw Error(data);
      if (kind === "delta") {
        p.textContent += data;
      }
      if (kind === "done") {
        complete = true;
        p.textContent = data.text;
        if (["preview", "reconfirm"].includes(data.kind)) {
          actions.innerHTML = `<button class="primary" data-prompt="Yes">${data.kind === "preview" && data.cart.total > 2000 ? "Yes, continue" : "Yes, place order"}</button><button class="secondary" data-prompt="No">No, keep editing</button>`;
        }
        if (data.kind === "placed" || data.kind === "tracking") {
          actions.innerHTML = '<button class="secondary" data-action="orders">View orders</button>';
        }
        if (data.options)
          actions.innerHTML = data.options
            .map(
              (d, j) =>
                `<button class="option" data-prompt="Option ${j + 1}"><span>${esc(d.name)}<small>${esc(d.restaurant_name)} · ${d.eta_minutes} min · ★ ${d.rating}</small></span><b>₹${d.price * data.quantity}</b></button>`,
            )
            .join("");
        try {
          speak(data.text);
        } catch {
          notify("Read aloud is unavailable.");
        }
      }
      bottom();
    });
    if (!complete) throw Error("Connection interrupted. Check your cart before trying again.");
  } catch (err) {
    p.textContent = err.message;
  } finally {
    summary.textContent = calls + " tool call" + (calls === 1 ? "" : "s");
    if (!calls) summary.parentElement.hidden = true;
    try {
      cartView(await api("cart"));
    } catch {
      notify("Could not refresh the cart. Reload to reconnect.");
    }
    busy = false;
    $("#send").disabled = false;
    bottom();
  }
}
function dialog(title, html) {
  $("#title").textContent = title;
  $("#problem").textContent = "";
  $("#body").innerHTML = html;
  if (!modal.open) modal.showModal();
}
const options = (obj, val) =>
  Object.entries(obj)
    .map(([k, v]) => `<option value="${esc(k)}" ${k === val ? "selected" : ""}>${esc(v)}</option>`)
    .join("");
function profileForm() {
  dialog(
    "Delivery & preferences",
    `<form id="prefs">
 <label>Delivery address<input name="address" required maxlength="200" value="${esc(profile.address)}"></label>
 <div class="row"><label>City<select name="city">${options(Object.fromEntries(cities.map((c) => [c, c])), profile.city)}</select></label>
 <label>Budget (₹)<input name="budget" type="number" min="1" max="100000" required value="${profile.budget}"></label></div>
 <label>Diet<select name="diet">${options(diets, profile.diet)}</select></label>
 <label>Allergens, separated by commas<input name="allergens" placeholder="e.g. peanut, dairy" value="${esc(profile.allergens.join(", "))}"></label>
 <p>Menu labels cover peanut, tree nut, soy, egg, gluten, dairy and shellfish. Other exclusions block ordering.</p>
 <details><summary>Delivery coordinates (optional)</summary>
 <div class="row"><label>Latitude<input type="number" min="-90" max="90" step="any" name="lat" value="${profile.lat ?? ""}"></label><label>Longitude<input type="number" min="-180" max="180" step="any" name="lng" value="${profile.lng ?? ""}"></label></div>
 <p>Without a pin, ETA uses your city centre.</p></details>
 ${cart.items.length ? "<p>Saving preferences clears the current cart and checkout.</p>" : ""}
 <button class="primary">Save preferences</button></form>`,
  );
}
function account(create = false) {
  if (email)
    return dialog(
      "My account",
      `<p>${esc(email)}</p><button data-action="profile" class="secondary">Edit profile</button><button data-action="logout" class="primary">Sign out</button>`,
    );
  dialog(
    create ? "Create an account" : "Sign in",
    `<p>${create ? "Use your current food preferences." : "Sign in to access your previous orders."} Guest carts stay separate.</p>
 <form id="auth" data-mode="${create ? "signup" : "login"}"><label>Email<input name="email" type="email" autocomplete="email" required></label>
 <label>Password<input type="password" name="password" autocomplete="${create ? "new" : "current"}-password" minlength="10" maxlength="128" placeholder="At least 10 characters" required></label>
 <button class="primary">${create ? "Create account" : "Sign in"}</button></form>
 <button class="link" data-action="${create ? "account" : "signup"}">${create ? "Already have an account? Sign in" : "Create an account"}</button>`,
  );
}
async function orders() {
  const rows = await api("orders");
  dialog(
    "My orders",
    rows.length
      ? rows
          .map(
            (
              o,
            ) => `<div class="order"><small>${esc(o.order_id)} · ${esc(o.status.replaceAll("_", " "))}</small>
 <b>${esc(o.cart.restaurant_name)} · ₹${o.cart.total}</b><p>${esc(o.cart.items.map((i) => i.quantity + " × " + i.name).join(", "))}</p>
 <div class="row"><button class="secondary" data-prompt="Track ${esc(o.order_id)}">Track</button>${["PLACED", "ACCEPTED"].includes(o.status) ? `<button class="link" data-prompt="Cancel order ${esc(o.order_id)}">Cancel order</button>` : o.status === "DELIVERED" ? `<button class="link" data-prompt="Reorder ${esc(o.order_id)}">Order again</button>` : ""}</div></div>`,
          )
          .join("")
      : "<p>No orders yet. Your first confirmed order will appear here.</p>",
  );
}
function saveToken(value) {
  if (value) sessionStorage.setItem("twiggy", value);
  else sessionStorage.removeItem("twiggy");
  location.reload();
}
document.addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-action],[data-item],[data-prompt]");
  if (!btn) return;
  if (!cart) return notify("Please wait for your cart to load.");
  const { action, item, prompt, n } = btn.dataset;
  try {
    if (prompt) return await ask(prompt);
    if (item) {
      if (busy) return;
      cartView(
        await api("cart", "POST", {
          dish_id: item,
          quantity: Number(n),
          mode: "set",
          expected_revision: cart.revision,
        }),
      );
      clearActions();
      return;
    }
    switch (action) {
      case "profile":
        profileForm();
        break;
      case "orders":
        await orders();
        break;
      case "signup":
        account(true);
        break;
      case "account":
        account();
        break;
      case "logout":
        await api("logout", "POST");
        saveToken(null);
        break;
      case "close":
        modal.close();
        break;
      case "cart":
        panel(true);
        break;
      case "closeCart":
        panel(false);
        break;
      case "clear":
        if (!busy) {
          cartView(await api("cart", "DELETE"));
          clearActions();
          notify("Cart cleared.");
        }
        break;
    }
  } catch (err) {
    notify(err.message);
  }
});
document.addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  if (form.id === "chatForm") return await ask(input.value.trim());
  const data = Object.fromEntries(new FormData(form));
  const submit = form.querySelector("button.primary");
  submit.disabled = true;
  try {
    if (form.id === "prefs") {
      data.allergens = data.allergens
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      for (const k of ["budget", "lat", "lng"]) data[k] = data[k] === "" ? null : Number(data[k]);
      cartView(await api("profile", "PUT", data));
      info(await api("profile"));
      modal.close();
      panel(false);
      clearActions();
      notify("Preferences saved.");
    }
    if (form.id === "auth") {
      if (form.dataset.mode === "signup") data.profile = profile;
      saveToken((await api(form.dataset.mode, "POST", data)).token);
    }
  } catch (err) {
    $("#problem").textContent = err.message;
  } finally {
    submit.disabled = false;
  }
});
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("#chatForm").requestSubmit();
  }
});
input.addEventListener("input", () => {
  input.rows = 1;
  input.rows = Math.min(4, Math.max(1, Math.ceil((input.scrollHeight - 12) / 24)));
});
$("#sound").onclick = () => {
  if (!window.speechSynthesis) return notify("Read aloud is unavailable in this browser.");
  sound = !sound;
  $("#sound").innerHTML = icon(sound ? "sound" : "mute");
  if (!sound) speechSynthesis.cancel();
  notify(sound ? "Read aloud on" : "Read aloud off");
};
const Voice = window.SpeechRecognition || window.webkitSpeechRecognition;
$("#mic").onclick = () => {
  if (!Voice) return notify("Voice input is unavailable in this browser. You can type instead.");
  if (listening) return;
  let r;
  try {
    r = new Voice();
  } catch {
    return notify("Voice input is unavailable. You can type instead.");
  }
  r.lang = "en-IN";
  r.onstart = () => {
    listening = true;
    $("#mic").classList.add("on");
    notify("Listening…");
  };
  r.onend = () => {
    listening = false;
    $("#mic").classList.remove("on");
  };
  r.onresult = (e) => {
    input.value = e.results[0][0].transcript;
    input.focus();
    notify("Check your words, then press send.");
  };
  r.onerror = () => {
    r.onend();
    notify("Could not hear you. Check your microphone permission.");
  };
  try {
    listening = true;
    r.start();
  } catch {
    r.onend();
    notify("Voice input could not start. You can type instead.");
  }
};
async function start() {
  const hour = Number(
    new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", hourCycle: "h23" }).format(
      new Date(),
    ),
  );
  const meal =
    hour >= 5 && hour < 11
      ? "breakfast"
      : hour >= 11 && hour < 16
        ? "lunch"
        : hour >= 16 && hour < 19
          ? "snack"
          : "dinner";
  $("#surprise").dataset.prompt = "Suggest a " + meal;
  $("#surprise span").textContent = "Surprise me for " + meal;
  if (!token) {
    token = (await api("eval/token", "POST", { diet: "veg", city: "Bengaluru", allergens: [], budget: 500 }))
      .token;
    sessionStorage.setItem("twiggy", token);
  }
  info(await api("profile"));
  if (sessionStorage.getItem("twiggy-expired")) {
    sessionStorage.removeItem("twiggy-expired");
    notify("Your session expired. You’re now browsing as a guest. Sign in to resume.");
  }
  cartView(await api("cart"));
  if (cart.items.length) live("Welcome back. Review your cart to continue.");
  watch();
}
start().catch((err) => notify(err.message));
