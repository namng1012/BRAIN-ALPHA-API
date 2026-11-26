# Session renewal ladder - the operator's timeline

> **Status (2026-11-26):** the operator's original idea, mapped onto the code as it runs today.
> The mechanism itself is documented in `../../system/notify.md` §5 and `../../system/Login.md` §4.4.
>
> **Every number below is a constant in `Functions/constants.py`.** Where the operator's idea and the code
> disagree, the disagreement is written down instead of being smoothed over.

## 1. The idea, as stated

` t ` = the moment the operator is standing at (the moment a persona link is created, and the token's
death is at ` t + lifetime `).

| # | The operator's rule | What the code does |
|---|---|---|
| 1 | if `t > RELOGIN_THRESHOLD_SECONDS` the run keeps going | `SessionWatchdog._tick` returns without acting while `expiry >= SESSION_RENEW_WINDOW_SECONDS` (480 s). `RELOGIN_THRESHOLD_SECONDS` (500 s) is a **different** knob: it decides whether `get_session()` may reuse the **cached** token at the start of a run. |
| 2 | at `t + 480 s` send **one** re-login, with a countdown | The ladder creates link #1 when the token has 480 s left (`SESSION_RENEW_WINDOW_SECONDS = 2 * PERSONA_TIMEOUT_SECONDS`). One login, one link, one mail. |
| 3 | if at `t + 380 s` there is still no verify, send **another** re-login with the **same** token | **This is the part the code does NOT do the way the idea says.** The code mails the SAME link again (0 login) at `PERSONA_REMIND_SECONDS = (100, 200)` counted from the creation of the link - that is `t + 100` and `t + 200`, not `t + 380`. The ladder does **not** create a second login for the same step. |
| 4 | at `t + 240 s` send a re-login with a **new** token | The ladder creates link #2 when link #1 has used up its 240 s - that is `t + 240`. This is a **new** login (a new persona inquiry), not a new session token. |
| 5 | if at `t + 140 s` there is still no verify, send **one more mail** with the same token, one last time | The reminders of link #2 are at `t + 340` and `t + 440` (the same `PERSONA_REMIND_SECONDS`, counted from link #2's own creation at `t + 240`). |
| 6 | if `t < RELOGIN_THRESHOLD_SECONDS`, **accept that the session will die** when its time is up | After the second link is spent, `SessionWatchdog._tick` returns and lets the token die. The stock `SessionGuard` then reacts to the 401. |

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
| "another mail with the same token" | **0 login** | `PersonaWatcher._remind` mails the **same link** again with the time left on it, at `PERSONA_REMIND_SECONDS` |
| "a re-login" | **1 login** | `SessionWatchdog` calls `login.force_login()`, which asks the platform for a **fresh** inquiry |

### 2.2 The reminder moments are different

The idea uses `t + 380` and `t + 140`. The code uses `PERSONA_REMIND_SECONDS = (100, 200)`, counted
from the creation of **each** link.

The reason is the lifetime of a link. A persona link is alive for `PERSONA_TIMEOUT_SECONDS = 240 s`
(measured 2026-11-11: the Persona page answers "Session expired" about four minutes after the inquiry).
A reminder at `t + 380` would arrive 140 s **after the link died** - it would send the operator to a
page that refuses him. The code's moments are the ones that are still inside the life of the link.

| Link | Created at | Reminders at | Dead at |
|---|---|---|---|
| #1 | `t + 0` | `t + 100`, `t + 200` | `t + 240` |
| #2 | `t + 240` | `t + 340`, `t + 440` | `t + 480` = token death |

## 3. The timeline, as the code runs it

```
token has 480 s left ──┐
                       │  link #1 created (1 login, 1 mail + countdown)
                       │    t + 0     link #1 sent
                       │    t + 100   link #1 sent AGAIN (0 login)
                       │    t + 200   link #1 sent AGAIN (0 login)
                       │    t + 240   link #1 dies
                       │
token has 240 s left ──┤  link #2 created (1 login, 1 mail + countdown)
                       │    t + 340   link #2 sent AGAIN (0 login)
                       │    t + 440   link #2 sent AGAIN (0 login)
                       │    t + 480   link #2 dies == token dies
                       │
token dead ────────────┴─  401 → BudgetedSessionGuard re-logs in (1 login, 1 mail)
```

The two link windows **tile**: from the moment the ladder starts until the token dies, the operator
always holds a link he can still open. That is why the window must be a **multiple of 240** - a window
that is not round leaves a stretch with no usable link.

## 4. Why the ladder instead of a threshold

A threshold ("renew when the token has less than X seconds left") has to be **re-derived** every time
a link dies, and each re-derivation is a chance to create a link **after** the token is already dead.
The ladder asks "which step are we on", not "how much time is left" - so there is no moment at which
the ladder is undecided.

`Functions/notify/watchers.py::SessionWatchdog` keeps `_step` (0, 1, 2) and `_step_started`. The step
resets to 0 when the session is renewed, because the new token has its whole life ahead of it.

## 5. What happens when the ladder is spent

The ladder is **not** a reason to stop the run. `SessionWatchdog` never disables itself on a failure
(a failed renewal keeps the old session, counts a failure, and the ladder moves on). Once both links
are spent, the token is left to die and the **401** branch of `BudgetedSessionGuard` takes over:
it re-logs in, and that path is bounded by the daily login budget rather than by a fixed count.

> The knob that used to do the opposite - `PROACTIVE_MAX_FAILURES = 1`, one missed click and the
> watchdog disabled itself for ever - was removed. It is the reason run 2026-11-18 (11:14 -> 15:10)
> died after 3h55m even though the persona mail had gone out in the right thread.
> See `../../system/notify.md` §5.2 and §5.4.

## 6. Cost of the ladder

| Event | Logins spent |
|---|---|
| One full ladder, both links verified | 2 |
| One full ladder, neither link verified | 2 (then the 401 branch spends 1 more) |
| A reminder | 0 |
| Cycle length | `14399 - 480` = 13919 s ~= 3.87 h => **6.2 renewals/day** |

## 7. Open points

- **The idea's `t + 380` / `t + 140` reminders were never implemented at those moments.** They would
  land after the link is dead. If the operator wants them, the link lifetime has to be longer than
  240 s first - and that is a platform fact, measured on 2026-11-11, not a knob of ours.
- **`RELOGIN_THRESHOLD_SECONDS` (500 s) sits in a different place than the idea's `t`.** The idea
  reads it as "the moment the renewal starts"; the code reads it as "the cached token may still be
  reused at the start of a run". Merging the two is a known trap - see `../../system/Login.md` §4.4
  and the diary entry of 2026-11-25 for the reasoning.
- **The number of renewals per day (6.2) is an estimate**, computed from `14399 - 480`, not measured
  on a real run.
