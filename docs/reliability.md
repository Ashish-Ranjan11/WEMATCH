# Reliability benchmark

The question I wanted answered: if a job agent runs its picks through WEMATCH, how many fewer bad recommendations does a student see?

## Setup

Each case is one raw listing, the way a job board or aggregator hands it over, plus a candidate and the decision a strict human reviewer would make (`send`, `verify`, `excluded` or `suppress`).

Two systems get the same listing:

- **Baseline:** what most job agents do today. It trusts the board's labels (remote tag, salary field, "intern" in the title), treats anything not stated as fine, can hold one pay floor, and has no memory of rejections.
- **WEMATCH:** the same agent calling `layer.evaluate` with its own labels and the listing text, exactly as an agent would through the API or MCP. The layer reads the description itself (see "Text against labels" below).

Errors per case:

| Error | Meaning |
| --- | --- |
| harmful | shown although the reviewer says excluded or suppress |
| unflagged | shown as a clean match although a key fact is unknown |
| missed | hidden although the reviewer would show it |
| downgraded | a clean match that was only marked verify |

The cases come from failures that the research turned up in real products: remote tags on office jobs, US-only "remote" roles, "intern" matching "International", annual stipends stored as monthly, reposted rejections, ghost listings, Google Form and WhatsApp apply links, fees charged to students. `origin` on each case says where its pattern came from. The listings themselves are written for the benchmark; they aren't scraped from those products, and the baseline is a model of a label-trusting agent, not any specific product.

## Sets

| File | Cases | Written by |
| --- | ---: | --- |
| `reliability/cases.json` | 24 | me, while building the rules |
| `reliability/heldout.json` | 30 | a separate writer who never saw the code |
| `reliability/heldout2.json` | 40 | a second blind writer, harder and messier wording |
| `reliability/heldout3.json` | 50 | a third blind writer, written to look like an ordinary week of listings |

Only a set's first run counts as blind. Once I fix rules after looking at a set's failures, that set becomes a regression test and its later scores don't count.

## Results

| Run | Baseline errors | WEMATCH errors | Ratio |
| --- | ---: | ---: | ---: |
| Development set, first run | 19 | 3 | 6.3x (biased, I wrote these) |
| **Held-out set 1, first run (blind)** | **20** | **8** | **2.5x** |
| Held-out set 1 after fixes | 20 | 0 | not blind |
| **Held-out set 2, first run (blind)** | **28** | **13** | **2.2x** |
| Held-out set 2 after fixes | 28 | 0 | not blind |
| **Held-out set 3, first run (blind)** | **32** | **19** | **1.7x** |
| Held-out set 3 after fixes | 32 | 0 | not blind |

The blind ratio fell each round (2.5x, 2.2x, 1.7x) even though every round added rules. That's the main finding so far: hand-written patterns fix the wording they've seen, and every new writer words things differently ("twenty-five thousand rupees", a "proctoring fee", "Site Reliability Intern" that is pure Terraform). Rules alone won't hold up against the long tail; see "Next" below.

What the first blind run caught, and what changed:

- "Applicants must be authorized to work in the United States" now means the role is closed to India-based students.
- Full-time graduate trainee jobs with a service bond no longer count as internships, even though the title says "trainee".
- Foreign-currency stipends are converted at rough fixed rates, enough to compare with a rupee floor. Hourly pay stays unclear.
- The pay floor follows the main role in the title: "Software Engineering Intern – ML Platform" uses the software floor, "Applied AI Intern – Backend" the AI one.
- Excluded work in the title wins, so "DevOps Intern (ML Infrastructure)" is out for someone who ruled out DevOps.
- Reposts are matched on normalised titles ("SDE Intern, Backend" = "Software Development Engineer Intern (Backend)").
- A listing that asks the student to pay anything is excluded; Google Form, WhatsApp, Telegram and short links go to verify.

The second blind run (40 messier cases, three candidates) found 13 more problems, and again each one pointed at a general rule:

- "15K/M" is per month; "1.2 LPA (paid monthly)" is ₹10,000 a month, not ₹1.2 lakh (the unit pattern was matching "L" before "LPA").
- Anti-scam disclaimers ("we never charge any fee, beware of WhatsApp offers") are not fees or risky channels. "No deposit, but interns pay ₹999 for the kit" still is.
- "Training cost will be deducted from the stipend" is a fee.
- "Performance based, no fixed component" pay counts as unpaid.
- A pay table with several tracks takes the amount next to this posting's own role.
- "WFH" in the title loses to "report to our Pune office after 1 month" in the text. "Hybrid optional" is unclear rather than a no.
- "Eligible to work for a US employer… no international contractors" is US-only.
- "This position has been filled" in the text overrides open flags.
- A rejected role reposted with a different title and city is caught by company plus kind of work. A different kind of role at the same company is not.

The third run added: pay in words, per week, per day and per task; "no cash stipend" and housing in place of pay; money asked of the candidate as a laptop bought from a vendor, an exam or proctoring fee, a background-check fee or a "refundable security amount"; experience requirements on "intern" titles; programmes that are internships without the word ("Summer Analyst", "10-week internship"); fellowships, research assistantships and apprenticeships as "check first" rather than "no"; excluded work judged by what most of the duty text is about; company names compared without "Pvt Ltd", "Technologies" and the like; remote restricted to one Indian state; and "EMEA preferred" as a preference, not a rule.

## Text against labels

Until round 3 the layer trusted whatever structured fields an agent sent and only read listing text inside the benchmark. That meant a fee or "position filled" buried in a description reached a real agent unchecked. Now `layer.evaluate` reads every pick's description and decides which source to believe:

- A clear pay figure in the listing beats the agent's number. The disagreement is kept in the reasons.
- If the listing talks about pay or money but never confirms the agent's figure, the figure is dropped and the pick goes to verify. If the listing doesn't mention pay at all, the agent's structured field stands.
- An office requirement in the text beats a remote tag. "Hybrid optional", "remote, Karnataka residents only" and an onsite tag over text that says remote all go to verify.
- A remote tag on its own doesn't establish that someone in India can take the job. The location or the text has to say so.
- Fees, "position filled", experience requirements and risky apply links found in the text are added even if the agent's fields are clean.

## Adjudicated labels

Two labels were changed after the writers disagreed with each other, and both cases were marked borderline by their own writers:

- An unpaid first month followed by a paid stipend: set 2 said excluded, set 3 said verify. Settled as verify, since whether that's acceptable is the student's call.
- An aggregator's salary field above the floor while the listing text says below: set 3 said verify. Settled as excluded, because four other cases across the sets treat a clear figure in the text as overriding an aggregator field.

Two of the first round's fixes broke good cases on the first try (the trainee rule matched the word "get"; the role-type rule read "Backend" in "Applied AI Intern – Backend"), which is why every change is re-run against every set.

## Running it

```bash
python reliability/run.py heldout3.json    # held-out set 3
python reliability/run.py                  # development set
python reliability/run.py heldout.json     # held-out set 1
python reliability/run.py heldout2.json    # held-out set 2
```

Results are written next to the case files as `results_<file>`.

## What this doesn't show

- The baseline is a fair model of label-trusting agents, but it isn't any particular product. Running a real agent's output through this needs that agent's raw picks, which none of the products I looked at expose.
- Gold labels are one careful reviewer's calls. A few are arguable and say so in `reviewer_note`.
- Pay conversion uses fixed rates.
- All of the sets are written in English by AI writers asked to imitate real postings. Real listings will still surprise it.

## Next

Rules stay as the first pass, because they're fast, free and explainable. For listings where the rules abstain or see something odd, a model reads the text and returns facts with a quote for each one. The code checks that every quote is really in the listing before using the fact, so the model can't add anything that isn't there. That pass gets its own blind set before any number goes on the site.
