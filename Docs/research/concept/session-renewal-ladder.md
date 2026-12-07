# Session renewal - the operator's timeline

> **Status (2026-12-07):** the operator's original idea, mapped onto the code as it runs today.
> The mechanism itself is documented in `../../system/notify.md` §5 and `../../system/Login.md` §4.4.
>
> **Every number below is a constant in `Functions/constants.py`.** Where the operator's idea and the code
> disagree, the disagreement is written down instead of being smoothed over.

## 1. The idea, as stated

` t ` = the moment the operator is standing at (the moment a persona link is created, and the token's
death is at ` t + lifetime `).

| # | The operator's rule | What the code does |
|---|---|---|
| 1 | if `t > RELOGIN_THRESHOLD_SECONDS` the run keeps going | `SessionWatchdog._tick` returns without acting while `expiry > SESSION_RENEW_FIRST_SECONDS` (1800 s). `RELOGIN_THRESHOLD_SECONDS` (500 s) is a **different** knob: it decides whether `get_session()` may reuse the **cached** token at the start of a run. |
| 2 | at `t + 480 s` send **one** re-login, with a countdown | **The operator's own later decision (2026-12-07) supersedes this.** The code renews at **two absolute moments**: `SESSION_RENEW_FIRST_SECONDS = 1800` (T-30 min before the token dies) and `SESSION_RENEW_SECOND_SECONDS = 300` (T-5 min). One login, one link, one mail each. |
| 3 | if at `t + 380 s` there is still no verify, send **another** re-login with the **same** token | **This is not implemented, and the operator asked for it not to be.** There is no reminder mail at all: a persona link lives 240 s, so a mail at `t + 380` would arrive 140 s after the link died. The next moment (T-5 min) asks the platform for a **fresh** link instead. |
| 4 | at `t + 240 s` send a re-login with a **new** token | The second moment is `SESSION_RENEW_SECOND_SECONDS = 300` (T-5 min), not "when link #1 dies". It is a **new** login (a new persona inquiry), not a new session token. |
| 5 | if at `t + 140 s` there is still no verify, send **one more mail** with the same token, one last time | **Not implemented** — there are no reminder mails. The operator's own 2026-12-07 decision was two mails per renewal, both asking for a **new** link. |
| 6 | if `t < RELOGIN_THRESHOLD_SECONDS`, **accept that the session will die** when its time is up | After the second moment is spent, `SessionWatchdog._tick` returns and lets the token die. The stock `SessionGuard` then reacts to the 401. |

## 2. The two things that are NOT the same as the idea

### 2.1 The re-login is a new persona link, not a new token

The idea reads "send another re-login with the same token" and "send a re-login with a new token" as
two different kinds of action. On the platform they are the **same** action:

- A persona **inquiry** is what `POST /authentication` creates. The operator verifies it in the browser.
- The **session token** only changes when an inquiry is **verified**.

So a "re-login with the same token" is not a thing the platform offers: while link #1 is unverified the
token is still the old one, and the only way to get a new link is another `POST /authentication`, which
**spends a login of the day** (limit 25/day, 5/minute).

The code therefore splits the idea into two distinct mechanisms, each with its own cost:

| What the idea asks for | What it costs | How the code does it |
|---|---|---|
| "another mail with the same token" | **0 login** | **Removed (2026-12-07).** `PersonaWatcher` mails each link once; there is no `_remind`. |
| "a re-login" | **1 login** | `SessionWatchdog` calls `login.force_login()`, which asks the platform for a **fresh** inquiry |

### 2.2 The reminder moments are gone

The idea uses `t + 380` and `t + 140`. The code (as of 2026-12-07) sends **no reminder at all**.

The reason is the lifetime of a link. A persona link is alive for `PERSONA_TIMEOUT_SECONDS = 240 s`
(measured 2026-11-11: the Persona page answers "Session expired" about four minutes after the inquiry).
A reminder at `t + 380` would arrive 140 s **after the link died** - it would send the operator to a
page that refuses him.

Measured on the operator's mailbox (2026-12-07): one renewal produced **nine** mails - link, two
reminders of it, the link of the next step, two more reminders, and the two links of the 401 branch.
Only **four** of the nine carried a link that could still be opened. The operator asked for exactly
**two** mails per renewal, at T-30 min and T-5 min.

## 3. The timeline, as the code runs it

```
token has 1800 s left ──┐  link #1 created (1 login, 1 mail)
                         │    link #1 sent ONCE
                         │    link #1 dies 240 s later
                         │
token has 300 s left ───┤  link #2 created (1 login, 1 mail)
                         │    link #2 sent ONCE
                         │    link #2 dies 240 s later
                         │
token dead ──────────────┴─  401 → BudgetedSessionGuard re-logs in ONCE (1 login, 1 mail)
```

The two moments are **absolute** ("how much life is left"), not steps of a ladder. The urgent moment
wins when the token has already passed it: a token with four minutes left gets the T-5 min mail, not
the T-30 min one - that link would die long before the token does.

## 4. Why the moments are absolute

A ladder ("which step are we on") had to be re-derived every time a link died, and each
re-derivation was a chance to create a link **after** the token was already dead. The moments ask
"how much time is left", so there is no moment at which the renewal is undecided, and the urgent
moment cannot be skipped by a link that died.

`Functions/notify/watchers.py::SessionWatchdog` keeps `_asked` (the set of moments already asked for)
and `_token` (the token they belong to). Both reset when the session is renewed, because the new
token has its whole life ahead of it.

## 5. What happens when the two moments are spent

The renewal is **not** a reason to stop the run. `SessionWatchdog` never disables itself on a failure
(a failed renewal keeps the old session and counts a failure). Once both moments are spent, the token
is left to die and the **401** branch of `BudgetedSessionGuard` takes over: it re-logs in **once**
(`MAX_REFRESH_PER_REQUEST = 1`) and, if that fails, stops the run.

> The knob that used to do the opposite - `PROACTIVE_MAX_FAILURES = 1`, one missed click and the
> watchdog disabled itself for ever - was removed. It is the reason run 2026-11-18 (11:14 -> 15:10)
> died after 3h55m even though the persona mail had gone out in the right thread.
> See `../../system/notify.md` §5.2 and §5.4.

## 6. Cost of the renewal

| Event | Logins spent | Mails sent |
|---|---|---|
| One full cycle, both links verified | 2 | 2 |
| One full cycle, neither link verified | 2 (then the 401 branch spends 1 more) | 3 |
| A reminder | **removed** | **0** |
| Cycle length | `14399 - 1800` ~= 12599 s ~= 3.5 h => **6.8 renewals/day** | |

## 7. Open points

- **The idea's `t + 380` / `t + 140` reminders were never implemented at those moments.** They would
  land after the link is dead. If the operator wants them, the link lifetime has to be longer than
  240 s first - and that is a platform fact, measured on 2026-11-11, not a knob of ours.
- **`RELOGIN_THRESHOLD_SECONDS` (500 s) sits in a different place than the idea's `t`.** The idea
  reads it as "the moment the renewal starts"; the code reads it as "the cached token may still be
  reused at the start of a run". Merging the two is a known trap - see `../../system/Login.md` §4.4
  and the diary entry of 2026-11-25 for the reasoning.
- **The number of renewals per day (6.8) is an estimate**, computed from `14399 - 1800`, not measured
  on a real run.
- **The T-30 min moment costs one login that the operator may never use.** The link of that moment is
  dead long before the T-5 min moment, so a run whose operator never clicks the T-30 min link has
  spent one login for nothing. The operator chose this trade-off knowingly (2026-12-07).
