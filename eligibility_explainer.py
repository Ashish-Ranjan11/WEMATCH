from case_study import policies, employer_assessments

EMPLOYERS = {
    "flatuiux": "flat",
    "warrous": "warrous",
    "knowledgesprint": "knowledge"
}


def detect_employer(message):
    message = message.lower()

    for name, key in EMPLOYERS.items():
        if name in message:
            return key

    return None


def explain_eligibility(message, research, engineering):
    rows = policies(research, engineering)
    by_id = {row["id"]: row for row in rows}

    assessments = employer_assessments(by_id)

    target = detect_employer(message)

    if target:
        assessments = [
            row for row in assessments
            if by_id[target]["title"] == row["title"]
        ]

    cards = []

    for row in assessments:
        assessment = row.get("employer_assessment", {})
        requirements = assessment.get("requirements", [])

        confirmed = [
            r for r in requirements
            if r["state"] == "confirmed"
        ]

        unknown = [
            r for r in requirements
            if r["state"] == "unknown"
            and r["importance"] == "mandatory"
        ]

        conflicts = [
            r for r in requirements
            if r["state"] == "contradicted"
            and r["importance"] == "mandatory"
        ]

        preferred = [
            r for r in requirements
            if r["importance"] == "preferred"
            and r["state"] != "confirmed"
        ]

        employer_status = assessment.get(
            "decision", "verify"
        )

        if conflicts:
            explanation = (
                "At least one reviewed mandatory "
                "qualification conflicts with the "
                "available candidate evidence."
            )

        elif unknown:
            explanation = (
                "Some mandatory qualifications "
                "still require verification: "
                + ", ".join(
                    r["requirement"] for r in unknown
                ) + "."
            )

        elif not requirements:
            explanation = (
                "The reviewed source does not establish "
                "mandatory qualifications. Employer "
                "eligibility cannot yet be determined."
            )

        else:
            explanation = (
                "All reviewed mandatory requirements "
                "are supported by available evidence."
            )

        policy = next(
            (
                item for item in rows
                if item["title"] == row["title"]
            ),
            {}
        )

        cards.append({
            "title": row["title"],
            "kind": "employer_eligibility",
            "candidate_policy": row["candidate_policy"],
            "employer_fit": employer_status,
            "explanation": explanation,
            "confirmed": confirmed,
            "unknown": unknown,
            "conflicts": conflicts,
            "preferred": preferred,
            "requirements": requirements,
            "policy_conflicts": policy.get("conflicts", []),
            "policy_unknowns": policy.get("unknowns", []),
            "note": row.get("note", ""),
            "employer_assessment": assessment
        })

    passed = sum(
        card["employer_fit"] == "pass"
        for card in cards
    )

    verify = sum(
        card["employer_fit"] == "verify"
        for card in cards
    )

    excluded = sum(
        card["employer_fit"] == "exclude"
        for card in cards
    )

    if target:
        answer = (
            "Here is the employer eligibility assessment "
            "for the requested opportunity. I've separated "
            "your qualifications from your personal "
            "stipend and work preferences."
        )
    else:
        answer = (
            f"I assessed {len(cards)} reviewed opportunities. "
            f"{passed} meet the reviewed employer requirements, "
            f"{verify} need further verification, and "
            f"{excluded} have mandatory qualification conflicts. "
            "Your personal job preferences are evaluated separately."
        )

    suggestions = []

    for card in cards:
        employer = card["title"].split(" — ")[0]

        suggestions.append(
            f"Explain {employer} eligibility"
        )

    suggestions.append("Show excluded opportunities")

    return {
        "answer": answer,
        "cards": cards,
        "suggestions": suggestions[:4],
        "reasoning": [
            "Retrieve reviewed employer requirements.",
            "Separate mandatory and preferred qualifications.",
            "Compare each requirement against candidate evidence.",
            "Keep missing evidence unresolved.",
            "Evaluate candidate policy independently."
        ]
    }
