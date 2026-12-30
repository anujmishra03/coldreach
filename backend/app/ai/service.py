"""Resume analysis, cold email parsing, and grounded AI personalization engine.

Design rules:
- Structured JSON output from configurable LLM providers.
- Every user fact used in generated emails must originate from the user's own
  resume/profile/draft; every company fact must come from the contact row.
- Template fallback works with no AI provider configured (no fabrication).
"""

from __future__ import annotations

import re
from typing import Any

from backend.app.ai.base import AIError, AIProvider, get_provider, provider_from_credentials
from backend.app.schemas import clean_text, normalize_email

SKILL_VOCABULARY = [
    "Python", "JavaScript", "TypeScript", "Java", "C++", "C#", "Go", "Rust", "Ruby", "PHP",
    "Node.js", "Express.js", "React", "React.js", "Next.js", "Vue", "Angular", "Django",
    "Flask", "FastAPI", "Spring Boot", "MongoDB", "PostgreSQL", "MySQL", "Redis", "SQLite",
    "Docker", "Kubernetes", "AWS", "GCP", "Azure", "Git", "GitHub", "CI/CD", "Linux",
    "REST APIs", "GraphQL", "gRPC", "Microservices", "Machine Learning", "Deep Learning",
    "LLM", "LangChain", "RAG", "Data Science", "Pandas", "NumPy", "TensorFlow", "PyTorch",
    "HTML", "CSS", "Tailwind", "SQL", "NoSQL", "JWT", "OAuth", "Testing", "Jest", "Pytest",
    "Supertest", "Figma", "Agile", "Scrum", "Excel", "Power BI", "Tableau", "Spark",
    "Kafka", "RabbitMQ", "Elasticsearch", "Terraform", "Swift", "Kotlin", "Flutter",
    "React Native", "Selenium", "Playwright", "Cypress", "OpenAI", "Gemini", "Claude",
]

SECTION_PATTERNS = {
    "projects": r"(?im)^\s*(projects?|personal projects?|academic projects?|selected projects?)\s*:?\s*$",
    "experience": r"(?im)^\s*(experience|work experience|internships?|employment|professional experience)\s*:?\s*$",
    "education": r"(?im)^\s*(education|academic background|academics)\s*:?\s*$",
    "achievements": r"(?im)^\s*(achievements?|awards?|honors?|accomplishments?|certifications?)\s*:?\s*$",
}

URL_RE = re.compile(r"https?://[^\s<>\"')]+", re.IGNORECASE)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d\s\-().]{8,}\d)(?!\w)")
FOUNDER_WORD_RE = re.compile(r"\b(founder|co-founder|cofounder|founders|decision.?maker)\b", re.IGNORECASE)


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{2,}", (text or "").lower()))


def is_grounded(claim: str, source_text: str, threshold: float = 0.6) -> bool:
    """Check that a short factual claim is supported by source text (no fabrication)."""
    claim = (claim or "").strip()
    source = (source_text or "").lower()
    if not claim:
        return False
    if claim.lower() in source:
        return True
    tokens = _tokens(claim)
    if not tokens:
        return False
    source_tokens = _tokens(source)
    overlap = len(tokens & source_tokens) / len(tokens)
    return overlap >= threshold


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = item.strip().lower()
        if key and key not in seen:
            seen.add(key)
            out.append(item.strip()[:500])
    return out


