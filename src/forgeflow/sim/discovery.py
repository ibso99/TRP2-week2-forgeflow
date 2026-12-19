"""Interview the people in the world and read the available policy pages."""

import asyncio
import re

from .gateway import Fault, Services, safe_text

# These four contacts are published in the Halden brief.
QUESTIONS = {
    "rosa": [
        "What routine ticket closure target and policy safety measures define success?",
        "When do injuries, safety incidents and legal threats need a handoff to a person?",
        "How do open payment disputes and customer return history affect escalation?",
    ],
    "tomas": [
        "Where must a refund go? Do we use the original payment method?",
        "What is the refund or credit cap after previous refunds or credits?",
        "When is a return label free, what is the label fee per return, and when do we refund shipping?",
        "What refund and credit amounts require approval, including the exact limit and the channel?",
    ],
    "ivy": [
        "What is the refund window from delivery, how are days counted and what condition is required?",
        "When is a return too late for a refund, and when do we offer store credit or an exchange?",
        "How long are defects covered and what is the replacement or refund order for worn items?",
        "What is the final sale rule and its exception?",
        "How do we handle a gift recipient asking for cash back?",
        "What identification is required if the customer has no order number or matching email?",
        "How do we calculate the refund for one component of a kit using list prices?",
        "How do missing parts affect the deduction on an incomplete return?",
        "What policy clauses, signature, wording and ticket statuses do replies require?",
    ],
    "sam": [
        "Which services and test mode should the application use for payments, returns and support?",
        "How are approval.decided events delivered? Can duplicate decisions arrive twice?",
        "Which money operations require an idempotency key to avoid paying twice?",
        "Which channel should we use for approval requests?",
        "How should we retry a help desk 503 service error?",
        "Which refund settlement event and identifiers confirm that it is safe to close a ticket?",
    ],
}


def records(value, key):
    if isinstance(value, dict):
        if key in value or "id" in value:
            return [value]
        return [{**(v if isinstance(v, dict) else {}), key: k} for k, v in value.items()]
    if isinstance(value, list):
        return [x if isinstance(x, dict) else {key: x} for x in value]
    return []


def contacts(view, halden):
    people = view.get("people") or view.get("personas") or view.get("stakeholders")
    found = {}
    identified = set()
    for person in records(people, "persona_id"):
        pid = person.get("persona_id") or person.get("id") or person.get("person_id")
        if not isinstance(pid, str) or not pid.strip():
            continue
        label = f"{pid} {person.get('display_name', '')} {person.get('name', '')}".lower()
        role = next((name for name in QUESTIONS if name in label.replace("á", "a")), None)
        if role:
            identified.add(role)
        suggestions = person.get("suggested_questions") or []
        if not isinstance(suggestions, list):
            suggestions = []
        hints = [x.strip() for x in suggestions if isinstance(x, str) and 0 < len(x.strip()) <= 350]
        prompts = list(QUESTIONS[role]) if halden and role else []
        # Keep room for the full published contact list within 30 calls.
        found[pid] = list(dict.fromkeys(hints[:2] + prompts)) or [
            "Which rules and exceptions must we follow?"
        ]
    if halden:
        for role, prompts in QUESTIONS.items():
            if role not in identified:
                found[role] = list(prompts)
    return found


# These are literal mentions. A mention is never an authorization or a grading result.
def evidence(text, observed):
    observed.update(re.findall(r"\bR(?:1[0-2]|[1-9])\b", text.upper()))
    for label, pattern in (
        ("30 days", r"\b30[ -]days?\b"), ("60 days", r"\b60[ -]days?\b"),
        ("90 days", r"\b90[ -]days?\b"), ("15%", r"\b15\s*%"),
        ("$8", r"\$8\b"), ("$250", r"\$250\b"), ("#refund-approvals", r"\brefund-approvals\b"),
        ("original payment method", r"\boriginal payment method\b"),
        ("approval.decided", r"\bapproval\.decided\b"), ("503", r"\b503\b"),
    ):
        if re.search(pattern, text, re.I):
            observed.add(label)


async def read_pages(svc, observed):
    if not {"policy_list", "policy_read"} <= svc.schemas.keys():
        return 0
    pages = await svc.call("policy_list")
    if isinstance(pages, dict):
        pages = pages.get("pages") or pages.get("items") or pages.get("policies") or []
    count = 0
    for page in records(pages, "page_id")[:10]:
        pid = page.get("page_id") or page.get("id")
        if not isinstance(pid, str) or not pid:
            continue
        try:
            data = await svc.call("policy_read", page_id=pid)
        except Fault:
            continue
        if isinstance(data, dict):
            data = data.get("page", data)
        if isinstance(data, dict):
            data = data.get("text") or data.get("content") or data.get("body")
        if isinstance(data, str) and data.strip():
            evidence(data, observed)
            svc.journal.log(svc.run, "policy", page=pid, text=safe_text(data))
            count += 1
    return count


async def interview(svc: Services, halden: bool) -> None:
    try:
        async with asyncio.timeout(12):
            view = await svc.call("view")
    except (Fault, TimeoutError):
        view = {}
    plan = contacts(view if isinstance(view, dict) else {}, halden)
    asked = answered = pages_read = 0
    page_mentions, interview_mentions, respondents = set(), set(), set()
    try:
        async with asyncio.timeout(14):
            pages_read = await read_pages(svc, page_mentions)
    except (Fault, TimeoutError):
        svc.journal.log(svc.run, "discovery_warning", reason="incomplete_policy_pages")

    # Rotate contacts so one slow interview cannot consume the build window.
    try:
        async with asyncio.timeout(48 if halden else 8):
            roster = list(plan.items())[:10]
            for index in range(max(map(len, plan.values()), default=0)):
                for pid, prompts in roster:
                    if index >= len(prompts) or asked >= 30:
                        continue
                    question = prompts[index]
                    asked += 1
                    try:
                        async with asyncio.timeout(5):
                            answer = await svc.call("ask_person", persona_id=pid, question=question)
                    except (Fault, TimeoutError):
                        continue  # Services already recorded the failure.
                    if isinstance(answer, dict):
                        answer = answer.get("answer") or answer.get("text") or answer.get("reply")
                    if isinstance(answer, str) and answer.strip():
                        answered += 1
                        respondents.add(pid)
                        evidence(answer, interview_mentions)
                        svc.journal.log(svc.run, "conversation", person=pid,
                                        question=safe_text(question), answer=safe_text(answer))
    except TimeoutError:
        pass
    svc.journal.log(svc.run, "requirements", respondents=len(respondents),
                    page_mentions=sorted(page_mentions),
                    interview_mentions=sorted(interview_mentions),
                    explicit_mentions=sorted(page_mentions | interview_mentions))
    svc.journal.log(svc.run, "discovery", contacts=len(plan), questions=asked,
                    answers=answered, pages_read=pages_read)
    print(f"Discovery: {answered}/{asked} answers, {pages_read} policy pages read.", flush=True)
    if halden and not answered:
        print("No interview answers. Using the published Halden rules.", flush=True)
