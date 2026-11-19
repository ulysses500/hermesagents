/* First-run setup prompt.
 *
 * Injected into web_dist/index.html by the Dockerfile. Hermes' SPA has no
 * on-load hook and plugins may only add tabs, so this is plain DOM code on top
 * of the shell. It talks to the bundled "onboarding" plugin at
 * /api/plugins/onboarding/ and disappears once both values are configured.
 */
(function () {
  "use strict";

  var API = "/api/plugins/onboarding";
  var DISMISSED_KEY = "hermes-setup-dismissed";
  var MIN_PASSWORD = 4;

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function field(labelText, input, hint) {
    var wrap = el("div", "hs-field");
    var label = el("label", "hs-label", labelText);
    label.setAttribute("for", input.id);
    wrap.appendChild(label);
    wrap.appendChild(input);
    if (hint) wrap.appendChild(el("p", "hs-hint", hint));
    return wrap;
  }

  function textInput(id, type, placeholder) {
    var input = document.createElement("input");
    input.id = id;
    input.type = type;
    input.className = "hs-input";
    input.autocomplete = type === "password" ? "new-password" : "off";
    input.spellcheck = false;
    if (placeholder) input.placeholder = placeholder;
    return input;
  }

  function build(status) {
    var managed = !!status.auth_managed_by_env;
    // The prompt only carries the values that are actually missing. A key that
    // is already set is not re-asked, and a login that is already configured
    // (or pinned by .env) is not offered again.
    var keyNeeded = !status.model_key_set;
    var loginNeeded = !managed && !!status.password_is_default;
    var overlay = el("div", "hs-overlay");
    overlay.id = "hs-overlay";

    var card = el("div", "hs-card");
    card.setAttribute("role", "dialog");
    card.setAttribute("aria-modal", "true");
    card.setAttribute("aria-labelledby", "hs-title");

    card.appendChild(el("h2", "hs-title", "Finish setting up"));
    card.appendChild(
      el(
        "p",
        "hs-subtitle",
        keyNeeded && loginNeeded
          ? "Two values make this container useful. Both are stored inside the " +
            "Docker volume, not in the repository."
          : keyNeeded
            ? "The dashboard login is already configured. Add the model key so " +
              "the agent can answer."
            : "The model key is already set. Choose a dashboard username and " +
              "password."
      )
    );

    var form = el("form", "hs-form");
    var keyInput = null;
    var userInput = null;
    var passInput = null;

    if (keyNeeded) {
      keyInput = textInput("hs-model-key", "password", "sk-…");
      var keyHint =
        "Saved to " + status.env_path + " as " + status.model_key_name + ". " +
        "Get a key at deepinfra.com/dash/api_keys.";
      form.appendChild(field("Model API key", keyInput, keyHint));
    }

    if (loginNeeded) {
      userInput = textInput("hs-username", "text", "admin");
      userInput.value = status.username || "admin";
      passInput = textInput("hs-password", "password", "••••••••");

      var group = el("fieldset", "hs-group");
      group.appendChild(el("legend", "hs-legend", "Dashboard login"));
      group.appendChild(field("Username", userInput, null));
      group.appendChild(
        field(
          "Password",
          passInput,
          "Saved to " + status.config_path + " → dashboard.basic_auth, as a " +
            "scrypt hash. The dashboard restarts to apply it."
        )
      );
      form.appendChild(group);
    }

    var error = el("p", "hs-error");
    error.style.display = "none";

    var actions = el("div", "hs-actions");
    var later = el("button", "hs-btn hs-btn-ghost", "Later");
    later.type = "button";
    var save = el("button", "hs-btn hs-btn-primary", "Save");
    save.type = "submit";
    actions.appendChild(later);
    actions.appendChild(save);

    form.appendChild(error);
    form.appendChild(actions);
    card.appendChild(form);
    overlay.appendChild(card);
    document.body.appendChild(overlay);
    (keyInput || userInput || passInput).focus();

    function fail(message) {
      error.textContent = message;
      error.style.display = "block";
    }

    later.addEventListener("click", function () {
      try {
        sessionStorage.setItem(DISMISSED_KEY, "1");
      } catch (e) {
        /* private mode */
      }
      overlay.remove();
    });

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      error.style.display = "none";

      var payload = {};
      var key = keyInput ? keyInput.value.trim() : "";
      var username = userInput ? userInput.value.trim() : "";
      var password = passInput ? passInput.value : "";

      if (key) payload.model_key = key;
      if (username && username !== status.username) payload.username = username;
      if (password) {
        if (password.length < MIN_PASSWORD) {
          fail("Use at least " + MIN_PASSWORD + " characters for the password.");
          return;
        }
        payload.password = password;
      }

      if (!payload.model_key && !payload.password && !payload.username) {
        fail("Fill in the fields above first.");
        return;
      }

      save.disabled = true;
      save.textContent = "Saving…";

      fetch(API + "/save", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(payload),
      })
        .then(function (res) {
          if (!res.ok) throw new Error("Save failed (" + res.status + ")");
          return res.json();
        })
        .then(function (data) {
          if (data.errors && data.errors.length) {
            throw new Error(data.errors.join("; "));
          }
          if (data.restarting) {
            waitForRestart(overlay, card);
            return;
          }
          card.innerHTML = "";
          card.appendChild(el("h2", "hs-title", "Saved"));
          card.appendChild(
            el("p", "hs-subtitle", (data.written || []).join(" · ") || "Nothing to change.")
          );
          setTimeout(function () {
            overlay.remove();
          }, 1600);
        })
        .catch(function (err) {
          save.disabled = false;
          save.textContent = "Save";
          fail(err.message || "Save failed.");
        });
    });
  }

  function waitForRestart(overlay, card) {
    card.innerHTML = "";
    card.appendChild(el("h2", "hs-title", "Restarting the dashboard"));
    var note = el(
      "p",
      "hs-subtitle",
      "The new password is written. This takes about a minute — the page " +
        "reloads itself when the dashboard is back."
    );
    card.appendChild(note);
    var bar = el("div", "hs-progress");
    bar.appendChild(el("div", "hs-progress-fill"));
    card.appendChild(bar);

    var deadline = Date.now() + 150000;
    var tick = function () {
      if (Date.now() > deadline) {
        note.textContent =
          "Still not answering. Check: docker compose logs -f office-agent";
        return;
      }
      fetch(API + "/status", { credentials: "include", headers: { Accept: "application/json" } })
        .then(function (res) {
          if (res.status === 401) {
            window.location.href = "/login";
            return;
          }
          if (!res.ok) throw new Error("not ready");
          return res.json().then(function (st) {
            if (st && !st.password_is_default) {
              window.location.reload();
            } else {
              setTimeout(tick, 3000);
            }
          });
        })
        .catch(function () {
          setTimeout(tick, 3000);
        });
    };
    setTimeout(tick, 5000);
  }

  function start() {
    try {
      if (sessionStorage.getItem(DISMISSED_KEY) === "1") return;
    } catch (e) {
      /* ignore */
    }
    fetch(API + "/status", { credentials: "include", headers: { Accept: "application/json" } })
      .then(function (res) {
        if (!res.ok) return null;
        return res.json();
      })
      .then(function (status) {
        if (!status) return;
        var keyNeeded = !status.model_key_set;
        var loginNeeded = !status.auth_managed_by_env && !!status.password_is_default;
        if (!keyNeeded && !loginNeeded) return;
        if (document.getElementById("hs-overlay")) return;
        build(status);
      })
      .catch(function () {
        /* logged out, or the plugin is not mounted: stay silent */
      });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