def heuristic_resume_analysis(text: str) -> dict[str, Any]:
    """Extract only facts explicitly present in the PDF text (no guessing)."""
    text = text or ""
    skills = [
        term for term in SKILL_VOCABULARY
        if re.search(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", text, re.IGNORECASE)
    ]
    sections: dict[str, list[str]] = {}
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for key, pattern in SECTION_PATTERNS.items():
        matches = list(re.finditer(pattern, text))
        if not matches:
            sections[key] = []
            continue
        m = matches[0]
        after = text[m.end() :]
        # Take up to the next section header or 40 lines.
        next_header = None
        for other_key, other_pattern in SECTION_PATTERNS.items():
            if other_key == key:
                continue
            om = re.search(other_pattern, after)
            if om and (next_header is None or om.start() < next_header):
                next_header = om.start()
        chunk = after[:next_header] if next_header is not None else after[:3000]
        section_lines = [ln.lstrip("-•* ").strip() for ln in chunk.splitlines() if ln.strip()]
        sections[key] = _dedupe(section_lines[:20])[:12]

    summary = " ".join(lines[:6])[:600]
    return {
        "skills": skills,
        "technologies": skills,
        "projects": sections["projects"],
        "experience": sections["experience"],
        "education": sections["education"],
        "achievements": sections["achievements"],
        "summary": summary,
    }


RESUME_ANALYSIS_SYSTEM = """You extract factual information from a user's resume.
Return ONLY a JSON object with keys: skills, technologies, projects, experience, education, achievements, summary.
- skills/technologies/projects/experience/education/achievements: arrays of short strings.
- summary: a 1-3 sentence factual summary.
STRICT RULES:
- Use ONLY information explicitly present in the resume text.
- NEVER invent degrees, companies, projects, skills, dates, awards, metrics, or links.
- If a section is absent, return an empty array or empty string.
"""


def analyze_resume(text: str, provider: AIProvider | None = None, force_provider: bool = False) -> tuple[dict[str, Any], str]:
    """Analyze resume text. Returns (structured_data, source)."""
    if provider is None and force_provider:
        provider = get_provider()
    fallback = heuristic_resume_analysis(text)
    if provider is None:
        return fallback, "heuristic"

    try:
        raw = provider.complete_json(RESUME_ANALYSIS_SYSTEM, f"RESUME TEXT:\n{text[:40_000]}")
    except AIError:
        return fallback, "heuristic"

    def grounded_list(key: str, limit: int = 25) -> list[str]:
        value = raw.get(key, [])
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            return fallback[key]
        cleaned = [clean_text(str(v), 500) for v in value if isinstance(v, (str, int, float))]
        grounded = [v for v in cleaned if is_grounded(v, text, 0.65)]
        return _dedupe(grounded)[:limit] or fallback[key]

    summary = clean_text(str(raw.get("summary", "")), 1000)
    if not is_grounded(summary, text, 0.55):
        summary = fallback["summary"]

    return {
        "skills": grounded_list("skills"),
        "technologies": grounded_list("technologies"),
        "projects": grounded_list("projects", 15),
        "experience": grounded_list("experience", 15),
        "education": grounded_list("education", 10),
        "achievements": grounded_list("achievements", 15),
        "summary": summary,
    }, "ai"


DRAFT_PARSE_SYSTEM = """You parse a user's original cold email draft into structured fields.
Return ONLY a JSON object with keys:
greeting, introduction, main_message, call_to_action, sign_off, intent, tone, key_points (array of strings).
STRICT RULES:
- Preserve the user's actual wording; do not invent new claims or offers.
- If a part is missing, use an empty string or empty array.
- tone should be one of: professional, friendly, concise, enthusiastic, formal, casual.
"""


def parse_cold_email(
    original_body: str,
    meta: dict[str, Any] | None = None,
    provider: AIProvider | None = None,
) -> tuple[dict[str, Any], str]:
    """Parse original cold email while preserving its intent and content."""
    meta = meta or {}
    lines = [ln.strip() for ln in (original_body or "").splitlines() if ln.strip()]
    heuristic = {
        "greeting": lines[0] if lines else "",
        "introduction": lines[1] if len(lines) > 1 else "",
        "main_message": "\n".join(lines[1:-1]) if len(lines) > 2 else original_body,
        "call_to_action": lines[-2] if len(lines) > 2 else "",
        "sign_off": lines[-1] if len(lines) > 1 else "",
        "intent": meta.get("purpose", ""),
        "tone": meta.get("tone", "professional"),
        "key_points": [clean_text(p, 300) for p in (meta.get("important_points") or [])],
    }
    if provider is None:
        provider = get_provider()
    if provider is None:
        return heuristic, "heuristic"
    try:
        prompt = (
            f"USER METADATA: {meta}\n\nORIGINAL EMAIL:\n{original_body[:12_000]}"
        )
        raw = provider.complete_json(DRAFT_PARSE_SYSTEM, prompt, max_tokens=2000)
    except AIError:
        return heuristic, "heuristic"

    parsed = dict(heuristic)
    for key in ("greeting", "introduction", "main_message", "call_to_action", "sign_off", "intent", "tone"):
        if isinstance(raw.get(key), str) and raw[key].strip():
            parsed[key] = clean_text(raw[key], 10_000)
    if isinstance(raw.get("key_points"), list):
        parsed["key_points"] = _dedupe([clean_text(str(p), 300) for p in raw["key_points"]])
    return parsed, "ai"


PERSONALIZE_SYSTEM = """You personalize a user's original cold email for ONE recipient.
Return ONLY a JSON object with keys: subject (string), body (string), personalization_notes (string), conservative (boolean).

STRICT RULES — violating any of these is an error:
1. Preserve the user's original intent, core message, tone, and factual claims.
2. Use ONLY facts from USER PROFILE / RESUME FACTS and RECIPIENT INFORMATION.
3. NEVER invent degrees, skills, projects, experience, achievements, metrics, URLs, or companies.
4. NEVER invent company information, personal connections, referrals, or previous conversations.
5. NEVER assume the recipient is a founder, hiring manager, or decision-maker unless explicitly stated.
6. Keep all phrases listed under DO NOT CHANGE verbatim.
7. Include the user's GitHub, LinkedIn, portfolio, phone, and email ONLY if provided in USER PROFILE.
8. If recipient information is sparse, write a conservative email with minimal assumptions and set conservative=true.
9. Match the preferred tone and desired length.
10. Output the complete email body including greeting and sign-off, with no placeholder tokens.
"""


def _allowed_contacts(profile: dict[str, Any], original_body: str) -> tuple[set[str], set[str], set[str]]:
    blob = " ".join([
        str(profile.get("email_address") or ""),
        str(profile.get("phone") or ""),
        str(profile.get("github_url") or ""),
        str(profile.get("linkedin_url") or ""),
        str(profile.get("portfolio_url") or ""),
        original_body or "",
    ])
    return (
        {normalize_email(e) for e in EMAIL_RE.findall(blob)},
        set(URL_RE.findall(blob)),
        set(re.sub(r"\D", "", p) for p in PHONE_RE.findall(blob)),
    )


def _sanitize_generated_body(
    body: str,
    profile: dict[str, Any],
    original_body: str,
    do_not_change: list[str],
    contact_email: str,
) -> tuple[str, list[str]]:
    """Remove invented contact details and enforce verbatim protected phrases."""
    notes: list[str] = []
    allowed_emails, allowed_urls, allowed_phones = _allowed_contacts(profile, original_body)
    allowed_emails.add(normalize_email(contact_email))

    def allowed_email(match: re.Match) -> str:
        return match.group(0) if normalize_email(match.group(0)) in allowed_emails else ""

    body = EMAIL_RE.sub(allowed_email, body)

    def allowed_url(match: re.Match) -> str:
        return match.group(0) if match.group(0).rstrip(".,;") in allowed_urls else ""

    body = URL_RE.sub(allowed_url, body)

    def allowed_phone(match: re.Match) -> str:
        digits = re.sub(r"\D", "", match.group(0))
        return match.group(0) if digits in allowed_phones else ""

    body = PHONE_RE.sub(allowed_phone, body)
    body = re.sub(r"[ \t]{2,}", " ", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()

    for phrase in do_not_change:
        phrase = (phrase or "").strip()
        if phrase and phrase.lower() not in body.lower():
            notes.append("Protected phrase missing from AI output; used conservative template.")
            return "", notes
    return body, notes


def _greeting(contact: dict[str, Any]) -> str:
    name = clean_text(str(contact.get("recipient_name") or ""), 100)
    company = clean_text(str(contact.get("company") or ""), 150)
    if name:
        first = name.split()[0]
        return f"Hi {first},"
    if company:
        return f"Hi {company} team,"
    return "Hello,"


def _contact_links_block(profile: dict[str, Any]) -> str:
    items = []
    for label, key in (
        ("Portfolio", "portfolio_url"),
        ("GitHub", "github_url"),
        ("LinkedIn", "linkedin_url"),
    ):
        if profile.get(key):
            items.append(f"{label}: {profile[key]}")
    if profile.get("phone"):
        items.append(f"Phone: {profile['phone']}")
    if profile.get("email_address"):
        items.append(f"Email: {profile['email_address']}")
    return " | ".join(items)


def template_personalize(
    profile: dict[str, Any],
    draft: dict[str, Any],
    contact: dict[str, Any],
    reason: str = "",
) -> dict[str, Any]:
    """Conservative, reusable template fallback grounded in user + recipient data."""
    original = clean_text(str(draft.get("original_body") or ""), 20_000)
    company = clean_text(str(contact.get("company") or ""), 150)
    role = clean_text(str(contact.get("job_role") or draft.get("target_job_role") or ""), 150)
    purpose = clean_text(str(draft.get("purpose") or ""), 150)
    company_description = clean_text(str(contact.get("company_description") or ""), 1000)
    additional_context = clean_text(str(contact.get("additional_context") or ""), 1000)
    name = profile.get("full_name") or ""
    greeting = _greeting(contact)

    # Replace only a leading greeting line; keep the user's exact message otherwise.
    lines = original.splitlines()
    if lines and re.match(r"^\s*(hi|hello|dear|hey)\b", lines[0], re.IGNORECASE):
        body = "\n".join([greeting] + lines[1:]).strip()
    else:
        body = f"{greeting}\n\n{original}".strip()

    # Add only factual context the user supplied for this recipient.
    context_lines = []
    if company:
        context_lines.append(f"company: {company}")
    if role:
        context_lines.append(f"role: {role}")
    if company_description:
        context_lines.append(f"context: {company_description[:500]}")
    if additional_context:
        context_lines.append(f"additional context: {additional_context[:500]}")

    if company_description or additional_context or role:
        body = (
            f"{greeting}\n\n"
            f"I'm reaching out regarding {role or 'an opportunity'} at {company or 'your company'}"
            + (f". I noted: {company_description[:400]}" if company_description else "")
            + (f" {additional_context[:400]}" if additional_context else "")
            + ".\n\n"
            + (body if body.startswith(original) else "\n".join(body.splitlines()[2:]).strip())
        ).strip()

    links = _contact_links_block(profile)
    if links and links not in body:
        body = f"{body}\n\n{links}"
    if name and name.lower() not in body.lower():
        body = f"{body}\n\nBest regards,\n{name}"

    subject_parts = [p for p in (purpose or role or "Reaching out", company, name) if p]
    subject = " - ".join(subject_parts)[:280] or "Reaching out"
    sparse = not (company_description or additional_context or contact.get("recipient_name") or role)
    notes = reason or (
        "Conservative template personalization: used only your profile, original draft, "
        "and fields supplied in the contact row; no assumptions about the recipient."
    )
    return {
        "subject": subject,
        "body": body,
        "personalization_notes": notes,
        "conservative": True,
        "mode": "template",
        "sparse_contact": sparse,
    }


def get_user_ai_provider(db, user_id: str, name_override: str = "") -> AIProvider | None:
    """Prefer the user's own encrypted AI credentials; fall back to server configuration."""
    from backend.app.models import Integration
    from backend.app.security import decrypt_secret

    row = (
        db.query(Integration)
        .filter(Integration.user_id == user_id, Integration.provider == "ai", Integration.status == "connected")
        .first()
    )
    if row and row.encrypted_credentials:
        try:
            creds = __import__("json").loads(decrypt_secret(row.encrypted_credentials))
        except (ValueError, TypeError):
            return None
        name = name_override or creds.get("provider") or "none"
        if name in {"none", "template", ""}:
            return None
        if name != creds.get("provider"):
            # User explicitly chose another provider; only use server config for that provider.
            return get_provider(name)
        api_key = creds.get("api_key") or ""
        if not api_key:
            return None
        try:
            return provider_from_credentials(name, api_key, creds.get("model", ""))
        except AIError:
            return None
    return get_provider(name_override or None)


def personalize_email(
    profile: dict[str, Any],
    draft: dict[str, Any],
    contact: dict[str, Any],
    resume_facts: dict[str, Any] | None = None,
    provider: AIProvider | None = None,
    tone_override: str = "",
) -> dict[str, Any]:
    """Generate a personalized email; never fabricates facts or sends anything."""
    resume_facts = resume_facts or {}
    do_not_change = [clean_text(str(p), 300) for p in (draft.get("do_not_change") or []) if clean_text(str(p), 300)]
    sparse = not any([
        contact.get("recipient_name"),
        contact.get("job_role"),
        contact.get("company_description"),
        contact.get("additional_context"),
    ])

    if provider is None:
        provider = get_provider(draft.get("ai_provider") or None)

    if provider is not None:
        payload = {
            "USER_PROFILE": {
                "full_name": profile.get("full_name", ""),
                "email_address": profile.get("email_address", ""),
                "phone": profile.get("phone", ""),
                "education": profile.get("education", ""),
                "current_role": profile.get("current_role", ""),
                "skills": profile.get("skills", []),
                "projects": profile.get("projects", []),
                "experience": profile.get("experience", []),
                "achievements": profile.get("achievements", []),
                "technologies": profile.get("technologies", []),
                "portfolio_url": profile.get("portfolio_url", ""),
                "github_url": profile.get("github_url", ""),
                "linkedin_url": profile.get("linkedin_url", ""),
                "additional_info": profile.get("additional_info", ""),
                "resume_summary": profile.get("resume_summary", "") or resume_facts.get("summary", ""),
            },
            "USER_ORIGINAL_COLD_EMAIL": {
                "body": draft.get("original_body", ""),
                "purpose": draft.get("purpose", ""),
                "target_job_role": draft.get("target_job_role", ""),
                "tone": tone_override or draft.get("tone", "professional"),
                "important_points": draft.get("important_points", []),
                "do_not_change": do_not_change,
                "desired_length": draft.get("desired_length", "medium"),
            },
            "RECIPIENT_INFORMATION": {
                "recipient_name": contact.get("recipient_name", ""),
                "company": contact.get("company", ""),
                "job_role": contact.get("job_role", ""),
                "company_description": contact.get("company_description", ""),
                "additional_context": contact.get("additional_context", ""),
            },
            "SPARSE_RECIPIENT_INFORMATION": sparse,
        }
        try:
            raw = provider.complete_json(
                PERSONALIZE_SYSTEM,
                "Generate one personalized email as JSON for the following data:\n" + __import__("json").dumps(payload, ensure_ascii=False, indent=2),
                max_tokens=2500,
            )
            subject = clean_text(str(raw.get("subject") or ""), 280)
            body = clean_text(str(raw.get("body") or ""), 20_000)
            notes = clean_text(str(raw.get("personalization_notes") or ""), 1000)
            if subject and body:
                body, guard_notes = _sanitize_generated_body(
                    body, profile, draft.get("original_body", ""), do_not_change, contact.get("email", "")
                )
                notes = " ".join(n for n in [notes] + guard_notes if n)
                if body:
                    if sparse and not raw.get("conservative", True):
                        notes = (notes + " Marked conservative due to limited recipient details.").strip()
                    return {
                        "subject": subject,
                        "body": body,
                        "personalization_notes": notes or "AI-personalized from your profile, draft, and recipient fields.",
                        "conservative": bool(raw.get("conservative", False)) or sparse,
                        "mode": "ai",
                        "sparse_contact": sparse,
                    }
            reason = " ".join(
                ["AI output failed safety checks; used conservative template."]
                + guard_notes
            )
        except AIError as exc:
            reason = f"AI provider unavailable ({exc}); used conservative template fallback."
    else:
        reason = "No AI provider configured; used conservative template fallback with profile variables."

    return template_personalize(profile, draft, contact, reason)
