# SecureVote — Web-Based Online Voting System with Secure Authentication

Django implementation of the system designed in Chapter 3: two-step login (password + e-mailed OTP),
admin/voter roles, one-voter-one-vote, anonymous ballots, and live results.

## Quick start (Windows / macOS / Linux)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                  # macOS/Linux: cp .env.example .env
python manage.py migrate
python manage.py seed_demo --open       # demo admin, 10 voters and a sample election
python manage.py runserver
```

Open http://127.0.0.1:8000

| Role  | Voter ID                      | Password         |
|-------|-------------------------------|------------------|
| Admin | `ADMIN001`                    | `Admin#2026vote` |
| Voter | `CSC/2021/001` … `CSC/2021/010` | `Voter#2026pass` |

**Where is the OTP?** If no SMTP server is set in `.env`, the OTP e-mail is printed in the terminal
running `runserver`. For a defence/demo without internet, set `DEMO_SHOW_OTP=True` in `.env` and the code
is also shown on the verification page (yellow box). Turn this off for a real election.

**Real e-mail (Gmail):** turn on 2-Step Verification on the Gmail account, create an *App Password*, then in `.env`:

```
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_HOST_USER=youraddress@gmail.com
EMAIL_HOST_PASSWORD=the-16-character-app-password
DEFAULT_FROM_EMAIL=SecureVote <youraddress@gmail.com>
```

Create your own admin instead of the demo one: `python manage.py createsuperuser`.

## Using it

**Administrator:** Dashboard → *New election* (title, start/end time) → *Add position* → *Candidate*
(name, photo, manifesto) → *Voters* (register one by one or *Import CSV*) → *Open voting* →
*Live results* → *Close voting* → *Publish results* (lets voters see them). CSV exports of results and
turnout are under *More*.

**Voter:** Log in with Voter ID + password → enter the 6-digit code from e-mail → *Vote now* →
pick one candidate per position → *Review ballot* → *Submit my vote* → confirmation.

## Run the tests (evidence for Chapter 4)

```bash
python manage.py test voting -v 2
```

23 tests cover: bcrypt hashing, OTP sent but no login before OTP, OTP expiry, OTP reuse, wrong-OTP limit,
login lockout, suspended voters, role-based access (voter ⇄ admin), full voting flow, double-vote blocking,
atomic rollback of incomplete ballots, wrong-position candidates, closed/expired elections, vote anonymity,
and tally/turnout correctness.

## Where each Chapter 3 requirement is implemented

| Chapter 3 item | Implementation |
|---|---|
| 3.5.1(1) Two-step authentication: ID + password, 6-digit OTP to e-mail | `voting/views_auth.py`, `voting/security.py` |
| 3.6.2 / 3.8(1) bcrypt passwords, hashed OTP, 5-min expiry | `PASSWORD_HASHERS` in `evoting/settings.py`; `issue_otp()` stores `make_password(code)` |
| 3.8(1) Session id regenerated after OTP, HTTP-only cookies | `login()` rotates the session; `SESSION_COOKIE_HTTPONLY`, 30-min idle timeout |
| 3.5.1(2) / 3.8(2) Server-side RBAC | `voting/decorators.py` (`admin_required`, `voter_required`) on every view |
| 3.5.1(3) / 3.6.1(7) One voter, one vote | `UNIQUE(user, election)` on `VoterParticipation` + check before ballot is shown |
| 3.6.2(2) / 3.8(3) Atomic vote submission, replay prevention | `services.cast_ballot()` — `transaction.atomic()`; repeat/concurrent submits hit the unique constraint |
| 3.5.1(4) Ballot secrecy via data separation | `Vote` model has **no** user field; `VoterParticipation` stores only *that* someone voted |
| 3.5.1(5) / 3.6.1(8) Real-time counting & results | `services.election_results()`; results page polls `/results/<id>/data/` every 5 s |
| 3.6.1(1) Voter registration & accreditation | Admin → Voters (add, edit, CSV import, suspend/accredit) |
| 3.6.1(2)(3) Election, position & candidate management | Admin → election page; positions/candidates lock once voting opens |
| 3.8(4) SQL injection, XSS, CSRF | Django ORM parameterised queries, auto-escaped templates, `{% csrf_token %}` on every form |
| Table 3.2 – 3.7 | `voting/models.py` (`db_table` names match: `users`, `elections`, `positions`, `candidates`, `voter_participation`, `votes`) |

Extra hardening beyond the document: 5 wrong passwords → 15-minute lockout; 5 wrong OTPs → code
invalidated; 60-second resend cooldown; voting allowed only while status is *Active* **and** inside the
start/end window; no-cache headers on logged-in pages; votes are read-only in Django admin.

## MySQL (as in Section 3.7.1)

```bash
pip install mysqlclient
```
Create a database `evoting`, then set in `.env`: `DB_ENGINE=mysql`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`,
`DB_HOST`, `DB_PORT`, and run `python manage.py migrate`. SQLite works out of the box for development.

## Deploying on Render

The repo deploys as a Render **Python web service** plus a **Render Postgres** database.

- Build command: `./build.sh` (installs, collects static, migrates, creates the admin, optionally seeds demo data)
- Start command: `gunicorn evoting.wsgi`

Environment variables:

| Key | Value |
|---|---|
| `DATABASE_URL` | Internal connection string of the Render Postgres database |
| `SECRET_KEY` | long random string |
| `DEBUG` | `False` |
| `DJANGO_SUPERUSER_VOTER_CODE` / `_EMAIL` / `_PASSWORD` | the administrator account created on first deploy |
| `SEED_DEMO` | `True` to load the 10 demo voters and sample election (remove for a real election) |
| `DEMO_SHOW_OTP` | `True` only while no SMTP is set; set the `EMAIL_*` keys and change to `False` for real use |

`RENDER_EXTERNAL_HOSTNAME` is set by Render and is added to `ALLOWED_HOSTS` automatically.
Static files are served by WhiteNoise. Uploaded candidate photos are stored on the service's disk, which
Render clears on every deploy — re-upload photos after a redeploy, or add a Render persistent disk mounted at `media/`.

## Project layout

```
evoting/            settings, urls
voting/
  models.py         Tables 3.2–3.7
  security.py       OTP generation/verification, login lockout
  services.py       cast_ballot (atomic), election_results (live tally)
  decorators.py     role-based access control
  views_auth.py     login → OTP → session
  views_voter.py    dashboard, ballot, review, submit, confirmation, results
  views_panel.py    admin dashboard, elections, positions, candidates, voters, CSV
  tests.py          23 automated tests
  management/commands/seed_demo.py
templates/          auth/, voter/, panel/, results/
static/             css/style.css, vendor/ (Bootstrap bundled — works offline)
docs/screenshots/   screenshots of every main screen
```
