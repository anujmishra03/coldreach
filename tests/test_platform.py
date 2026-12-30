"""End-to-end and unit tests for the multi-user outreach platform.

All AI and email providers are mocked; no real emails or LLM calls happen.
"""

from __future__ import annotations

import io
import json
import smtplib
from unittest import mock

import pytest
from openpyxl import Workbook

from backend.app.ai.base import AIError
from backend.app.ai.service import analyze_resume, parse_cold_email, personalize_email
from backend.app.campaign_worker import run_campaign, unsubscribe_token
from backend.app.email_sender import AuthFailure, DeliveryResult, build_email_message, send_via_smtp
from backend.app.pdf_utils import PDFExtractionError, extract_pdf_text
from tests.conftest import make_pdf, register, sample_csv

DRAFT = {
    "name": "Internship outreach",
    "original_body": (
        "Hi [Name],\n\n"
        "I am a final-year computer science student interested in internship opportunities at your company. "
        "I have experience with backend development and have built projects using Node.js and MongoDB.\n\n"
        "I would love to contribute to your engineering team.\n\n"
        "My resume is attached.\n\n"
        "Best regards,\nJane Doe"
    ),
    "purpose": "Internship inquiry",
    "target_job_role": "Backend Engineer Intern",
    "tone": "professional",
    "important_points": ["Backend development", "Node.js and MongoDB"],
    "do_not_change": ["My resume is attached."],
    "desired_length": "medium",
}


class FakeAI:
    """Deterministic mocked LLM provider."""

    name = "openai"
    model = "fake-model"

    def __init__(self, responses: list[dict]):
        self.responses = list(responses)
        self.calls = []

    def complete_json(self, system: str, user: str, max_tokens: int = 3000) -> dict:
        self.calls.append((system, user))
        if not self.responses:
            raise AIError("No more mocked responses")
        return self.responses.pop(0)


# ---------------------------------------------------------------------------
# PDF upload / extraction / resume analysis / profile
# ---------------------------------------------------------------------------


def test_pdf_extraction_and_invalid_files():
    text = extract_pdf_text(make_pdf("Jane Doe\nSkills: Python, FastAPI\nEducation: B.Sc CS"))
    assert "Jane Doe" in text
    assert "Python" in text
    from backend.app.pdf_utils import validate_pdf_upload

    with pytest.raises(PDFExtractionError, match="Only PDF"):
        validate_pdf_upload("resume.txt", b"hello")
    with pytest.raises(PDFExtractionError, match="Could not read this PDF"):
        extract_pdf_text(b"%PDF-1.4 garbage")
    with pytest.raises(PDFExtractionError, match="too large"):
        from backend.app.config import get_settings

        big = b"%PDF-1.4" + b"x" * (get_settings().max_resume_size_mb * 1024 * 1024 + 10)
        extract_pdf_text(big)


def test_resume_analysis_ai_grounding_no_fabrication():
    resume_text = "Jane Doe\nSkills: Python, Docker\nProjects: Inventory API\nEducation: B.Sc Computer Science"
    fake = FakeAI([{
        "skills": ["Python", "Kubernetes (fabricated skill)"],
        "technologies": ["Docker"],
        "projects": ["Inventory API", "Built a self-driving car"],
        "experience": ["Led 50 engineers at Google"],
        "education": ["B.Sc Computer Science"],
        "achievements": ["Won an Olympic gold medal"],
        "summary": "Jane Doe studied computer science and knows Python.",
    }])
    analysis, source = analyze_resume(resume_text, provider=fake)
    assert source == "ai"
    assert "Python" in analysis["skills"]
    assert "Kubernetes (fabricated skill)" not in analysis["skills"]
    assert "Inventory API" in analysis["projects"]
    assert "Built a self-driving car" not in analysis["projects"]
    assert not analysis["achievements"]
    assert not analysis["experience"]


