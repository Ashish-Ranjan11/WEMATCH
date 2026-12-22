(() => {
    "use strict";

    const create = (tag, cls, text) => {
        const node = document.createElement(tag);
        if (cls) node.className = cls;
        if (text !== undefined) node.textContent = text;
        return node;
    };

    const OUTCOME = {
        send: "pass", verify: "check first",
        excluded: "blocked", suppress: "blocked"
    };

    const suggestions = [
        "Remote ML internship, at least 15k, I know Python and PyTorch",
        "Backend or data roles, ₹20k minimum",
        "Explain the blocked listings",
        "How does listing verification work?"
    ];

    const launcher = create("button", "", "");
    launcher.id = "wm-launcher";
    launcher.type = "button";
    launcher.setAttribute("aria-expanded", "false");
    launcher.setAttribute("aria-controls", "wm-assistant");
    launcher.setAttribute("aria-label", "Ask Wematch");
    launcher.append(
        create("span", "wm-orbit"),
        create("span", "wm-launcher-text", "Ask Wematch")
    );

    const panel = create("aside");
    panel.id = "wm-assistant";
    panel.setAttribute("aria-label", "Wematch assistant");
    panel.inert = true;

    panel.innerHTML = `
        <header class="wm-header">
            <div>
                <div class="wm-eyebrow">Chat demo</div>
                <h2>Wematch.</h2>
            </div>
            <button class="wm-close"
                    aria-label="Close assistant">×</button>
        </header>

        <div class="wm-profile" aria-live="polite" hidden>
            <span class="wm-eyebrow">Your requirements</span>
            <div class="wm-profile-chips"></div>
        </div>

        <div class="wm-messages"
             role="log"
             aria-live="polite"></div>

        <div class="wm-suggestions"></div>

        <form class="wm-composer">
            <div class="wm-input-row">
                <textarea
                    aria-label="Ask Wematch"
                    placeholder="e.g. remote ML internship, 15k+, I know PyTorch"
                    rows="1"
                    maxlength="1500"
                    required></textarea>
                <button class="wm-send"
                        aria-label="Send message">↑</button>
            </div>
            <div class="wm-disclaimer">
                Remembers your requirements for this session ·
                5 reviewed listings, not a live job search.
            </div>
        </form>
    `;

    document.body.append(launcher, panel);

    // On phones the floating button would sit on top of content, so the
    // header gets a small "Ask" button instead (CSS hides the floating one).
    const headerSlot = document.querySelector(".nav, .top-right");
    if (headerSlot) {
        const headerButton = create("button", "wm-header-ask", "Ask");
        headerButton.type = "button";
        headerButton.setAttribute("aria-label", "Ask Wematch");
        headerButton.addEventListener("click", () => launcher.click());
        headerSlot.prepend(headerButton);
    }

    const messages = panel.querySelector(".wm-messages");
    const suggested = panel.querySelector(".wm-suggestions");
    const form = panel.querySelector("form");
    const input = panel.querySelector("textarea");
    const sendButton = panel.querySelector(".wm-send");
    const profileBar = panel.querySelector(".wm-profile");
    const profileChips = panel.querySelector(".wm-profile-chips");
    const reducedMotion = window.matchMedia(
        "(prefers-reduced-motion: reduce)").matches;
    const sleep = ms => new Promise(r => setTimeout(r, ms));

    function renderProfile(chips) {
        if (!chips || !chips.length) { profileBar.hidden = true; return; }
        const previous = new Set(
            [...profileChips.children].map(n => n.textContent));
        profileChips.replaceChildren();
        chips.forEach(text => {
            const chip = create("span", "wm-chip", text);
            if (!previous.has(text)) chip.classList.add("wm-chip-new");
            profileChips.append(chip);
        });
        profileBar.hidden = false;
    }

    function typing() {
        const node = create("div", "wm-message wm-bot wm-typing");
        node.append(create("div", "wm-bot-label", "WEMATCH"));
        const dots = create("div", "wm-dots");
        dots.setAttribute("aria-label", "Wematch is thinking");
        dots.append(create("span"), create("span"), create("span"));
        node.append(dots);
        messages.append(node);
        messages.scrollTop = messages.scrollHeight;
        return node;
    }

    // A reply is read from its first line, so the log keeps the top of the
    // newest reply in view instead of jumping to the bottom. On a phone the
    // cards would otherwise scroll their job titles out of sight.
    function revealTop(node) {
        const box = messages.getBoundingClientRect();
        const top = node.getBoundingClientRect().top;
        messages.scrollTop += top - box.top - 8;
    }

    async function stream(node, text) {
        if (reducedMotion) { node.textContent = text; return; }
        const words = text.split(/(\s+)/);
        const step = Math.max(1, Math.ceil(words.length / 90));
        for (let i = 0; i < words.length; i += step) {
            node.textContent += words.slice(i, i + step).join("");
            revealTop(node.parentNode);
            await sleep(14);
        }
    }

    
    let conversationState = {
        research_floor: 10000,
        engineering_floor: 20000,
        last_query: "",
        last_intent: ""
    };

    let activeSuggestions = [...suggestions];

    let busy = false;

    let opened = false;

    function toggle(open) {
        opened = open;

        launcher.setAttribute(
            "aria-expanded", String(open)
        );

        panel.inert = !open;

        const reduced = window.matchMedia(
            "(prefers-reduced-motion: reduce)"
        ).matches;

        if (window.gsap && !reduced) {
            window.gsap.killTweensOf(panel);

            if (open) {
                panel.classList.add("wm-open");

                window.gsap.fromTo(
                    panel,
                    {xPercent: 105, opacity: 0},
                    {
                        xPercent: 0,
                        opacity: 1,
                        duration: 0.55,
                        ease: "power3.out",
                        onComplete: () => input.focus()
                    }
                );
            } else {
                window.gsap.to(panel, {
                    xPercent: 105,
                    opacity: 0,
                    duration: 0.35,
                    ease: "power3.inOut",
                    onComplete: () => {
                        panel.classList.remove("wm-open");
                        window.gsap.set(panel, {
                            clearProps: "transform,opacity"
                        });
                    }
                });

                launcher.focus();
            }
        } else {
            panel.classList.toggle("wm-open", open);
            if (open) input.focus();
            else launcher.focus();
        }
    }

    launcher.addEventListener("click", () => toggle(!opened));

    panel.querySelector(".wm-close")
        .addEventListener("click", () => toggle(false));

    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && opened) {
            toggle(false);
        }
    });

    function addMessage(text, user = false) {
        const node = create(
            "div",
            `wm-message ${user ? "wm-user" : "wm-bot"}`
        );

        if (!user) {
            node.append(create(
                "div", "wm-bot-label", "WEMATCH"
            ));
        }

        node.append(create("div", "", text));
        messages.append(node);
        messages.scrollTop = messages.scrollHeight;

        return node;
    }

    function showSuggestions(items) {
        suggested.replaceChildren();

        suggested.append(create(
            "div", "wm-eyebrow", "Suggested follow-ups"
        ));

        items.forEach(text => {
            const button = create(
                "button", "wm-suggestion", text + " ↗"
            );

            button.type = "button";
            button.disabled = busy;
            button.addEventListener("click", () => ask(text));

            suggested.append(button);
        });
    }

    function renderTrace(parent, data) {
        const details = create("details", "wm-trace");

        details.append(create(
            "summary", "", "How this answer was worked out"
        ));

        details.append(create(
            "p", "wm-disclaimer", data.engine
        ));

        const list = create("ol");

        (data.reasoning || []).forEach(step => {
            list.append(create("li", "", step));
        });

        details.append(list);
        parent.append(details);
    }

    function renderResults(parent, rows) {
        if (!rows || !rows.length) return;

        const details = create("details", "wm-trace");

        details.append(create(
            "summary", "", `Inspect ${rows.length} results`
        ));

        rows.forEach(row => {
            const card = create("div", "wm-result");

            card.append(create(
                "strong", "", row.title || "Engine result"
            ));

            const decision =
                row.decision ||
                row.candidate_policy ||
                row.after ||
                row.action;

            if (decision !== undefined) {
                card.append(create(
                    "p", "",
                    typeof decision === "string"
                        ? decision
                        : JSON.stringify(decision)
                ));
            }

            if (row.duties) {
                card.append(create("p", "", row.duties));
            }

            [
                ...(row.reasons || []),
                ...(row.conflicts || []),
                ...(row.unknowns || [])
            ].forEach(reason => {
                card.append(create("p", "", reason));
            });

            if (row.note) {
                card.append(create("p", "", row.note));
            }

            const raw = create("details");
            raw.append(create("summary", "", "Structured evidence"));

            const pre = create(
                "pre", "", JSON.stringify(row, null, 2)
            );

            pre.style.whiteSpace = "pre-wrap";
            pre.style.overflowWrap = "anywhere";
            pre.style.fontSize = "12px";

            raw.append(pre);
            card.append(raw);
            details.append(card);
        });

        parent.append(details);
    }



    function renderEligibility(parent, row) {
        const card = create(
            "article", "wm-opportunity wm-eligibility"
        );

        card.append(create("h3", "", row.title));

        const statuses = create("div", "wm-dual-status");

        const labels = {
            pass: "Meets reviewed requirements",
            verify: "Needs verification",
            excluded: "Excluded",
            exclude: "Excluded"
        };

        [
            ["Your preferences", row.candidate_policy],
            ["Employer eligibility", row.employer_fit]
        ].forEach(([label, value]) => {
            const block = create("div", "wm-status-block");

            block.append(create(
                "div", "wm-status-label", label
            ));

            const status = create(
                "div", "wm-status",
                labels[value] || value || "Unconfirmed"
            );

            status.dataset.status = value;
            block.append(status);
            statuses.append(block);
        });

        card.append(statuses);

        card.append(create(
            "p", "wm-eligibility-summary",
            row.explanation
        ));

        function group(title, requirements, type) {
            if (!requirements || !requirements.length) return;

            const section = create(
                "section", "wm-requirement-group"
            );

            section.append(create(
                "div", "wm-group-title", title
            ));

            requirements.forEach(requirement => {
                const item = create(
                    "div", "wm-requirement-item"
                );

                item.dataset.kind = type;

                const icon = {
                    confirmed: "✓",
                    unknown: "?",
                    conflict: "×",
                    preferred: "○"
                }[type];

                item.append(create(
                    "span", "wm-requirement-icon", icon
                ));

                const content = create("div");

                content.append(create(
                    "strong", "",
                    requirement.requirement
                ));

                if (requirement.candidate_evidence) {
                    content.append(create(
                        "p", "",
                        requirement.candidate_evidence
                    ));
                }

                if (type === "unknown") {
                    content.append(create(
                        "p", "",
                        "Candidate evidence not established."
                    ));
                }

                if (type === "preferred") {
                    content.append(create(
                        "p", "",
                        "Preferred, not a mandatory rejection rule."
                    ));
                }

                item.append(content);
                section.append(item);
            });

            card.append(section);
        }

        group(
            "Confirmed qualifications",
            row.confirmed,
            "confirmed"
        );

        group(
            "Requires verification",
            row.unknown,
            "unknown"
        );

        group(
            "Mandatory conflicts",
            row.conflicts,
            "conflict"
        );

        group(
            "Preferred qualifications",
            row.preferred,
            "preferred"
        );

        if (row.policy_conflicts?.length ||
            row.policy_unknowns?.length) {

            const policy = create(
                "section", "wm-requirement-group"
            );

            policy.append(create(
                "div", "wm-group-title",
                "Your preference constraints"
            ));

            [
                ...(row.policy_conflicts || []),
                ...(row.policy_unknowns || [])
            ].forEach(reason => {
                policy.append(create(
                    "p", "wm-card-reason", reason
                ));
            });

            card.append(policy);
        }

        const evidence = create("details", "wm-evidence");

        evidence.append(create(
            "summary", "", "Inspect source evidence"
        ));

        (row.requirements || []).forEach(requirement => {
            evidence.append(create(
                "p", "",
                requirement.requirement + ": " +
                requirement.listing_evidence
            ));
        });

        if (row.note) {
            evidence.append(create("p", "", row.note));
        }

        const raw = create("details");

        raw.append(create(
            "summary", "", "Engineering payload"
        ));

        raw.append(create(
            "pre", "",
            JSON.stringify(row.employer_assessment, null, 2)
        ));

        evidence.append(raw);
        card.append(evidence);
        parent.append(card);
    }

    function inlineCards(parent, cards) {
        (cards || []).forEach(row => {

            if (row.kind === "employer_eligibility") {
                renderEligibility(parent, row);
                return;
            }

            const card = create("article", "wm-opportunity");

            card.append(create(
                "h3", "", row.title || "Engineering evidence"
            ));

            if (row.salary) {
                card.append(create(
                    "div", "wm-salary", row.salary
                ));
            }

            const status =
                row.decision ||
                row.candidate_policy ||
                row.after ||
                row.action;

            if (status) {
                const statusText = typeof status === "string"
                    ? status : JSON.stringify(status);
                // same outcome names as the home page demo
                const named = value => OUTCOME[value] || value;

                const statusNode = create(
                    "div",
                    "wm-status",
                    row.before
                        ? named(row.before) + " → " + named(statusText)
                        : named(statusText)
                );

                statusNode.dataset.status = statusText;
                card.append(statusNode);
            }

            (row.fit || []).forEach(reason => {
                card.append(create("p", "wm-fit", "✓ " + reason));
            });

            if (row.duties) {
                card.append(create(
                    "p", "wm-duty", row.duties
                ));
            }

            const reasons = [
                ...(row.conflicts || []),
                ...(row.reasons || []),
                ...(row.unknowns || [])
            ];

            reasons.slice(0, 2).forEach(reason => {
                card.append(create(
                    "p", "wm-card-reason", reason
                ));
            });

            const evidence = create("details", "wm-evidence");

            evidence.append(create(
                "summary", "", "Evidence"
            ));

            if (row.note) {
                evidence.append(create("p", "", row.note));
            }

            reasons.slice(2).forEach(reason => {
                evidence.append(create("p", "", reason));
            });

            (row.sources || []).forEach(source => {
                if (!Array.isArray(source)) return;

                const [label, url] = source;

                if (typeof url !== "string" ||
                    !url.startsWith("https://")) return;

                const link = create("a", "", label + " ↗");

                link.href = url;
                link.target = "_blank";
                link.rel = "noopener noreferrer";

                evidence.append(link);
            });

            const raw = create(
                "pre", "", JSON.stringify(row, null, 2)
            );

            raw.style.whiteSpace = "pre-wrap";
            raw.style.overflowWrap = "anywhere";
            raw.style.fontSize = "12px";

            evidence.append(raw);
            card.append(evidence);
            if (!reducedMotion) {
                card.classList.add("wm-enter");
                card.style.animationDelay =
                    (parent.querySelectorAll(".wm-opportunity").length * 70) + "ms";
            }
            parent.append(card);
        });
    }

    async function ask(message) {
        message = message.trim();

        if (!message || busy) return;

        busy = true;
        sendButton.disabled = true;
        showSuggestions(activeSuggestions);

        addMessage(message, true);
        input.value = "";

        const pending = typing();
        const started = performance.now();
        let answer = null;

        try {
            const response = await fetch(
                "/api/assistant/conversation",
                {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json"
                    },
                    body: JSON.stringify({
                        message,
                        state: conversationState
                    })
                }
            );

            if (!response.ok) {
                const failure = new Error("Request failed");
                failure.status = response.status;
                throw failure;
            }

            const data = await response.json();

            conversationState = data.state;

            // Keep the indicator visible briefly so instant replies don't flash.
            const elapsed = performance.now() - started;
            if (elapsed < 350) await sleep(350 - elapsed);
            pending.remove();

            renderProfile(data.profile);

            answer = addMessage("");
            if (data.understood && data.understood.length) {
                const row = create("div", "wm-understood");
                row.append(create("span", "wm-understood-label", "Understood"));
                data.understood.forEach(t =>
                    row.append(create("span", "wm-chip wm-chip-new", t)));
                answer.insertBefore(row, answer.lastChild);
            }
            await stream(answer.lastChild, data.answer);

            inlineCards(answer, data.cards);

            renderTrace(answer, {
                engine: data.interpreter === "deterministic"
                ? "Your message was read by rules, no model."
                : "Your message was read with " + data.interpreter + ".",
                reasoning: data.reasoning
            });

            activeSuggestions =
                data.suggestions || suggestions;

        } catch (error) {
            pending.remove();

            addMessage(
                error.status === 429
                    ? "Too many requests right now, try again in a few seconds."
                    : error.status
                        ? "Something went wrong on the server (HTTP " +
                          error.status + "). Try sending it again."
                        : "That request didn't go through (the demo server " +
                          "may still be waking up). Try sending it again."
            );
        } finally {
            busy = false;
            sendButton.disabled = false;
            showSuggestions(activeSuggestions);
            if (answer) revealTop(answer);
            else messages.scrollTop = messages.scrollHeight;
        }
    }

    form.addEventListener("submit", event => {
        event.preventDefault();
        ask(input.value);
    });

    input.addEventListener("keydown", event => {
        if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            ask(input.value);
        }
    });

    addMessage(
        "Tell me what you're looking for in plain words: role, " +
        "minimum stipend, remote or onsite, your skills. I'll remember " +
        "it as we talk and explain every decision. Follow up with things " +
        "like \"no devops\" or \"why does the first one need a check?\""
    );

    showSuggestions(suggestions);

    // Extend the existing case study without replacing its UI.

    const workspace = document.getElementById("workspace");

    if (!workspace) return;

    const engineering = create("section");
    engineering.id = "wm-engineering";

    engineering.innerHTML = `
        <div class="wm-eyebrow">What went wrong, and the fix</div>
        <h2>What the agent did, and what WEMATCH does instead.</h2>

        <div class="wm-comparison">
            <article>
                <div class="wm-eyebrow">The career agent</div>
                <h3>What it did</h3>
                <p id="wm-observation"></p>
            </article>

            <article class="wm-implementation">
                <div class="wm-eyebrow">WEMATCH</div>
                <h3>What I built instead</h3>
                <p id="wm-intervention"></p>
            </article>
        </div>

        <details class="wm-trace">
            <summary>Which code ran, and its limits</summary>
            <p id="wm-engine" class="wm-disclaimer"></p>
            <p id="wm-scope" class="wm-disclaimer"></p>
            <p class="wm-disclaimer">
                I built this from my own conversations with the agent.
                I haven't seen its code.
            </p>
        </details>

        <details class="wm-trace">
            <summary>Research and model evaluation</summary>
            <div class="wm-result">
                <strong>Qwen2.5-3B semantic exact match</strong>
                <p>Original: 4/24 (16.67%)</p>
                <p>Revised: 13/24 (54.17%)</p>
            </div>
            <div class="wm-result">
                <strong>Structured output validity</strong>
                <p>16/24 → 23/24</p>
            </div>
            <div class="wm-result">
                <strong>Deterministic fact extraction</strong>
                <p>8/8 development cases; 0.061 ms median</p>
            </div>
            <p class="wm-disclaimer">
                Reported local synthetic development benchmarks.
                Not independently labelled production evaluations.
            </p>
        </details>
    `;

    const flow = document.getElementById("flow");

    if (flow) flow.after(engineering);
    else workspace.append(engineering);

    const original = document.getElementById("conversation");

    if (original) {
        const wrapper = create("details", "wm-trace");

        wrapper.append(create(
            "summary", "", "View original conversation evidence"
        ));

        original.before(wrapper);
        wrapper.append(original);
    }

    function synchronizeCase() {
        const mappings = [
            ["observed", "wm-observation"],
            ["fix", "wm-intervention"],
            ["engine-name", "wm-engine"],
            ["scope", "wm-scope"]
        ];

        mappings.forEach(([source, target]) => {
            const a = document.getElementById(source);
            const b = document.getElementById(target);

            if (a && b) b.textContent = a.textContent;
        });
    }

    const observer = new MutationObserver(synchronizeCase);

    ["observed", "fix", "engine-name", "scope"].forEach(id => {
        const node = document.getElementById(id);

        if (node) observer.observe(node, {
            childList: true,
            subtree: true,
            characterData: true
        });
    });

    synchronizeCase();

})();
