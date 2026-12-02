"""The frontend pages Supabase's auth emails link to.

The Reset Password and Confirm signup templates (supabase/templates/) build
their link as `{{ .RedirectTo }}?token_hash=...&type=...`, where RedirectTo is
the page the backend passes. A page that is unreachable, or already carries a
query string, yields a link that cannot work — and Supabase replaces a page
missing from its allow-list with the Site URL, which is how users ended up on
the homepage (issues #81, #82). The allow-list and templates live in the
Supabase dashboard; this checks the half that lives here.
"""

from urllib.parse import urlsplit

from app.infrastructure.observability.logging_setup import log


def email_link_problems(
    environment: str, password_reset_redirect: str, email_confirm_redirect: str
) -> list[str]:
    """What is wrong with the pages, one line per problem; empty when fine."""
    problems = []
    for name, url in (
        ("PASSWORD_RESET_REDIRECT", password_reset_redirect),
        ("EMAIL_CONFIRM_REDIRECT", email_confirm_redirect),
    ):
        problem = _problem(url, environment == "production")
        if problem:
            problems.append(f"{name}={url!r}: {problem}")
    return problems


def _problem(url: str, production: bool) -> str | None:
    try:
        parts = urlsplit(url)
    except ValueError:
        return "is not a valid URL"
    if parts.query or parts.fragment:
        return "must have no query or fragment; the email appends ?token_hash=..."
    if production:
        if parts.scheme != "https" or not parts.netloc:
            return "must be an https URL in production"
        if parts.hostname in ("localhost", "127.0.0.1"):
            return "must not be localhost in production"
        if parts.path in ("", "/"):
            return "must be the frontend page, not the site root"
    return None


def log_email_link_problems(
    environment: str, password_reset_redirect: str, email_confirm_redirect: str
) -> None:
    """Logged, not raised: a bad link page breaks two emails, not the API."""
    for problem in email_link_problems(
        environment, password_reset_redirect, email_confirm_redirect
    ):
        log.error("config.email_link_misconfigured", problem=problem)
