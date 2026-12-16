(() => {
    "use strict";

    const create = (tag, cls, text) => {
        const node = document.createElement(tag);
        if (cls) node.className = cls;
        if (text !== undefined) node.textContent = text;
        return node;
    };

    const suggestions = [
        "Find ML systems internships",
        "Explain excluded opportunities",
        "Reduce engineering stipend by ₹5,000",
        "Check employer eligibility",
        "Explain rejection memory",
        "How does listing verification work?"
    ];

    const launcher = create("button", "", "");
    launcher.id = "wm-launcher";
    launcher.type = "button";
    launcher.setAttribute("aria-expanded", "false");
    launcher.setAttribute("aria-controls", "wm-assistant");
    launcher.append(
        create("span", "wm-orbit"),
        create("span", "", "Ask Wematch")
    );

    const panel = create("aside");
    panel.id = "wm-assistant";
    panel.setAttribute("aria-label", "Wematch assistant");
    panel.inert = true;

    panel.innerHTML = `
        <header class="wm-header">
            <div>
                <div class="wm-eyebrow">Recommendation intelligence</div>
                <h2>Wematch.</h2>
            </div>
            <button class="wm-close"
                    aria-label="Close assistant">×</button>
        </header>

        <div class="wm-messages"
             role="log"
             aria-live="polite"></div>

        <div class="wm-suggestions"></div>

        <form class="wm-composer">
            <div class="wm-input-row">
                <textarea
                    aria-label="Ask Wematch"
                    placeholder="What are you looking for?"
                    rows="1"
                    maxlength="1500"
                    required></textarea>
                <button class="wm-send"
                        aria-label="Send message">↑</button>
            </div>
            <div class="wm-disclaimer">
                Session-based assistant · Reviewed evidence.
                Not a live job search.
            </div>
        </form>
    `;

    document.body.append(launcher, panel);

    const messages = panel.querySelector(".wm-messages");
    const suggested = panel.querySelector(".wm-suggestions");
    const form = panel.querySelector("form");
    const input = panel.querySelector("textarea");
    const sendButton = panel.querySelector(".wm-send");

    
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
            "summary", "", "View engineering reasoning"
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
            pre.style.fontSize = "10px";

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

                const statusNode = create(
                    "div",
                    "wm-status",
                    row.before
                        ? row.before + " → " + statusText
                        : statusText
                );

                statusNode.dataset.status = statusText;
                card.append(statusNode);
            }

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
                "summary", "", "Inspect evidence"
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
            raw.style.fontSize = "10px";

            evidence.append(raw);
            card.append(evidence);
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

        const pending = addMessage(
            "Reviewing your requirements…"
        );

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
                throw new Error("Request failed");
            }

            const data = await response.json();

            conversationState = data.state;

            pending.remove();

            const answer = addMessage(data.answer);

            inlineCards(answer, data.cards);

            renderTrace(answer, {
                engine: "Intent: " + data.interpreter,
                reasoning: data.reasoning
            });

            activeSuggestions =
                data.suggestions || suggestions;

        } catch (error) {
            pending.remove();

            addMessage(
                "I couldn't complete that evaluation. " +
                "Please try again."
            );
        } finally {
            busy = false;
            sendButton.disabled = false;
            showSuggestions(activeSuggestions);
            messages.scrollTop = messages.scrollHeight;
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
        "Explore how WEMATCH evaluates opportunities, " +
        "interprets preferences and verifies recommendation evidence."
    );

    showSuggestions(suggestions);

    // Extend the existing case study without replacing its UI.

    const workspace = document.getElementById("workspace");

    if (!workspace) return;

    const engineering = create("section");
    engineering.id = "wm-engineering";

    engineering.innerHTML = `
        <div class="wm-eyebrow">Engineering investigation</div>
        <h2>From observation to implementation.</h2>

        <div class="wm-comparison">
            <article>
                <div class="wm-eyebrow">Observed / Elip</div>
                <h3>The engineering gap</h3>
                <p id="wm-observation"></p>
            </article>

            <article class="wm-implementation">
                <div class="wm-eyebrow">Implemented / WEMATCH</div>
                <h3>Our approach</h3>
                <p id="wm-intervention"></p>
            </article>
        </div>

        <details class="wm-trace">
            <summary>Inspect implementation and reasoning</summary>
            <p id="wm-engine" class="wm-disclaimer"></p>
            <p id="wm-scope" class="wm-disclaimer"></p>
            <p class="wm-disclaimer">
                Independent implementation based on observed
                product conversations, not private Elip architecture.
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