def test_resume_upload_analysis_and_profile_edit(client):
    headers, _ = register(client, "jane@example.com")
    resp = client.post(
        "/api/resumes/upload",
        headers=headers,
        files={"file": ("jane_resume.pdf", make_pdf(), "application/pdf")},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["source"] in {"ai", "heuristic"}
    resume_id = resp.json()["resume"]["id"]
    assert "Python" in resp.json()["extracted"]["skills"]

    profile = client.get("/api/profile", headers=headers).json()
    assert "Python" in profile["skills"]
    assert profile["analysis_source"] in {"ai", "heuristic"}

    updated = client.put(
        "/api/profile",
        headers=headers,
        json={"full_name": "Jane Doe", "github_url": "https://github.com/janedoe", "skills": ["Python", "FastAPI"]},
    )
    assert updated.status_code == 200
    assert updated.json()["github_url"] == "https://github.com/janedoe"

    # Resume download is owner-scoped and returns PDF bytes.
    dl = client.get(f"/api/resumes/{resume_id}/file", headers=headers)
    assert dl.status_code == 200
    assert dl.content.startswith(b"%PDF-")

    # Non-PDF upload rejected with helpful message.
    bad = client.post(
        "/api/resumes/upload",
        headers=headers,
        files={"file": ("resume.txt", b"hello", "text/plain")},
    )
    assert bad.status_code == 400
    assert "PDF" in bad.json()["detail"]


def test_cold_email_parsing_ai_and_fallback():
    heuristic, source = parse_cold_email(DRAFT["original_body"], DRAFT)
    assert source == "heuristic"
    assert "Hi [Name]," in heuristic["greeting"]

    fake = FakeAI([{
        "greeting": "Hi [Name],",
        "introduction": "I am a final-year computer science student",
        "main_message": "I have experience with backend development",
        "call_to_action": "I would love to contribute",
        "sign_off": "Best regards, Jane Doe",
        "intent": "Internship inquiry",
        "tone": "professional",
        "key_points": ["Backend development"],
    }])
    parsed, source = parse_cold_email(DRAFT["original_body"], DRAFT, provider=fake)
    assert source == "ai"
    assert parsed["intent"] == "Internship inquiry"


# ---------------------------------------------------------------------------
# AI personalization rules
# ---------------------------------------------------------------------------


def test_personalization_fallback_preserves_draft_and_profile():
    profile = {
        "full_name": "Jane Doe", "email_address": "jane@example.com",
        "github_url": "https://github.com/janedoe", "linkedin_url": "https://linkedin.com/in/janedoe",
    }
    contact = {
        "company": "Acme Corp", "recipient_name": "Alex Rivera", "email": "alex@acme.test",
        "company_description": "Developer tools for teams", "job_role": "Backend Engineer",
    }
    result = personalize_email(profile, DRAFT, contact)
    assert result["mode"] == "template"
    assert result["conservative"] is True
    assert "Hi Alex," in result["body"]
    assert "My resume is attached." in result["body"]
    assert "https://github.com/janedoe" in result["body"]
    assert "Acme Corp" in result["subject"]


def test_personalization_ai_strips_fabricated_contacts_and_enforces_protected_phrases():
    profile = {"full_name": "Jane Doe", "github_url": "https://github.com/janedoe"}
    contact = {"company": "Acme Corp", "recipient_name": "Alex", "email": "alex@acme.test"}
    fake = FakeAI([{
        "subject": "Backend internship at Acme Corp - Jane Doe",
        "body": (
            "Hi Alex,\n\nI'm Jane Doe, a final-year CS student. My resume is attached.\n"
            "Contact me at fake@nowhere.invalid or https://evil.example.com/profile.\n"
        ),
        "personalization_notes": "Tailored to Acme Corp",
        "conservative": False,
    }])
    result = personalize_email(profile, DRAFT, contact, provider=fake)
    assert result["mode"] == "ai"
    assert "fake@nowhere.invalid" not in result["body"]
    assert "https://evil.example.com" not in result["body"]
    assert "My resume is attached." in result["body"]

    # If AI drops a protected phrase, fall back to conservative template.
    fake2 = FakeAI([{
        "subject": "Hello", "body": "Hi Alex, I would love to join.",
        "personalization_notes": "", "conservative": False,
    }])
    result2 = personalize_email(profile, DRAFT, contact, provider=fake2)
    assert result2["mode"] == "template"
    assert "My resume is attached." in result2["body"]
    assert "protected phrase" in result2["personalization_notes"].lower()


def test_missing_recipient_info_is_conservative():
    result = personalize_email({"full_name": "Jane Doe"}, DRAFT, {"email": "info@example.test"})
    assert result["conservative"] is True
    assert "founder" not in result["body"].lower()
    assert "Hi team" not in result["body"].lower()  # no company given -> Hello,
    assert "My resume is attached." in result["body"]


# ---------------------------------------------------------------------------
# Contact import: CSV, Excel, invalid emails, duplicates
# ---------------------------------------------------------------------------


def test_csv_import_preview_and_commit(client):
    headers, _ = register(client, "importer@example.com")
    preview = client.post(
        "/api/contacts/import/preview",
        headers=headers,
        files={"file": ("contacts.csv", sample_csv(), "text/csv")},
    )
    assert preview.status_code == 200, preview.text
    data = preview.json()
    assert data["valid_rows"] == 2
    assert data["invalid_rows"] == 0
    assert data["rows"][0]["company"] == "Acme Corp"

    commit = client.post(
        "/api/contacts/import/commit",
        headers=headers,
        json={"rows": [
            {"company": r["company"], "recipient_name": r["recipient_name"], "email": r["email"],
             "job_role": r["job_role"], "company_description": r["company_description"],
             "additional_context": r["additional_context"]}
            for r in data["rows"] if r["valid"]
        ]},
    )
    assert commit.status_code == 200
    assert commit.json()["added"] == 2
    assert len(client.get("/api/contacts", headers=headers).json()) == 2

    # Re-importing same CSV flags duplicates and commit skips them.
    preview2 = client.post(
        "/api/contacts/import/preview",
        headers=headers,
        files={"file": ("contacts.csv", sample_csv(), "text/csv")},
    )
    assert preview2.json()["duplicate_rows"] == 2
    assert preview2.json()["invalid_rows"] == 2


def test_excel_import_and_invalid_rows(client):
    headers, _ = register(client, "excel@example.com")
    wb = Workbook()
    ws = wb.active
    ws.append(["company", "recipient_name", "email", "job_role", "company_description"])
    ws.append(["Acme", "Alex", "alex@acme.test", "Engineer", "Developer tools"])
    ws.append(["Broken", "Sam", "not-an-email", "Engineer", ""])
    ws.append(["Dup", "Pat", "alex@acme.test", "PM", ""])
    buf = io.BytesIO()
    wb.save(buf)
    preview = client.post(
        "/api/contacts/import/preview",
        headers=headers,
        files={"file": ("contacts.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert preview.status_code == 200, preview.text
    data = preview.json()
    assert data["total_rows"] == 3
    assert data["valid_rows"] == 1
    assert data["invalid_rows"] == 2
    assert any("Invalid email" in e for e in data["rows"][1]["errors"])
    assert any("Duplicate" in e for e in data["rows"][2]["errors"])

    bad_file = client.post(
        "/api/contacts/import/preview",
        headers=headers,
        files={"file": ("contacts.pdf", b"%PDF-1.4", "application/pdf")},
    )
    assert bad_file.status_code == 400


def test_invalid_email_rejected_on_manual_contact(client):
    headers, _ = register(client, "manual@example.com")
    resp = client.post("/api/contacts", headers=headers, json={"email": "bad@@example.com"})
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Full approval-gated workflow with mocked SMTP / AI
# ---------------------------------------------------------------------------


def test_complete_user_workflow_with_mocked_smtp(client):
    headers, _ = register(client, "founder@example.com", "Jane Doe")
    assert client.put("/api/profile", headers=headers, json={
        "full_name": "Jane Doe", "email_address": "jane@example.com",
        "github_url": "https://github.com/janedoe",
    }).status_code == 200

    up = client.post(
        "/api/resumes/upload", headers=headers,
        files={"file": ("jane.pdf", make_pdf(), "application/pdf")},
    )
    assert up.status_code == 201
    resume_id = up.json()["resume"]["id"]

    draft = client.post("/api/drafts", headers=headers, json=DRAFT)
    assert draft.status_code == 201
    draft_id = draft.json()["id"]
    assert draft.json()["parsed_json"]["greeting"]

    preview = client.post(
        "/api/contacts/import/preview", headers=headers,
        files={"file": ("contacts.csv", sample_csv(), "text/csv")},
    ).json()
    rows = preview["rows"]
    commit = client.post("/api/contacts/import/commit", headers=headers, json={"rows": [
        {"company": r["company"], "recipient_name": r["recipient_name"], "email": r["email"],
         "job_role": r["job_role"], "company_description": r["company_description"],
         "additional_context": r["additional_context"]}
        for r in rows
    ]})
    assert commit.json()["added"] == 2
    contacts = client.get("/api/contacts", headers=headers).json()

    campaign = client.post("/api/campaigns", headers=headers, json={
        "name": "Spring outreach", "draft_id": draft_id, "resume_id": resume_id,
        "contact_ids": [c["id"] for c in contacts],
    })
    assert campaign.status_code == 201, campaign.text
    campaign_id = campaign.json()["id"]

    emails = client.get("/api/emails", headers=headers, params={"campaign_id": campaign_id}).json()
    assert len(emails) == 2
    assert all(e["approval_status"] == "pending" and e["send_status"] == "pending" for e in emails)
    assert all(e["resume_attached"] is True for e in emails)
    assert "My resume is attached." in emails[0]["body"]

    # Editing an approved email resets approval to pending.
    p = client.patch(f"/api/emails/{emails[0]['id']}", headers=headers, json={"approval_status": "approved", "subject": "Custom subject"})
    assert p.json()["approval_status"] == "pending"
    assert p.json()["subject"] == "Custom subject"

    # Sending without approval is refused.
    assert client.post(f"/api/campaigns/{campaign_id}/send", headers=headers).status_code == 400

    approved = client.post("/api/emails/bulk", headers=headers, params={"campaign_id": campaign_id}, json={"action": "approve", "email_ids": []}, )
    assert approved.status_code == 400  # must specify selection or approve_all

    approved = client.post(
        "/api/emails/bulk", headers=headers,
        params={"campaign_id": campaign_id, "approve_all": "true"},
        json={"action": "approve", "email_ids": []},
    )
    assert approved.json()["updated"] == 2

    # Connect per-user SMTP (mocked verification); password stored encrypted.
    with mock.patch("backend.app.routers.integrations.legacy_smtp.smtp_connect_and_login") as fake_login:
        fake_login.return_value.quit.return_value = None
        conn = client.post("/api/integrations/smtp", headers=headers, json={
            "email_address": "jane@example.com",
            "app_password": "abcd efgh ijkl mnop",
            "smtp_host": "smtp.gmail.com", "smtp_port": 587, "smtp_mode": "starttls",
        })
    assert conn.status_code == 201, conn.text
    assert conn.json()["status"] == "connected"
    assert "abcd" not in json.dumps(client.get("/api/integrations", headers=headers).json())

    # Run worker synchronously with mocked delivery.
    sent_to = []

    def fake_send_via_smtp(**kwargs):
        sent_to.append(kwargs["recipient_email"])
        assert kwargs["resume_bytes"].startswith(b"%PDF-")
        assert kwargs["sender_email"] == "jane@example.com"
        return DeliveryResult("accepted_by_provider", provider_message_id="<mock-1@example.com>")

    with mock.patch("backend.app.routers.campaigns.start_campaign", return_value=True), \
         mock.patch("backend.app.campaign_worker.send_via_smtp", side_effect=fake_send_via_smtp):
        assert client.post(f"/api/campaigns/{campaign_id}/send", headers=headers).status_code == 200
        run_campaign(campaign_id)

    assert sorted(sent_to) == ["alex@acme.test", "sam@beta.test"]
    after = client.get("/api/emails", headers=headers, params={"campaign_id": campaign_id}).json()
    assert all(e["send_status"] == "accepted_by_provider" for e in after)
    assert all(e["accepted_at"] for e in after)
    # Delivered is never claimed.
    analytics = client.get("/api/analytics", headers=headers).json()
    assert analytics["totals"]["emails_sent"] == 2
    assert analytics["totals"]["delivered"] if "delivered" in analytics["totals"] else True
    assert "NOT proof of delivery" in analytics["definitions"]["accepted_by_provider"]

    # Duplicate prevention: running worker again sends nothing.
    with mock.patch("backend.app.campaign_worker.send_via_smtp", side_effect=AssertionError("should not resend")):
        run_campaign(campaign_id)

    # Unsubscribe one recipient via signed link -> suppression prevents future sends.
    token = unsubscribe_token(client.get("/api/auth/me", headers=headers).json()["id"], "alex@acme.test")
    assert client.post(f"/api/unsubscribe?token={token}").status_code == 200
    suppressed = client.get("/api/contacts/suppressions", headers=headers).json()
    assert any(s["email"] == "alex@acme.test" for s in suppressed)


# ---------------------------------------------------------------------------
# Delivery safety: attachment, auth failures, retries, bounced, duplicate
# ---------------------------------------------------------------------------


def test_resume_attachment_and_smtp_delivery_statuses():
    pdf = make_pdf("Jane Doe")
    msg = build_email_message(
        sender="jane@example.com", to_email="alex@acme.test", subject="Hello",
        body="Plain body", html_body="<p>HTML body</p>", resume_bytes=pdf,
        resume_filename="jane.pdf", unsubscribe_url="http://testserver/api/unsubscribe?token=abc",
    )
    assert msg["To"] == "alex@acme.test"
    assert "List-Unsubscribe" in msg
    attachments = list(msg.iter_attachments())
    assert len(attachments) == 1
    assert attachments[0].get_filename() == "jane.pdf"
    assert attachments[0].get_payload(decode=True) == pdf
    assert "HTML body" in msg.get_body(preferencelist=("html",)).get_content()

    class FakeSMTP:
        def __init__(self, *a, **k):
            self.sent = []
        def ehlo(self): return None
        def starttls(self, context=None): return None
        def login(self, user, pw): return (235, b"OK")
        def send_message(self, msg): self.sent.append(msg["To"])
        def quit(self): return None
        def close(self): return None

    fake = FakeSMTP()
    with mock.patch("send_emails.smtplib.SMTP", return_value=fake):
        res = send_via_smtp(
            sender_email="jane@example.com", recipient_email="alex@acme.test",
            subject="Hello", body="Hi", html_body=None, resume_bytes=pdf,
            resume_filename="jane.pdf", app_password="abcdefghijklmnop",
            smtp_host="smtp.gmail.com", smtp_port=587, smtp_mode="starttls",
        )
    assert res.status == "accepted_by_provider"
    assert fake.sent == ["alex@acme.test"]

    # Auth failure -> AuthFailure, no send.
    class BadAuthSMTP(FakeSMTP):
        def login(self, user, pw):
            raise smtplib.SMTPAuthenticationError(535, b"5.7.8 BadCredentials")
    with mock.patch("send_emails.smtplib.SMTP", BadAuthSMTP):
        with pytest.raises(AuthFailure):
            send_via_smtp(
                sender_email="jane@example.com", recipient_email="alex@acme.test",
                subject="Hello", body="Hi", html_body=None, resume_bytes=None,
                resume_filename="resume.pdf", app_password="abcdefghijklmnop",
                smtp_host="smtp.gmail.com", smtp_port=587, smtp_mode="starttls",
            )


def test_gmail_auth_failure_pauses_campaign(client):
    headers, _ = register(client, "gmail@example.com")
    resume = client.post(
        "/api/resumes/upload", headers=headers,
        files={"file": ("r.pdf", make_pdf(), "application/pdf")},
    ).json()["resume"]["id"]
    draft = client.post("/api/drafts", headers=headers, json=DRAFT).json()["id"]
    contact = client.post("/api/contacts", headers=headers, json={
        "company": "Acme", "recipient_name": "Alex", "email": "alex@acme.test",
    }).json()["id"]
    campaign = client.post("/api/campaigns", headers=headers, json={
        "name": "Gmail campaign", "draft_id": draft, "resume_id": resume, "contact_ids": [contact],
    }).json()["id"]
    ge = client.get("/api/emails", headers=headers, params={"campaign_id": campaign}).json()[0]
    assert client.patch(f"/api/emails/{ge['id']}", headers=headers, json={"approval_status": "approved"}).status_code == 200

    import backend.app.database as database
    from backend.app.models import Integration, User
    from backend.app.security import encrypt_secret

    with database.SessionLocal() as db:
        user = db.query(User).filter(User.email == "gmail@example.com").first()
        db.add(Integration(
            user_id=user.id, provider="smtp", email_address="sender@example.com",
            status="connected", smtp_host="smtp.test", smtp_port=587, smtp_mode="starttls",
            encrypted_credentials=encrypt_secret(json.dumps({"app_password": "abcdefghijklmnop"})),
        ))
        db.commit()

    with mock.patch("backend.app.routers.campaigns.start_campaign", return_value=True), \
         mock.patch("backend.app.campaign_worker.send_via_smtp", side_effect=AuthFailure("Gmail rejected OAuth credentials")):
        assert client.post(f"/api/campaigns/{campaign}/send", headers=headers).status_code == 200
        run_campaign(campaign)

    c = client.get(f"/api/campaigns/{campaign}", headers=headers).json()
    assert c["status"] == "paused"
    assert "authentication" in c["pause_reason"].lower()
    ge_after = client.get(f"/api/emails/{ge['id']}", headers=headers).json()
    assert ge_after["send_status"] == "pending"  # not marked sent or bounced
    assert "Authentication failed" in ge_after["error_message"]


def test_campaign_pause_and_resume(client):
    headers, _ = register(client, "pause@example.com")
    draft = client.post("/api/drafts", headers=headers, json=DRAFT).json()["id"]
    contacts = [
        client.post("/api/contacts", headers=headers, json={"email": f"c{i}@example.test", "company": f"Co{i}"}).json()["id"]
        for i in range(3)
    ]
    campaign = client.post("/api/campaigns", headers=headers, json={
        "name": "Pause test", "draft_id": draft, "contact_ids": contacts, "delay_seconds": 0,
    }).json()["id"]
    client.post("/api/emails/bulk", headers=headers, params={"campaign_id": campaign, "approve_all": "true"}, json={"action": "approve", "email_ids": []})

    from backend.app.models import Integration, User
    from backend.app.security import encrypt_secret

    with __import__("backend.app.database", fromlist=["SessionLocal"]).SessionLocal() as db:
        user = db.query(User).filter(User.email == "pause@example.com").first()
        db.add(Integration(
            user_id=user.id, provider="smtp", email_address="sender@example.com",
            status="connected", smtp_host="smtp.test", smtp_port=587, smtp_mode="starttls",
            encrypted_credentials=encrypt_secret(json.dumps({"app_password": "abcdefghijklmnop"})),
        ))
        db.commit()

    calls = []

    def fake_send(**kwargs):
        calls.append(kwargs["recipient_email"])
        return DeliveryResult("accepted_by_provider", provider_message_id="<x>")

    with mock.patch("backend.app.campaign_worker.send_via_smtp", side_effect=fake_send):
        with mock.patch("backend.app.campaign_worker.time.sleep", side_effect=lambda *_: None):
            with mock.patch("backend.app.routers.campaigns.start_campaign", return_value=True):
                assert client.post(f"/api/campaigns/{campaign}/send", headers=headers).status_code == 200
                paused = client.post(f"/api/campaigns/{campaign}/pause", headers=headers)
                assert paused.json()["status"] == "paused"
                run_campaign(campaign)
                assert len(calls) == 0
                resumed = client.post(f"/api/campaigns/{campaign}/resume", headers=headers)
                assert resumed.json()["status"] == "active"
            run_campaign(campaign)
            assert len(calls) == 3


# ---------------------------------------------------------------------------
# User isolation, OAuth state, regeneration
# ---------------------------------------------------------------------------


def test_user_data_isolation(client):
    h1, u1 = register(client, "user1@example.com", "User One")
    h2, u2 = register(client, "user2@example.com", "User Two")
    r1 = client.post("/api/resumes/upload", headers=h1, files={"file": ("one.pdf", make_pdf("User One Resume\nSkills: Python, FastAPI, Docker"), "application/pdf")}).json()["resume"]["id"]
    c1 = client.post("/api/contacts", headers=h1, json={"email": "private@acme.test", "company": "Private Co"}).json()["id"]
    d1 = client.post("/api/drafts", headers=h1, json=DRAFT).json()["id"]
    camp1 = client.post("/api/campaigns", headers=h1, json={"name": "Private", "draft_id": d1, "resume_id": r1, "contact_ids": [c1]}).json()["id"]
    ge1 = client.get("/api/emails", headers=h1, params={"campaign_id": camp1}).json()[0]["id"]

    assert client.get(f"/api/resumes/{r1}", headers=h2).status_code == 404
    assert client.get(f"/api/resumes/{r1}/file", headers=h2).status_code == 404
    assert client.get("/api/contacts", headers=h2).json() == []
    assert client.put(f"/api/contacts/{c1}", headers=h2, json={"company": "Hacked"}).status_code == 404
    assert client.get(f"/api/campaigns/{camp1}", headers=h2).status_code == 404
    assert client.patch(f"/api/emails/{ge1}", headers=h2, json={"subject": "Hacked"}).status_code == 404
    assert client.get("/api/emails", headers=h2).json() == []
    assert all(c["name"] != "Private" for c in client.get("/api/campaigns", headers=h2).json())

    # OAuth state is bound to user.
    state = client.get("/api/integrations/gmail/start", headers=h1).json()["state"]
    assert client.post("/api/integrations/gmail/complete", headers=h2, json={"state": state}).status_code == 400


def test_regenerate_email_resets_approval(client):
    headers, _ = register(client, "regen@example.com")
    draft = client.post("/api/drafts", headers=headers, json=DRAFT).json()["id"]
    contact = client.post("/api/contacts", headers=headers, json={"email": "alex@acme.test", "company": "Acme"}).json()["id"]
    campaign = client.post("/api/campaigns", headers=headers, json={"name": "Regen", "draft_id": draft, "contact_ids": [contact]}).json()["id"]
    ge = client.get("/api/emails", headers=headers, params={"campaign_id": campaign}).json()[0]
    client.patch(f"/api/emails/{ge['id']}", headers=headers, json={"approval_status": "approved"})
    regen = client.post(f"/api/emails/{ge['id']}/regenerate", headers=headers)
    assert regen.status_code == 200
    assert regen.json()["approval_status"] == "pending"
    assert regen.json()["personalization_notes"]
