"""The Supabase email templates kept in the repo, and the startup check on the
pages their links open."""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.features.auth.email_links import email_link_problems, log_email_link_problems

# Pasted into Supabase Auth → Email Templates; see supabase/README.md.
TEMPLATES_DIR = Path(__file__).parents[4] / "supabase" / "templates"

PRODUCTION = {
    "environment": "production",
    "password_reset_redirect": "https://lexchain.me/reset-password",
    "email_confirm_redirect": "https://lexchain.me/verify-email",
}


def template(name: str) -> str:
    return (TEMPLATES_DIR / name).read_text()


# === Templates ===


@pytest.mark.parametrize(
    "name, link",
    [
        (
            "reset-password.html",
            "{{ .RedirectTo }}?token_hash={{ .TokenHash }}&amp;type=recovery",
        ),
        (
            "confirm-signup.html",
            "{{ .RedirectTo }}?token_hash={{ .TokenHash }}&amp;type=email",
        ),
    ],
)
def test_each_template_hands_the_unspent_token_to_the_frontend_page(name, link):
    html = template(name)

    assert f'href="{link}"' in html
    # ConfirmationURL spends the token at Supabase and lands on the Site URL.
    assert "ConfirmationURL" not in html
    assert "{{ .Token }}" not in html


@pytest.mark.parametrize("name", ["reset-password.html", "confirm-signup.html"])
def test_each_template_is_branded_and_self_contained(name):
    html = template(name)

    assert "LexChain" in html
    assert "<script" not in html
    # The logo is the only picture: a public https URL, never inline data.
    assert all(
        src.startswith("https://") for src in re.findall(r'<img[^>]*src="([^"]*)"', html)
    )
    assert "notary" not in html.lower()


def test_the_templates_dir_is_in_the_repo():
    assert TEMPLATES_DIR.is_dir()
    assert {p.name for p in TEMPLATES_DIR.glob("*.html")} >= {
        "reset-password.html",
        "confirm-signup.html",
    }
    assert (TEMPLATES_DIR.parent / "README.md").is_file()


# === Startup check ===


def test_production_pages_on_the_frontend_pass():
    assert email_link_problems(**PRODUCTION) == []


@pytest.mark.parametrize(
    "setting, value, complaint",
    [
        ("password_reset_redirect", "http://localhost:3000/reset-password", "https"),
        ("password_reset_redirect", "https://localhost/reset-password", "localhost"),
        ("password_reset_redirect", "https://lexchain.me/", "page"),
        ("password_reset_redirect", "https://lexchain.me/reset-password?x=1", "query"),
        ("email_confirm_redirect", "https://lexchain.me/verify-email#top", "query"),
        ("email_confirm_redirect", "lexchain.me/verify-email", "https"),
        ("email_confirm_redirect", "https://[bad/verify-email", "valid URL"),
    ],
)
def test_a_production_page_that_would_break_the_link_is_named(
    setting, value, complaint
):
    [problem] = email_link_problems(**{**PRODUCTION, setting: value})

    assert setting.upper() in problem
    assert complaint in problem


def test_localhost_is_fine_outside_production():
    assert (
        email_link_problems(
            environment="development",
            password_reset_redirect="http://localhost:3000/reset-password",
            email_confirm_redirect="http://localhost:3000/verify-email",
        )
        == []
    )


def test_a_query_string_breaks_the_link_anywhere():
    # The template appends "?token_hash=...", so a second "?" garbles it.
    [problem] = email_link_problems(
        environment="development",
        password_reset_redirect="http://localhost:3000/reset-password?next=/",
        email_confirm_redirect="http://localhost:3000/verify-email",
    )

    assert "query" in problem


def test_problems_are_logged_without_stopping_startup(monkeypatch):
    logged = []
    monkeypatch.setattr(
        "app.features.auth.email_links.log",
        SimpleNamespace(error=lambda *a, **k: logged.append((a, k))),
    )

    log_email_link_problems(**{**PRODUCTION, "password_reset_redirect": "http://lexchain.me/reset-password"})

    [(args, fields)] = logged
    assert args == ("config.email_link_misconfigured",)
    assert "PASSWORD_RESET_REDIRECT" in fields["problem"]
