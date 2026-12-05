# Supabase Auth email setup

LexChain's sign-up confirmation and password-reset emails come from Supabase
Auth. Their content and the allowed redirect pages are set in the Supabase
dashboard, not in code, so this folder holds the source of truth. Copy from here,
and change it here first. `backend/tests/features/auth/test_email_links.py` checks
the templates.

Both emails hand the frontend page an **unspent** `token_hash`, and the page posts
it to the backend, which verifies it with Supabase. Supabase's stock
`{{ .ConfirmationURL }}` instead spends the token on Supabase's own domain, then
sends the user to the Site URL, which is the homepage. That was the bug in
issues #81 and #82.

| Email | Template | Frontend page (backend `.env`) | Link | Backend call |
|---|---|---|---|---|
| Confirm signup (sign-up and resend) | `templates/confirm-signup.html` | `EMAIL_CONFIRM_REDIRECT` → `/verify-email` | `?token_hash=…&type=email` | `POST /auth/verify-email` |
| Reset Password | `templates/reset-password.html` | `PASSWORD_RESET_REDIRECT` → `/reset-password` | `?token_hash=…&type=recovery` | `POST /auth/password-reset` |

## Settings

**1. Backend `.env`** on the app box (`/opt/lexchain/.env`). After a change, run
`docker compose up -d backend` in `/opt/lexchain`. A plain `restart` does not
reload `.env`.

```
PASSWORD_RESET_REDIRECT=https://lexchain.me/reset-password
EMAIL_CONFIRM_REDIRECT=https://lexchain.me/verify-email
```

- Each value is a full `https` URL to the page itself.
- No query string and no trailing `?`: the template appends `?token_hash=…`.
- On startup the API logs `config.email_link_misconfigured` for any value that
  breaks these rules: `http`, `localhost`, the site root, or a query string.
- Check with `docker compose logs backend | grep email_link` on the box. No output
  means both values pass.

**2. Auth → URL Configuration → Redirect URLs.** Add both pages exactly as in
`.env`. Supabase silently replaces a `redirect_to` that isn't on this list with
the **Site URL**. The email still arrives, but its link opens the homepage.

**3. Auth → Email Templates.** For each email:

| Template | Subject | Message body |
|---|---|---|
| Confirm signup | `Confirm your LexChain email` | paste `templates/confirm-signup.html` |
| Reset Password | `Reset your LexChain password` | paste `templates/reset-password.html` |

- The `{{ .RedirectTo }}` and `{{ .TokenHash }}` placeholders are Supabase
  template variables, not tokens.
- `&amp;` is `&`, encoded for HTML.
- The logo is served from the project's public `Images` storage bucket. Keep
  that object in place, or the emails show a broken image.

**4. Auth → Providers → Email.**
- **Confirm email**: on.
- **Email OTP Expiration**: 3600 seconds. The templates say links expire after
  an hour, so change their wording if you change this value.

**5. SMTP.** Supabase's built-in sender is rate-limited and not for production.
For the panel demo it is enough. Otherwise set a custom SMTP sender under
**Project Settings → Auth → SMTP**. Its credentials stay in the dashboard, never
in this repo.

## Verify a deployment

Use a test inbox. Don't paste links, tokens or email addresses into issues,
screenshots or logs. Each link check below needs its own fresh email.

1. **Version.** In GitHub Actions, the latest **Deploy** run on `main` succeeded
   for the commit you expect. `POST /auth/verify-email` with an empty body
   should answer `422`.
2. **Reset email.** Request a reset with `POST /auth/password-recovery`.
   - The email is branded.
   - Hovering its button shows `https://lexchain.me/reset-password?token_hash=…&type=recovery`.
   - The link's host is not the Supabase project's.
3. **Reset.** Open the link and set a new password.
   - Sign in with the new password: it works. The old password fails.
   - Sessions that were already open must sign in again once their access token
     expires.
4. **Replay.** Open the same link again and submit. The result is a `400` with
   "invalid or has expired" and a way to request a new link.
5. **Expiry.** Request a fresh link and wait past the OTP expiry, or set the
   expiry to 60 s temporarily. Submitting gives the same `400`.
6. **Invalid link.** Edit one character of `token_hash` in a fresh link. The
   result is the same `400`.
7. **Unknown account.** `POST /auth/password-recovery` for an address with no
   account returns the same message as for a real one.
8. **Limits.** The 4th recovery request in a minute returns `429`. A new
   password that breaks the policy (8+ characters, upper, lower, digit) returns
   `422` before the link is checked, so the link still works. A password that
   passes the policy but that Supabase refuses returns `400`, and that does use
   up the link.
9. **Sign-up.** Sign up with a fresh inbox. The email links to `/verify-email`
   with `token_hash` and `type=email` in the query string, not a `#access_token`
   fragment. Opening it and selecting **Confirm email** shows "Email verified"
   and **Go to sign in**. Sign in. Opening the link again shows the recovery
   path, not success.
10. **Resend.** `POST /auth/resend-verification` for an unverified account. Its
    link behaves like the one in step 9.
