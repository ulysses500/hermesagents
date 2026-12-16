/* Hermes config service frontend — vanilla JS, no build step. */
(function () {
  "use strict";

  var views = {
    profiles: document.getElementById("view-profiles"),
    env: document.getElementById("view-env"),
    config: document.getElementById("view-config"),
    skills: document.getElementById("view-skills"),
  };
  var loadingEl = document.getElementById("loading");
  var toastEl = document.getElementById("toast");
  var toastTimer = null;

  var ui = {
    state: null,
    view: "profiles",
    selectedProfile: null,
    selectedAgentId: "admin",
    creatingAgent: false,
    createDraft: { name: "", token: "", users: "" },
    agentDraft: { name: "", token: "", users: "" },
    envDraft: {},
    envInitial: {},
    envSchemaKeys: new Set(),
    envCustomKeys: [],
    envRemoved: new Set(),
    configDraft: {},
    skillsDraft: new Set(),
    skillSearch: "",
    skillCategory: "all",
    saving: false,
  };

  /* ---------------- DOM & API helpers ---------------- */

  function el(tag, props) {
    var node = document.createElement(tag);
    if (props) {
      Object.keys(props).forEach(function (key) {
        var val = props[key];
        if (val === null || val === undefined || val === false) return;
        if (key === "class") node.className = val;
        else if (key === "text") node.textContent = val;
        else if (key === "checked") node.checked = Boolean(val);
        else if (key === "disabled") node.disabled = Boolean(val);
        else if (key === "value") node.value = val;
        else if (key === "dataset") Object.assign(node.dataset, val);
        else if (key === "style" && typeof val === "object") {
          Object.keys(val).forEach(function (sk) {
            node.style.setProperty(sk, val[sk]);
          });
        } else if (key.indexOf("on") === 0 && typeof val === "function") {
          node.addEventListener(key.slice(2).toLowerCase(), val);
        } else if (val === true) node.setAttribute(key, "");
        else node.setAttribute(key, String(val));
      });
    }
    for (var i = 2; i < arguments.length; i++) append(node, arguments[i]);
    return node;
  }

  function append(parent, child) {
    if (child === null || child === undefined || child === false) return;
    if (Array.isArray(child)) {
      child.forEach(function (c) { append(parent, c); });
      return;
    }
    if (child instanceof Node) parent.appendChild(child);
    else parent.appendChild(document.createTextNode(String(child)));
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function showToast(message, isError) {
    if (!toastEl) return;
    toastEl.textContent = message;
    toastEl.classList.toggle("error", !!isError);
    toastEl.classList.add("show");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      toastEl.classList.remove("show");
    }, isError ? 5500 : 3800);
  }

  function copyText(text) {
    function fallback() {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); } catch (e) { /* ignore */ }
      document.body.removeChild(ta);
      showToast("Copied: " + text);
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(function () {
        showToast("Copied: " + text);
      }, fallback);
    } else {
      fallback();
    }
  }

  function apiPost(path, payload) {
    return fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept": "application/json" },
      body: JSON.stringify(payload),
    }).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (data) {
        if (!res.ok || !data || data.ok === false) {
          throw new Error((data && data.error) || ("Request failed (" + res.status + ")"));
        }
        return data;
      });
    });
  }

  async function runSave(button, fn) {
    if (ui.saving) return;
    ui.saving = true;
    var original = button ? button.textContent : "";
    if (button) {
      button.disabled = true;
      button.textContent = "Saving…";
    }
    try {
      await fn();
    } catch (err) {
      showToast(err.message || "Save failed", true);
    } finally {
      ui.saving = false;
      if (button) {
        button.disabled = false;
        button.textContent = original;
      }
    }
  }

  function viewHead(title, subtitle, actions, titleId) {
    return el("div", { class: "view-head" },
      el("div", null,
        el("h2", { id: titleId || null }, title),
        el("p", null, subtitle)
      ),
      actions && actions.length ? el("div", { class: "view-actions" }, actions) : null
    );
  }

  function commandCard(command, label) {
    return el("div", { class: "command-row" },
      el("code", null, command),
      el("button", {
        type: "button",
        class: "btn btn-sm btn-ghost",
        "aria-label": "Copy " + label,
        onClick: function () { copyText(command); },
      }, "Copy")
    );
  }

  function nextStepsCard() {
    var state = ui.state;
    var commands = (state.next_steps || []).map(function (step) {
      return el("div", { class: "command-item" },
        el("div", { class: "command-item-head" },
          el("h4", null, step.label),
          el("button", {
            type: "button",
            class: "btn btn-sm btn-ghost",
            onClick: function () { copyText(step.command); },
          }, "Copy")
        ),
        el("div", { class: "command-row" }, el("code", null, step.command)),
        step.hint ? el("p", null, step.hint) : null
      );
    });
    return el("div", { class: "card next-steps" },
      el("div", null,
        el("p", { class: "section-label" }, "Apply changes"),
        el("h3", { style: { margin: "4px 0 0", "font-size": "15px" } }, "Next steps")
      ),
      el("div", { class: "command-list" }, commands)
    );
  }

  function secretInput(id, value, placeholder, onInput) {
    var input = el("input", {
      type: "password",
      class: "input",
      id: id,
      value: value || "",
      placeholder: placeholder || "Enter secret",
      autocomplete: "new-password",
      spellcheck: "false",
      onInput: function (e) { onInput(e.target.value); },
    });
    var toggle = el("button", {
      type: "button",
      class: "secret-toggle",
      "aria-label": "Show or hide value",
      onClick: function () {
        var show = input.type === "password";
        input.type = show ? "text" : "password";
        toggle.textContent = show ? "Hide" : "Show";
      },
    }, "Show");
    return el("div", { class: "secret-wrap" }, input, toggle);
  }

  function labeledField(labelText, forId, control, hint) {
    return el("div", { class: "field" },
      el("div", { class: "field-label-wrap" },
        el("label", { class: "field-label", for: forId }, labelText)
      ),
      control,
      hint ? el("p", { class: "field-desc" }, hint) : null
    );
  }

  /* ---------------- State helpers ---------------- */

  function getAgents() {
    return (ui.state && ui.state.agents) || [];
  }

  function findAgent(id) {
    return getAgents().find(function (a) { return a.id === id; }) || null;
  }

  function getSelectedAgent() {
    return findAgent(ui.selectedAgentId) || findAgent("admin") || getAgents()[0] || null;
  }

  function findTemplate(id) {
    return ((ui.state && ui.state.profiles) || []).find(function (p) { return p.id === id; }) || null;
  }

  function resetAgentDraft(agent) {
    if (!agent) {
      ui.agentDraft = { name: "", token: "", users: "" };
      return;
    }
    ui.agentDraft = {
      name: agent.name || "",
      token: (agent.telegram && agent.telegram.bot_token) || "",
      users: (agent.telegram && agent.telegram.allowed_users) || "",
    };
  }

  function resetConfigSkillsDrafts(agent) {
    var config = {};
    if (agent) {
      (agent.settings || []).forEach(function (spec) {
        config[spec.path] = spec.value;
      });
    }
    ui.configDraft = config;
    ui.skillsDraft = new Set(agent ? (agent.skills_enabled || []) : []);
  }

  function visibleSettings(agent) {
    if (!agent) return [];
    return (agent.settings || []).filter(function (spec) {
      // Admin is the built-in default profile without a Telegram bot account.
      if (agent.is_admin && spec.path === "platforms.telegram.enabled") return false;
      return true;
    });
  }

  function setState(newState, opts) {
    opts = opts || {};
    ui.state = newState;

    var draft = {};
    var initial = {};
    var schemaKeys = new Set();
    var customKeys = [];
    (newState.env.sections || []).forEach(function (section) {
      var isCustom = section.title === "Custom variables";
      (section.fields || []).forEach(function (field) {
        var val = field.active ? (field.value == null ? "" : String(field.value)) : "";
        draft[field.key] = val;
        initial[field.key] = val;
        if (isCustom) customKeys.push(field.key);
        else schemaKeys.add(field.key);
      });
    });
    ui.envDraft = draft;
    ui.envInitial = initial;
    ui.envSchemaKeys = schemaKeys;
    ui.envCustomKeys = customKeys;
    ui.envRemoved = new Set();

    var agents = newState.agents || [];
    var agentIds = agents.map(function (a) { return a.id; });
    if (opts.selectedAgentId) ui.selectedAgentId = opts.selectedAgentId;
    if (!ui.selectedAgentId || agentIds.indexOf(ui.selectedAgentId) === -1) {
      ui.selectedAgentId = agentIds.indexOf("admin") !== -1 ? "admin" : (agentIds[0] || "admin");
    }
    var selectedAgent = getSelectedAgent();
    resetAgentDraft(selectedAgent);
    resetConfigSkillsDrafts(selectedAgent);

    var templates = newState.profiles || [];
    var templateIds = templates.map(function (p) { return p.id; });
    if (opts.profileId) ui.selectedProfile = opts.profileId;
    if (!ui.selectedProfile || templateIds.indexOf(ui.selectedProfile) === -1) {
      ui.selectedProfile =
        (selectedAgent && templateIds.indexOf(selectedAgent.profile) !== -1 && selectedAgent.profile) ||
        templateIds[0] || null;
    }

    renderAll();
  }

  function selectAgent(id) {
    var agent = findAgent(id);
    if (!agent) return;
    ui.selectedAgentId = agent.id;
    resetAgentDraft(agent);
    resetConfigSkillsDrafts(agent);
    if (agent.profile && findTemplate(agent.profile)) {
      ui.selectedProfile = agent.profile;
    }
    ui.creatingAgent = false;
    renderAll();
  }

  function agentSelector() {
    var agents = getAgents();
    var select = el("select", {
      class: "select",
      "aria-label": "Select agent",
      onChange: function (e) { selectAgent(e.target.value); },
    }, agents.map(function (agent) {
      var label = agent.is_admin
        ? agent.name + " (default)"
        : agent.name + " · " + (agent.profile_name || "Custom");
      return el("option", { value: agent.id, selected: agent.id === ui.selectedAgentId }, label);
    }));
    select.value = ui.selectedAgentId;
    return el("label", { class: "agent-picker" },
      el("span", { class: "agent-picker-label" }, "Agent"),
      select
    );
  }

  /* ---------------- Topbar ---------------- */

  function updateTopbar() {
    var state = ui.state;
    if (!state) return;

    var envPill = document.getElementById("env-pill");
    var envText = envPill.querySelector(".pill-text");
    envPill.classList.remove("success", "accent");
    envPill.classList.add("success");
    envText.textContent = state.bootstrap.created_from_example
      ? ".env created from template"
      : ".env ready";

    var agents = getAgents();
    var agentsPill = document.getElementById("agents-pill");
    if (agentsPill) {
      var agentsText = agentsPill.querySelector(".pill-text");
      var named = agents.filter(function (a) { return !a.is_admin; }).length;
      agentsPill.classList.remove("success", "accent");
      if (named) agentsPill.classList.add("success");
      agentsText.textContent = "Admin + " + named + (named === 1 ? " agent" : " agents");
    }

    var profilePill = document.getElementById("profile-pill");
    var profileText = profilePill.querySelector(".pill-text");
    var profileDot = profilePill.querySelector(".dot");
    profilePill.classList.remove("success", "accent");
    profilePill.classList.add("accent");
    var selected = getSelectedAgent();
    if (selected) {
      profileText.textContent = selected.name + " · " + (selected.profile_name || "Custom");
      profileDot.style.background = selected.color || "";
    } else {
      profileText.textContent = "No agent";
      profileDot.style.background = "";
    }

    var profileCount = document.getElementById("nav-profile-count");
    var envCount = document.getElementById("nav-env-count");
    var configCount = document.getElementById("nav-config-count");
    var skillsCount = document.getElementById("nav-skills-count");

    if (profileCount) profileCount.textContent = String(agents.length);

    if (envCount) {
      var total = 0;
      var filled = 0;
      (state.env.sections || []).forEach(function (section) {
        if (section.title === "Custom variables" || (section.title || "").toLowerCase() === "telegram") return;
        (section.fields || []).forEach(function (field) {
          if (field.key.indexOf("TELEGRAM_") === 0) return;
          total += 1;
          if (field.active && String(field.value || "") !== "") filled += 1;
        });
      });
      envCount.textContent = filled + "/" + total;
    }
    if (configCount) configCount.textContent = String(visibleSettings(selected).length);

    updateSkillsCount();
  }

  function updateSkillsCount() {
    if (!ui.state) return;
    var total = (ui.state.skills || []).length;
    var enabled = 0;
    (ui.state.skills || []).forEach(function (s) {
      if (ui.skillsDraft.has(s.name)) enabled += 1;
    });
    var node = document.getElementById("nav-skills-count");
    if (node) node.textContent = enabled + "/" + total;
  }

  function renderAll() {
    if (!ui.state) return;
    updateTopbar();
    renderProfiles();
    renderEnv();
    renderConfig();
    renderSkills();
    if (loadingEl) loadingEl.classList.add("hidden");
    switchView(ui.view);
  }

  /* ---------------- Profiles / active agents ---------------- */

  function renderProfiles() {
    var root = views.profiles;
    var state = ui.state;
    clear(root);

    root.appendChild(
      viewHead(
        "Agent profiles",
        "Admin is the built-in default Hermes agent — always active, no Telegram bot. Create named agents from the templates below; each gets its own home, config, skills, memory, and Telegram bot.",
        null,
        "profiles-title"
      )
    );

    if (state.bootstrap.created_from_example) {
      root.appendChild(
        el("div", { class: "banner success" },
          el("span", { class: "banner-dot" }),
          el("span", null,
            el("strong", null, "First run: "),
            ".env was created from .env.example. Fill in your model key in ",
            el("strong", null, "Environment"),
            " and create any named agents you need."
          )
        )
      );
    }

    if (state.root_telegram_configured) {
      var migrateBtn;
      migrateBtn = el("button", {
        type: "button",
        class: "btn btn-sm",
        onClick: function () { migrateAdminBot(migrateBtn); },
      }, "Move bot to a new agent");
      root.appendChild(
        el("div", { class: "banner warn" },
          el("span", { class: "banner-dot" }),
          el("div", null,
            el("span", null,
              "Admin is the default profile and has no Telegram bot account. ",
              "The shared .env still contains Telegram credentials — move them onto a new named agent, ",
              "or create an agent and paste its bot token there."
            ),
            el("div", { style: { "margin-top": "8px" } }, migrateBtn)
          )
        )
      );
    }

    var agents = getAgents();
    var namedAgents = agents.filter(function (a) { return !a.is_admin; });
    var selectedAgent = getSelectedAgent();

    // ----- Active agents -----
    var activeCard = el("div", { class: "card section-card" });
    activeCard.appendChild(
      el("div", { class: "section-head-row" },
        el("div", null,
          el("p", { class: "section-label" }, "Active agents"),
          el("h3", { style: { margin: "4px 0 0", "font-size": "15px" } },
            agents.length + " online · Admin always included")
        ),
        el("span", { class: "chip" }, namedAgents.length + " named")
      )
    );

    var agentGrid = el("div", { class: "agent-grid" });
    agents.forEach(function (agent) {
      var selected = agent.id === ui.selectedAgentId;
      var isAdmin = !!agent.is_admin;
      var card = el("button", {
        type: "button",
        class: "profile-card agent-card" + (selected ? " selected" : ""),
        "aria-pressed": selected ? "true" : "false",
        style: { "--profile-color": agent.color || "#64748b" },
        onClick: function () { selectAgent(agent.id); },
      },
        el("div", { class: "profile-card-top" },
          el("span", { class: "profile-avatar" }, isAdmin ? "AD" : (agent.icon || "AG")),
          el("div", null,
            el("h3", null, agent.name,
              isAdmin ? el("span", {
                class: "chip",
                style: { "margin-left": "6px", "font-size": "10px", "padding": "1px 6px" },
              }, "Default") : null
            ),
            el("p", { class: "tagline" },
              isAdmin ? "Built-in · no Telegram bot" : ((agent.profile_name || "Custom") + " · " + agent.id)
            )
          )
        ),
        el("p", { class: "profile-desc" },
          isAdmin
            ? "Always exists as the default Hermes profile. It has no Telegram bot account."
            : (agent.description || "")
        ),
        el("div", { class: "profile-card-meta" },
          el("span", null, (agent.skill_count || 0) + " skills"),
          isAdmin
            ? el("span", { class: "chip" }, "No bot")
            : (agent.telegram && agent.telegram.configured
              ? el("span", { class: "chip success" }, "Bot configured")
              : el("span", { class: "chip warn" }, "No bot token"))
        )
      );
      agentGrid.appendChild(card);
    });
    activeCard.appendChild(agentGrid);
    root.appendChild(activeCard);

    // ----- Selected active agent panel -----
    if (selectedAgent) {
      if (selectedAgent.is_admin) {
        root.appendChild(
          el("div", {
            class: "card profile-detail",
            style: { "--profile-color": selectedAgent.color || "#64748b" },
          },
            el("div", { class: "profile-detail-head" },
              el("div", { class: "profile-detail-identity" },
                el("span", { class: "profile-detail-avatar" }, "AD"),
                el("div", null,
                  el("h3", null, "Admin",
                    el("span", {
                      class: "chip success",
                      style: { "margin-left": "8px", "vertical-align": "middle" },
                    }, "Default · always active")
                  ),
                  el("p", { class: "profile-detail-tagline" },
                    "Built-in Hermes profile · no Telegram bot account"
                  ),
                  el("p", { class: "profile-detail-desc" },
                    "The admin agent always exists at the default Hermes home (seed/ → /opt/data). ",
                    "It never gets a Telegram bot. Apply a template below to change its persona and skills, ",
                    "or add named agents for Telegram bots."
                  )
                )
              ),
              el("span", { class: "chip" }, (selectedAgent.profile_name || "Custom") + " persona")
            ),
            el("div", { class: "profile-detail-foot" },
              el("p", null,
                (selectedAgent.skill_count || 0) + " skills enabled · ",
                "No bot credentials are stored for Admin."
              ),
              el("span", { class: "chip key" }, "seed/ · no Telegram bot")
            )
          )
        );
      } else {
        var saveAgentBtn;
        saveAgentBtn = el("button", {
          type: "button",
          class: "btn btn-primary",
          onClick: function () { saveAgent(selectedAgent.id, saveAgentBtn); },
        }, "Save agent");

        var deleteAgentBtn = el("button", {
          type: "button",
          class: "btn btn-danger-ghost",
          onClick: function () { deleteAgent(selectedAgent.id, deleteAgentBtn); },
        }, "Delete agent");

        var nameInput = el("input", {
          type: "text",
          class: "input",
          id: "agent-edit-name",
          value: ui.agentDraft.name || "",
          placeholder: "Agent name",
          autocomplete: "off",
          onInput: function (e) { ui.agentDraft.name = e.target.value; },
        });
        var usersInput = el("input", {
          type: "text",
          class: "input",
          id: "agent-edit-users",
          value: ui.agentDraft.users || "",
          placeholder: "123456789,987654321",
          autocomplete: "off",
          spellcheck: "false",
          onInput: function (e) { ui.agentDraft.users = e.target.value; },
        });

        root.appendChild(
          el("div", {
            class: "card profile-detail",
            style: { "--profile-color": selectedAgent.color || "#6366f1" },
          },
            el("div", { class: "profile-detail-head" },
              el("div", { class: "profile-detail-identity" },
                el("span", { class: "profile-detail-avatar" }, selectedAgent.icon || "AG"),
                el("div", null,
                  el("h3", null, selectedAgent.name,
                    el("span", {
                      class: "chip success",
                      style: { "margin-left": "8px", "vertical-align": "middle" },
                    }, "Active")
                  ),
                  el("p", { class: "profile-detail-tagline" },
                    (selectedAgent.profile_name || "Custom") + " · profile id: " + selectedAgent.id
                  ),
                  el("p", { class: "profile-detail-desc" }, selectedAgent.description || "")
                )
              ),
              el("div", { class: "agent-bot-status" },
                selectedAgent.telegram && selectedAgent.telegram.configured
                  ? el("span", { class: "chip success" }, "Telegram bot configured")
                  : el("span", { class: "chip warn" }, "No Telegram bot token yet")
              )
            ),
            el("div", { class: "fields-grid" },
              labeledField("Agent name", "agent-edit-name", nameInput,
                "Display name used in this config service. The folder id stays " + selectedAgent.id + "."
              ),
              labeledField("Telegram allowed users", "agent-edit-users", usersInput,
                "Comma-separated numeric Telegram user IDs allowed to talk to this agent's bot."
              ),
              labeledField("Telegram bot token", "agent-edit-token",
                secretInput("agent-edit-token", ui.agentDraft.token, "123456:ABC…", function (v) {
                  ui.agentDraft.token = v;
                }),
                "One bot per agent — create it with @BotFather. Saved only in this agent's .env."
              )
            ),
            el("div", { class: "agent-form-actions" },
              el("span", { class: "chip key" }, "seed/profiles/" + selectedAgent.id + "/.env"),
              saveAgentBtn,
              deleteAgentBtn
            )
          )
        );
      }
    }

    // ----- Profile templates -----
    var templates = state.profiles || [];
    var templateSection = el("div", { class: "section-card", style: { padding: "0" } },
      el("div", null,
        el("p", { class: "section-label" }, "Profile templates"),
        el("h3", { style: { margin: "4px 0 0", "font-size": "15px" } },
          "Click a template, then apply it or add a new agent")
      )
    );
    root.appendChild(templateSection);

    var grid = el("div", { class: "profile-grid" });
    templates.forEach(function (profile) {
      var selected = profile.id === ui.selectedProfile;
      var users = agents.filter(function (a) { return a.profile === profile.id; });
      var card = el("button", {
        type: "button",
        class: "profile-card" + (selected ? " selected" : ""),
        "aria-pressed": selected ? "true" : "false",
        style: { "--profile-color": profile.color || "#7f8dff" },
        onClick: function () {
          ui.selectedProfile = profile.id;
          ui.creatingAgent = false;
          renderProfiles();
        },
      },
        el("div", { class: "profile-card-top" },
          el("span", { class: "profile-avatar" }, profile.icon || profile.name.slice(0, 2).toUpperCase()),
          el("div", null,
            el("h3", null, profile.name),
            el("p", { class: "tagline" }, profile.tagline || "")
          )
        ),
        el("p", { class: "profile-desc" }, profile.description || ""),
        el("div", { class: "profile-card-meta" },
          el("span", null, (profile.skill_count || 0) + " skills"),
          users.length
            ? el("span", { class: "profile-card-badge" }, "Used by " + users.length)
            : null
        )
      );
      grid.appendChild(card);
    });
    root.appendChild(grid);

    var selectedProfile = findTemplate(ui.selectedProfile);
    if (selectedProfile) {
      var enabledSet = new Set((selectedAgent && selectedAgent.skills_enabled) || []);
      var chips = (selectedProfile.skills || []).map(function (name) {
        var on = enabledSet.has(name);
        return el("span", {
          class: "skill-chip " + (on ? "on" : "off"),
          title: on ? "Enabled for " + (selectedAgent ? selectedAgent.name : "the selected agent") : "Not enabled for the selected agent",
        }, name);
      });
      var usingAgents = agents.filter(function (a) { return a.profile === selectedProfile.id; });

      var applyBtn;
      applyBtn = el("button", {
        type: "button",
        class: "btn",
        onClick: function () {
          applyTemplateToAgent(selectedProfile.id, ui.selectedAgentId, applyBtn);
        },
      }, "Apply to " + (selectedAgent ? selectedAgent.name : "Admin"));

      var addBtn = el("button", {
        type: "button",
        class: "btn btn-primary",
        onClick: function () {
          ui.creatingAgent = true;
          ui.createDraft = { name: selectedProfile.name, token: "", users: "" };
          renderProfiles();
        },
      }, "Add new agent");

      root.appendChild(
        el("div", {
          class: "card profile-detail",
          style: { "--profile-color": selectedProfile.color || "#7f8dff" },
        },
          el("div", { class: "profile-detail-head" },
            el("div", { class: "profile-detail-identity" },
              el("span", { class: "profile-detail-avatar" }, selectedProfile.icon || ""),
              el("div", null,
                el("h3", null, selectedProfile.name),
                el("p", { class: "profile-detail-tagline" }, selectedProfile.tagline || ""),
                el("p", { class: "profile-detail-desc" }, selectedProfile.description || "")
              )
            ),
            el("div", { class: "profile-detail-actions" }, applyBtn, addBtn)
          ),
          usingAgents.length
            ? el("div", { class: "stat-row" },
                el("span", { class: "section-label" }, "Used by"),
                usingAgents.map(function (agent) {
                  return el("span", { class: "chip active" }, agent.name + (agent.is_admin ? " (default)" : ""));
                })
              )
            : null,
          el("div", { class: "profile-detail-skills" },
            el("p", { class: "section-label" },
              "Recommended skills (" + (selectedProfile.skills || []).length + ") — highlighted for " +
              (selectedAgent ? selectedAgent.name : "Admin")
            ),
            el("div", { class: "skill-chips" }, chips)
          ),
          el("div", { class: "profile-detail-foot" },
            el("p", null,
              "Apply writes this template's SOUL.md, agent.system_prompt, and skills.disabled to the selected agent. ",
              "Add new agent creates a separate Hermes home under seed/profiles/ with its own .env for its Telegram bot."
            ),
            el("span", { class: "chip key" }, "seed/profiles/<agent>/")
          )
        )
      );

      if (ui.creatingAgent) {
        root.appendChild(renderCreateAgentForm(selectedProfile));
      }
    }

    root.appendChild(nextStepsCard());
  }

  function renderCreateAgentForm(template) {
    var nameInput = el("input", {
      type: "text",
      class: "input",
      id: "create-agent-name",
      value: ui.createDraft.name || "",
      placeholder: template.name || "Agent name",
      autocomplete: "off",
      onInput: function (e) { ui.createDraft.name = e.target.value; },
    });
    var usersInput = el("input", {
      type: "text",
      class: "input",
      id: "create-agent-users",
      value: ui.createDraft.users || "",
      placeholder: "123456789,987654321",
      autocomplete: "off",
      spellcheck: "false",
      onInput: function (e) { ui.createDraft.users = e.target.value; },
    });

    var createBtn;
    createBtn = el("button", {
      type: "button",
      class: "btn btn-primary",
      onClick: function () { createAgent(template.id, createBtn); },
    }, "Create agent");

    var cancelBtn = el("button", {
      type: "button",
      class: "btn btn-ghost",
      onClick: function () {
        ui.creatingAgent = false;
        renderProfiles();
      },
    }, "Cancel");

    return el("div", { class: "card section-card create-agent-card" },
      el("div", { class: "section-card-head" },
        el("h3", null, "New " + template.name + " agent"),
        el("span", { class: "chip active" }, "seed/profiles/")
      ),
      el("p", { class: "field-desc" },
        "This creates a separate Hermes agent home with its own config, skills, memory, sessions, and .env. ",
        "The Telegram bot token is optional now and can be added or changed later."
      ),
      el("div", { class: "fields-grid" },
        labeledField("Agent name", "create-agent-name", nameInput,
          "Shown in the active agents panel. The folder id is derived from this name."
        ),
        labeledField("Telegram allowed users", "create-agent-users", usersInput,
          "Comma-separated numeric Telegram user IDs. Without this the bot denies every sender."
        ),
        labeledField("Telegram bot token", "create-agent-token",
          secretInput("create-agent-token", ui.createDraft.token, "123456:ABC…", function (v) {
            ui.createDraft.token = v;
          }),
          "Create a dedicated bot with @BotFather (/newbot). One bot per agent."
        )
      ),
      el("div", { class: "agent-form-actions" },
        el("span", { class: "chip key" }, "SOUL.md · config.yaml · .env · profile.yaml"),
        cancelBtn,
        createBtn
      )
    );
  }

  function applyTemplateToAgent(templateId, agentId, button) {
    var profile = findTemplate(templateId);
    var target = findAgent(agentId);
    runSave(button, async function () {
      var data = await apiPost("/api/profile", { id: templateId, agent: agentId });
      setState(data.state, { selectedAgentId: agentId });
      var updated = (data.state.agents || []).find(function (a) { return a.id === agentId; });
      showToast((profile ? profile.name : templateId) + " applied to " + (updated ? updated.name : (target ? target.name : agentId)) + ".");
    });
  }

  function createAgent(templateId, button) {
    var profile = findTemplate(templateId);
    runSave(button, async function () {
      var data = await apiPost("/api/agents", {
        template: templateId,
        name: ui.createDraft.name,
        telegram_bot_token: ui.createDraft.token,
        telegram_allowed_users: ui.createDraft.users,
      });
      ui.creatingAgent = false;
      setState(data.state, { selectedAgentId: data.created, profileId: templateId });
      var created = (data.state.agents || []).find(function (a) { return a.id === data.created; });
      showToast("Created agent " + (created ? created.name : data.created) + (profile ? " (" + profile.name + ")" : "") + ".");
    });
  }

  function saveAgent(agentId, button) {
    runSave(button, async function () {
      var data = await apiPost("/api/agents/update", {
        id: agentId,
        name: ui.agentDraft.name,
        telegram_bot_token: ui.agentDraft.token,
        telegram_allowed_users: ui.agentDraft.users,
      });
      setState(data.state, { selectedAgentId: agentId });
      showToast("Agent saved — seed/profiles/" + agentId + "/ updated.");
    });
  }

  function deleteAgent(agentId, button) {
    var agent = findAgent(agentId);
    var name = agent ? agent.name : agentId;
    if (!window.confirm("Delete agent \"" + name + "\" and its seed/profiles/" + agentId + "/ folder?")) return;
    runSave(button, async function () {
      var data = await apiPost("/api/agents/delete", { id: agentId });
      setState(data.state, { selectedAgentId: "admin" });
      showToast("Deleted agent " + name + ".");
    });
  }

  function migrateAdminBot(button) {
    var templateId = ui.state.active_profile || ui.selectedProfile || "assistant";
    var template = findTemplate(templateId);
    runSave(button, async function () {
      var data = await apiPost("/api/agents/migrate-bot", {
        template: templateId,
        name: (template ? template.name : "Agent") + " Agent",
      });
      ui.creatingAgent = false;
      setState(data.state, { selectedAgentId: data.created, profileId: templateId });
      var created = (data.state.agents || []).find(function (a) { return a.id === data.created; });
      showToast("Moved Admin's Telegram bot to " + (created ? created.name : data.created) + ". Admin now has no bot.");
    });
  }

  /* ---------------- Environment ---------------- */

  function renderEnv() {
    var root = views.env;
    var state = ui.state;
    clear(root);

    var saveBtn;
    saveBtn = el("button", {
      type: "button",
      class: "btn btn-primary",
      onClick: function () { saveEnv(saveBtn); },
    }, "Save .env");

    root.appendChild(
      viewHead(
        "Environment variables",
        "Edit the shared .env. Provider keys sync to every named agent; Telegram bots live per agent (Profiles). Comments and optional keys are preserved.",
        [saveBtn],
        "env-title"
      )
    );

    if (state.bootstrap.created_from_example) {
      root.appendChild(
        el("div", { class: "banner success" },
          el("span", { class: "banner-dot" }),
          el("span", null,
            el("strong", null, "First run: "),
            ".env was created from .env.example. Fill in the required values, then press Save .env."
          )
        )
      );
    } else {
      root.appendChild(
        el("div", { class: "banner" },
          el("span", { class: "banner-dot" }),
          el("span", null,
            ".env is authoritative for shared settings. Empty means not set. After saving, apply new values with ",
            el("code", null, "docker compose up -d --force-recreate"),
            "."
          )
        )
      );
    }

    function isTelegramSection(section) {
      var fields = section.fields || [];
      return (section.title || "").toLowerCase() === "telegram" ||
        (fields.length > 0 && fields.every(function (f) { return f.key.indexOf("TELEGRAM_") === 0; }));
    }

    var sections = (state.env.sections || []).filter(function (section) {
      return section.title !== "Custom variables" && !isTelegramSection(section);
    });

    sections.forEach(function (section) {
      var card = el("div", { class: "card section-card" });
      card.appendChild(
        el("div", { class: "section-card-head" },
          el("h3", null, section.title),
          el("span", { class: "section-count" }, (section.fields || []).length + " variables")
        )
      );
      if (section.title === "Model access") {
        card.appendChild(
          el("p", { class: "field-desc" },
            "Shared provider key: synced from here into every named agent's .env automatically."
          )
        );
      }
      var grid = el("div", { class: "fields-grid" });
      (section.fields || []).forEach(function (field) {
        grid.appendChild(buildEnvField(field, false));
      });
      card.appendChild(grid);
      root.appendChild(card);
    });

    // Telegram hint card (admin has no bot; named agents store their own token).
    root.appendChild(
      el("div", { class: "card section-card" },
        el("div", { class: "section-card-head" },
          el("h3", null, "Telegram bots"),
          el("span", { class: "chip" }, "Per agent")
        ),
        el("p", { class: "field-desc" },
          "The Admin profile (default Hermes agent) always exists without a Telegram bot account. ",
          "Each named agent has its own TELEGRAM_BOT_TOKEN and TELEGRAM_ALLOWED_USERS in its profile .env — ",
          "open Profiles to create agents and set their bots."
        ),
        el("div", null,
          el("button", {
            type: "button",
            class: "btn btn-sm",
            onClick: function () { switchView("profiles"); },
          }, "Open Profiles")
        )
      )
    );

    // Custom variables
    var customCard = el("div", { class: "card section-card" });
    customCard.appendChild(
      el("div", { class: "section-card-head" },
        el("h3", null, "Custom variables"),
        el("span", { class: "section-count" }, ui.envCustomKeys.length + " added")
      )
    );
    customCard.appendChild(
      el("p", { class: "field-desc" },
        "Add extra KEY=value pairs to the shared .env. Non-channel keys are synced to named agents too."
      )
    );
    if (ui.envCustomKeys.length) {
      var customGrid = el("div", { class: "fields-grid" });
      ui.envCustomKeys.forEach(function (key) {
        customGrid.appendChild(buildEnvField(customEnvField(key), true));
      });
      customCard.appendChild(customGrid);
    }

    var keyInput = el("input", {
      type: "text",
      class: "input",
      id: "custom-key",
      placeholder: "MY_API_KEY",
      autocomplete: "off",
      spellcheck: "false",
    });
    var valueInput = el("input", {
      type: "text",
      class: "input",
      id: "custom-value",
      placeholder: "value",
      autocomplete: "off",
      spellcheck: "false",
    });
    function addCustomKey() {
      var key = keyInput.value.trim();
      var value = valueInput.value;
      if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(key)) {
        showToast("Variable name must start with a letter or _ and contain only letters, digits, or _.", true);
        return;
      }
      if (ui.envSchemaKeys.has(key) || ui.envCustomKeys.indexOf(key) !== -1) {
        showToast("Variable " + key + " already exists.", true);
        return;
      }
      ui.envDraft[key] = value;
      ui.envCustomKeys.push(key);
      ui.envRemoved.delete(key);
      renderEnv();
      showToast("Added " + key + " — press Save .env to write it.");
    }
    customCard.appendChild(
      el("div", { class: "custom-add" },
        el("div", { class: "mini-field" },
          el("label", { for: "custom-key" }, "Variable name"),
          keyInput
        ),
        el("div", { class: "mini-field" },
          el("label", { for: "custom-value" }, "Value"),
          valueInput
        ),
        el("button", { type: "button", class: "btn", onClick: addCustomKey }, "Add variable")
      )
    );
    root.appendChild(customCard);

    root.appendChild(
      el("div", { class: "card section-card" },
        el("div", { class: "section-card-head" }, el("h3", null, "Files")),
        el("div", { class: "info-grid" },
          el("div", { class: "info-box" },
            el("h4", null, "Host .env (shared)"),
            el("p", null, "Authoritative local configuration; shared keys sync to named agents.",
              el("span", { class: "path" }, state.paths.env))
          ),
          el("div", { class: "info-box" },
            el("h4", null, "Agent profiles"),
            el("p", null, "Each named agent has its own .env with per-agent Telegram credentials.",
              el("span", { class: "path" }, (state.paths.profiles || "") + "/<agent>/.env"))
          )
        )
      )
    );
  }

  function customEnvField(key) {
    var state = ui.state;
    var found = null;
    (state.env.sections || []).some(function (section) {
      if (section.title !== "Custom variables") return false;
      return (section.fields || []).some(function (field) {
        if (field.key === key) { found = field; return true; }
        return false;
      });
    });
    if (found) return found;
    return {
      key: key,
      label: key.replace(/_/g, " ").toLowerCase().replace(/\b\w/g, function (c) { return c.toUpperCase(); }),
      description: "Custom variable in .env.",
      secret: /(KEY|TOKEN|SECRET|PASSWORD|HASH)/.test(key),
      optional: false,
      required: false,
      kind: "text",
      default_value: "",
      value: "",
      active: false,
    };
  }

  function truthyEnv(value) {
    return ["1", "true", "yes", "on"].indexOf(String(value).trim().toLowerCase()) !== -1;
  }

  function buildEnvField(field, isCustom) {
    var key = field.key;
    var wrap = el("div", { class: "field" });
    var badges = el("div", { class: "field-badges" });

    if (field.required) badges.appendChild(el("span", { class: "chip warn" }, "Required"));
    else if (field.optional) {
      badges.appendChild(el("span", { class: "chip" }, field.active ? "Optional" : "Optional · off"));
    }
    if (field.secret) badges.appendChild(el("span", { class: "chip key" }, "secret"));
    if (isCustom) {
      badges.appendChild(el("button", {
        type: "button",
        class: "custom-remove",
        onClick: function () { removeCustomKey(key); },
      }, "Remove"));
    }

    wrap.appendChild(
      el("div", { class: "field-top" },
        el("div", { class: "field-label-wrap" },
          el("label", { class: "field-label", for: "env-" + key }, field.label || key),
          el("span", { class: "field-key" }, key)
        ),
        badges
      )
    );

    var value = Object.prototype.hasOwnProperty.call(ui.envDraft, key) ? ui.envDraft[key] : "";

    if (field.kind === "bool") {
      var checked = truthyEnv(value);
      var hint = el("span", { class: "field-bool-hint" });
      function setHint() {
        if (field.optional && !field.active && ui.envDraft[key] === "") {
          hint.textContent = "Commented out in .env.example";
        } else {
          hint.textContent = truthyEnv(ui.envDraft[key]) ? "Enabled" : "Disabled";
        }
      }
      setHint();
      var checkbox = el("input", {
        type: "checkbox",
        id: "env-" + key,
        checked: checked,
        onChange: function (e) {
          var on = e.target.checked;
          if (on) {
            var def = String(field.default_value || "").trim();
            ui.envDraft[key] = truthyEnv(def) ? def : "true";
          } else {
            if (field.active) {
              ui.envDraft[key] = String(field.default_value).trim() === "1" ? "0" : "false";
            } else {
              ui.envDraft[key] = "";
            }
          }
          setHint();
        },
      });
      var switchEl = el("label", { class: "switch", for: "env-" + key },
        checkbox,
        el("span", { class: "slider" })
      );
      wrap.appendChild(el("div", { class: "field-bool-row" }, hint, switchEl));
    } else if (field.secret) {
      wrap.appendChild(
        secretInput("env-" + key, value, field.default_value ? field.default_value : "Enter secret", function (v) {
          ui.envDraft[key] = v;
        })
      );
    } else {
      var textInput = el("input", {
        type: field.kind === "url" ? "url" : "text",
        class: "input",
        id: "env-" + key,
        value: value,
        placeholder: field.default_value || "",
        autocomplete: "off",
        spellcheck: "false",
        onInput: function (e) { ui.envDraft[key] = e.target.value; },
      });
      wrap.appendChild(textInput);
    }

    if (field.description) {
      wrap.appendChild(el("p", { class: "field-desc" }, field.description));
    }
    return wrap;
  }

  function removeCustomKey(key) {
    ui.envCustomKeys = ui.envCustomKeys.filter(function (k) { return k !== key; });
    if (Object.prototype.hasOwnProperty.call(ui.state.env.values, key)) {
      ui.envRemoved.add(key);
    }
    delete ui.envDraft[key];
    delete ui.envInitial[key];
    renderEnv();
  }

  function saveEnv(button) {
    var values = {};
    ui.envSchemaKeys.forEach(function (key) { values[key] = ui.envDraft[key] || ""; });
    ui.envCustomKeys.forEach(function (key) { values[key] = ui.envDraft[key] || ""; });
    var removed = Array.from(ui.envRemoved);
    runSave(button, async function () {
      var data = await apiPost("/api/env", { values: values, remove: removed });
      setState(data.state, { selectedAgentId: ui.selectedAgentId });
      var changed = data.changed || [];
      showToast(changed.length ? "Saved .env: " + changed.join(", ") : "No changes to .env");
    });
  }

  /* ---------------- Agent config ---------------- */

  function renderConfig() {
    var root = views.config;
    var state = ui.state;
    var agent = getSelectedAgent();
    clear(root);

    var saveBtn;
    saveBtn = el("button", {
      type: "button",
      class: "btn btn-primary",
      onClick: function () { saveConfig(saveBtn); },
    }, "Save config");

    root.appendChild(
      viewHead(
        "Agent config",
        "Settings for " + (agent ? agent.name : "the selected agent") + " in its own config.yaml. Comments, MCP servers, and unrelated keys are preserved.",
        [agentSelector(), saveBtn],
        "config-title"
      )
    );

    var settings = visibleSettings(agent);
    if (agent && agent.is_admin) {
      root.appendChild(
        el("div", { class: "banner" },
          el("span", { class: "banner-dot" }),
          el("span", null,
            "Admin is the default profile and has no Telegram bot account. Telegram gateway settings are configured per named agent."
          )
        )
      );
    }

    var groups = [];
    var bySection = {};
    settings.forEach(function (spec) {
      var name = spec.section || "Settings";
      if (!bySection[name]) {
        bySection[name] = [];
        groups.push({ name: name, items: bySection[name] });
      }
      bySection[name].push(spec);
    });

    groups.forEach(function (group) {
      var card = el("div", { class: "card section-card" });
      card.appendChild(
        el("div", { class: "section-card-head" },
          el("h3", null, group.name),
          el("span", { class: "section-count" }, group.items.length + " settings")
        )
      );
      var grid = el("div", { class: "fields-grid" });
      group.items.forEach(function (spec) {
        grid.appendChild(buildConfigField(spec));
      });
      card.appendChild(grid);
      root.appendChild(card);
    });

    var mcp = (agent && agent.mcp_servers) || [];
    var plugins = (agent && agent.plugins_enabled) || [];
    var configPath = agent ? agent.path + "/config.yaml" : state.paths.config;
    root.appendChild(
      el("div", { class: "card section-card" },
        el("div", { class: "section-card-head" },
          el("h3", null, "Files & bundled capabilities"),
          el("span", { class: "chip active" }, agent ? agent.name : "")
        ),
        el("div", { class: "info-grid" },
          el("div", { class: "info-box" },
            el("h4", null, "Config file"),
            el("p", null, "Edited in place; preserved comments and comments in YAML.",
              el("span", { class: "path" }, configPath))
          ),
          el("div", { class: "info-box" },
            el("h4", null, "Bundled plugins"),
            el("div", { class: "skill-chips" },
              plugins.length
                ? plugins.map(function (p) { return el("span", { class: "skill-chip on" }, p); })
                : el("span", { class: "field-desc" }, "None enabled")
            )
          ),
          el("div", { class: "info-box" },
            el("h4", null, "MCP servers (" + mcp.length + ")"),
            el("div", { class: "skill-chips" },
              mcp.map(function (name) { return el("span", { class: "skill-chip on" }, name); })
            )
          )
        ),
        el("p", { class: "field-desc" },
          "Existing volumes keep their live /opt/data/config.yaml. New named agents are seeded from seed/profiles/<agent>/ on first boot."
        )
      )
    );
  }

  function buildConfigField(spec) {
    var wrap = el("div", { class: "field" });
    var value = Object.prototype.hasOwnProperty.call(ui.configDraft, spec.path)
      ? ui.configDraft[spec.path]
      : spec.value;
    var fieldId = "cfg-" + spec.path.replace(/\./g, "-");

    wrap.appendChild(
      el("div", { class: "field-top" },
        el("div", { class: "field-label-wrap" },
          el("label", { class: "field-label", for: fieldId }, spec.label),
          el("span", { class: "field-key" }, spec.path)
        ),
        el("div", { class: "field-badges" },
          el("span", { class: "chip key" }, spec.type)
        )
      )
    );

    if (spec.type === "bool") {
      var hint = el("span", { class: "field-bool-hint" }, value ? "Enabled" : "Disabled");
      var checkbox = el("input", {
        type: "checkbox",
        id: fieldId,
        checked: Boolean(value),
        onChange: function (e) {
          ui.configDraft[spec.path] = Boolean(e.target.checked);
          hint.textContent = e.target.checked ? "Enabled" : "Disabled";
        },
      });
      wrap.appendChild(
        el("div", { class: "field-bool-row" },
          hint,
          el("label", { class: "switch", for: fieldId },
            checkbox,
            el("span", { class: "slider" })
          )
        )
      );
    } else if (spec.type === "select") {
      var options = (spec.options || []).slice();
      if (value && options.indexOf(String(value)) === -1) options.push(String(value));
      var select = el("select", {
        class: "select",
        id: fieldId,
        onChange: function (e) { ui.configDraft[spec.path] = e.target.value; },
      }, options.map(function (opt) {
        return el("option", { value: opt, selected: String(value) === opt }, opt);
      }));
      select.value = String(value == null ? "" : value);
      wrap.appendChild(select);
    } else {
      var input = el("input", {
        type: spec.type === "url" ? "url" : "text",
        class: "input",
        id: fieldId,
        value: value == null ? "" : String(value),
        placeholder: spec.placeholder || "",
        autocomplete: "off",
        spellcheck: "false",
        onInput: function (e) { ui.configDraft[spec.path] = e.target.value; },
      });
      wrap.appendChild(input);
    }

    if (spec.hint) wrap.appendChild(el("p", { class: "field-desc" }, spec.hint));
    return wrap;
  }

  function saveConfig(button) {
    var agent = getSelectedAgent();
    if (!agent) return;
    var settings = {};
    visibleSettings(agent).forEach(function (spec) {
      settings[spec.path] = ui.configDraft[spec.path];
    });
    runSave(button, async function () {
      var data = await apiPost("/api/config", { settings: settings, agent: agent.id });
      setState(data.state, { selectedAgentId: agent.id });
      var changed = data.changed || [];
      showToast(changed.length
        ? "Saved config for " + agent.name + ": " + changed.join(", ")
        : "No changes to " + agent.name + "'s config.yaml");
    });
  }

  /* ---------------- Skills ---------------- */

  function renderSkills() {
    var root = views.skills;
    var state = ui.state;
    var agent = getSelectedAgent();
    clear(root);

    var saveBtn;
    saveBtn = el("button", {
      type: "button",
      class: "btn btn-primary",
      onClick: function () { saveSkills(saveBtn); },
    }, "Save skills");

    root.appendChild(
      viewHead(
        "Skills",
        "Toggle skills for " + (agent ? agent.name : "the selected agent") + ". Each agent has its own skills.disabled list in its config.yaml.",
        [agentSelector(), saveBtn],
        "skills-title"
      )
    );

    var summaryChips = el("div", { class: "stat-row" });
    var referenceTemplate = findTemplate(agent && agent.profile) || findTemplate(ui.selectedProfile);

    var searchInput = el("input", {
      type: "text",
      class: "input",
      id: "skill-search",
      placeholder: "Search skills by name or description…",
      value: ui.skillSearch,
      autocomplete: "off",
      spellcheck: "false",
      onInput: function (e) {
        ui.skillSearch = e.target.value;
        refreshList();
      },
    });

    var toolbar = el("div", { class: "card skills-toolbar" });
    toolbar.appendChild(
      el("div", { class: "skills-toolbar-row" },
        el("div", { class: "search-wrap" },
          el("span", { class: "search-icon" },
            el("svg", { viewBox: "0 0 24 24", width: "15", height: "15", fill: "none", stroke: "currentColor", "stroke-width": "2", "stroke-linecap": "round", "stroke-linejoin": "round" },
              el("circle", { cx: "11", cy: "11", r: "7" }),
              el("path", { d: "m21 21-4.3-4.3" })
            )
          ),
          searchInput
        ),
        el("div", { class: "view-actions" },
          referenceTemplate ? el("button", {
            type: "button",
            class: "btn btn-sm",
            onClick: function () {
              var known = new Set((ui.state.skills || []).map(function (s) { return s.name; }));
              ui.skillsDraft = new Set((referenceTemplate.skills || []).filter(function (n) { return known.has(n); }));
              renderSkills();
              showToast("Loaded " + referenceTemplate.name + " skills for " + (agent ? agent.name : "agent") + " — press Save skills.");
            },
          }, "Use " + referenceTemplate.name + " skills") : null,
          el("button", {
            type: "button",
            class: "btn btn-sm",
            onClick: function () {
              ui.skillsDraft = new Set((ui.state.skills || []).map(function (s) { return s.name; }));
              renderSkills();
            },
          }, "Enable all"),
          el("button", {
            type: "button",
            class: "btn btn-sm",
            onClick: function () {
              ui.skillsDraft = new Set();
              renderSkills();
            },
          }, "Disable all")
        )
      )
    );
    toolbar.appendChild(summaryChips);
    var categoryChips = el("div", { class: "category-chips", role: "group", "aria-label": "Filter by category" });
    toolbar.appendChild(categoryChips);

    var listEl = el("div", { class: "skills-list" });
    root.appendChild(toolbar);
    root.appendChild(listEl);

    function renderCategoryChips() {
      clear(categoryChips);
      var cats = [];
      var seen = {};
      (state.skills || []).forEach(function (skill) {
        if (!seen[skill.category]) {
          seen[skill.category] = true;
          cats.push({ id: skill.category, label: skill.category_label || skill.category });
        }
      });
      cats.sort(function (a, b) { return a.label.localeCompare(b.label); });
      categoryChips.appendChild(el("button", {
        type: "button",
        class: "chip" + (ui.skillCategory === "all" ? " active" : ""),
        onClick: function () {
          ui.skillCategory = "all";
          renderCategoryChips();
          refreshList();
        },
      }, "All (" + (state.skills || []).length + ")"));
      cats.forEach(function (cat) {
        var count = (state.skills || []).filter(function (s) { return s.category === cat.id; }).length;
        categoryChips.appendChild(el("button", {
          type: "button",
          class: "chip" + (ui.skillCategory === cat.id ? " active" : ""),
          onClick: function () {
            ui.skillCategory = cat.id;
            renderCategoryChips();
            refreshList();
          },
        }, cat.label + " (" + count + ")"));
      });
    }

    function updateSummary() {
      var all = state.skills || [];
      var enabled = 0;
      all.forEach(function (s) { if (ui.skillsDraft.has(s.name)) enabled += 1; });
      clear(summaryChips);
      summaryChips.appendChild(el("span", { class: "chip active" }, agent ? agent.name : "Agent"));
      summaryChips.appendChild(el("span", { class: "chip success" }, enabled + " enabled"));
      summaryChips.appendChild(el("span", { class: "chip" }, (all.length - enabled) + " disabled"));
      summaryChips.appendChild(el("span", { class: "chip" }, all.length + " total"));
      if (referenceTemplate) {
        var recommendedCount = (referenceTemplate.skills || []).filter(function (n) { return ui.skillsDraft.has(n); }).length;
        summaryChips.appendChild(el("span", { class: "chip active" },
          referenceTemplate.name + ": " + recommendedCount + "/" + (referenceTemplate.skills || []).length + " recommended on"));
      }
      updateSkillsCount();
    }

    function refreshList() {
      clear(listEl);
      updateSummary();
      var query = ui.skillSearch.trim().toLowerCase();
      var filtered = (state.skills || []).filter(function (skill) {
        if (ui.skillCategory !== "all" && skill.category !== ui.skillCategory) return false;
        if (!query) return true;
        return (skill.name + " " + (skill.description || "") + " " + (skill.category_label || "")).toLowerCase().indexOf(query) !== -1;
      });

      if (!filtered.length) {
        listEl.appendChild(
          el("div", { class: "skills-empty" },
            "No skills match the current filter.",
            el("div", { style: { "margin-top": "10px" } },
              el("button", {
                type: "button",
                class: "btn btn-sm",
                onClick: function () {
                  ui.skillSearch = "";
                  ui.skillCategory = "all";
                  searchInput.value = "";
                  renderCategoryChips();
                  refreshList();
                },
              }, "Clear filters")
            )
          )
        );
        return;
      }

      filtered.forEach(function (skill) {
        var enabled = ui.skillsDraft.has(skill.name);
        var checkbox = el("input", {
          type: "checkbox",
          checked: enabled,
          "aria-label": "Enable " + skill.name,
          onChange: function (e) {
            if (e.target.checked) ui.skillsDraft.add(skill.name);
            else ui.skillsDraft.delete(skill.name);
            row.classList.toggle("enabled", e.target.checked);
            updateSummary();
          },
        });
        var meta = [];
        meta.push(el("span", { class: "chip" }, skill.category_label || skill.category));
        if (referenceTemplate && (skill.recommended_for || []).indexOf(referenceTemplate.id) !== -1) {
          meta.push(el("span", { class: "chip active" }, "For " + referenceTemplate.name));
        }
        if (skill.platforms && /macos/i.test(skill.platforms) && !/linux/i.test(skill.platforms)) {
          meta.push(el("span", { class: "chip warn" }, "macOS only"));
        }
        var row = el("label", { class: "skill-row" + (enabled ? " enabled" : "") },
          el("span", { class: "switch" }, checkbox, el("span", { class: "slider" })),
          el("div", { class: "skill-body" },
            el("div", { class: "skill-head" },
              el("span", { class: "skill-name" }, skill.name)
            ),
            el("p", { class: "skill-desc" }, skill.description || "No description provided."),
            meta.length ? el("div", { class: "skill-meta" }, meta) : null
          )
        );
        listEl.appendChild(row);
      });
    }

    renderCategoryChips();
    refreshList();

    root.appendChild(
      el("div", { class: "card section-card" },
        el("div", { class: "section-card-head" },
          el("h3", null, "Find & install more skills")
        ),
        el("p", { class: "field-desc" },
          "The find-skills helper is bundled in seed/skills/productivity/find-skills and enabled for every profile. ",
          "It teaches the agent to discover and install skills from the open skills ecosystem."
        ),
        el("div", { class: "command-list" },
          el("div", { class: "command-item" },
            el("div", { class: "command-item-head" }, el("h4", null, "Install find-skills")),
            commandCard("npx skills add https://github.com/vercel-labs/skills --skill find-skills", "find-skills install command"),
            el("p", null, "Already copied into the seeded skills; listed here for reference and updates.")
          ),
          el("div", { class: "command-item" },
            el("div", { class: "command-item-head" }, el("h4", null, "Discover new skills")),
            commandCard("npx skills find <query>", "skills search command"),
            el("p", null, "Add an installed skill under seed/skills/<category>/<name>/SKILL.md, then run ./update.sh.")
          )
        )
      )
    );
  }

  function saveSkills(button) {
    var agent = getSelectedAgent();
    if (!agent) return;
    runSave(button, async function () {
      var data = await apiPost("/api/skills", {
        enabled: Array.from(ui.skillsDraft),
        agent: agent.id,
      });
      setState(data.state, { selectedAgentId: agent.id });
      showToast("Skills saved for " + agent.name + " — config.yaml updated.");
    });
  }

  /* ---------------- Navigation & boot ---------------- */

  function switchView(view) {
    if (!views[view]) view = "profiles";
    ui.view = view;
    Object.keys(views).forEach(function (name) {
      views[name].classList.toggle("hidden", name !== view);
    });
    document.querySelectorAll(".nav-item").forEach(function (btn) {
      var active = btn.dataset.view === view;
      btn.classList.toggle("active", active);
      if (active) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    });
    var hash = "#" + view;
    if (window.location.hash !== hash && window.history && window.history.replaceState) {
      window.history.replaceState(null, "", hash);
    } else if (window.location.hash !== hash) {
      window.location.hash = hash;
    }
  }

  function showLoadError(err) {
    if (loadingEl) loadingEl.classList.add("hidden");
    var existing = document.getElementById("load-error");
    if (existing) existing.remove();
    var box = el("div", { class: "error-box", id: "load-error" },
      el("div", null,
        el("strong", null, "Could not load configuration."),
        el("p", { style: { margin: "4px 0 0" } }, (err && err.message) || "Unknown error")
      ),
      el("button", {
        type: "button",
        class: "btn",
        onClick: function () {
          box.remove();
          if (loadingEl) loadingEl.classList.remove("hidden");
          loadState();
        },
      }, "Retry")
    );
    document.getElementById("content").appendChild(box);
  }

  async function loadState() {
    try {
      var res = await fetch("/api/state", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      var data = await res.json().catch(function () { return null; });
      if (!res.ok || !data || data.ok === false) {
        throw new Error((data && data.error) || ("Server responded " + res.status));
      }
      var existing = document.getElementById("load-error");
      if (existing) existing.remove();
      var initial = window.location.hash.replace(/^#/, "");
      if (views[initial]) ui.view = initial;
      setState(data);
    } catch (err) {
      showLoadError(err);
    }
  }

  function init() {
    document.querySelectorAll(".nav-item").forEach(function (btn) {
      btn.addEventListener("click", function () {
        switchView(btn.dataset.view);
      });
    });
    window.addEventListener("hashchange", function () {
      var view = window.location.hash.replace(/^#/, "");
      if (views[view] && view !== ui.view) switchView(view);
    });
    var initial = window.location.hash.replace(/^#/, "");
    if (views[initial]) ui.view = initial;
    loadState();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
