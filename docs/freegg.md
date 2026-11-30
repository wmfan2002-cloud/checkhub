# FreeGG

FreeGG (`https://freegg.app`) uses the new-api interface and HttpOnly `new_api_refresh` session
cookie. The site manager quick-fill entry creates site ID `freegg` with the `/profile` check-in page.

## Check-in behavior

The account's `/profile` page is the entry point the site uses for daily check-in. The automation
reads the account's balance, opens that page with the account JWT, then reads the balance again a
few times. A positive quota increase is the success signal and the delta is shown as the reward.
If the balance does not change, the automation consults `GET /api/user/checkin?month=YYYY-MM` only
to recognize an already-completed claim; it never submits a check-in POST. If both the balance and
the status API fail to confirm a claim, the run stays failed/unconfirmed rather than reporting
success.

The public `/api/status` currently reports `turnstile_check=true`, but this does not match the
observed profile check-in behavior. The FreeGG adapter therefore does not pre-solve Turnstile;
it submits the profile check-in flow directly. If FreeGG returns an explicit Turnstile error in a
future change, the run will report it instead of silently claiming success.

The public settings endpoint also currently reports `checkin_enabled=false`; a live check-in status
request returned `Check-in feature is not enabled`. Automatic check-in remains enabled as requested
and will test the profile/balance flow in the next daily cycle. The latest direct `/profile` request
did not change the observed balance. If the browser does award quota on tomorrow's profile visit,
the scheduled before/after balance comparison will detect it without relying on the disabled status
endpoint.

Automatic check-in is enabled by default at 00:00 Beijing time. Balance and status requests use the
`/profile` referer. The refresh-cookie mechanism continues to obtain and rotate the Bearer JWT.

## Add an account

If your browser still has a valid FreeGG session, open Developer Tools → Application → Cookies →
`https://freegg.app` and copy the **Value** of `new_api_refresh`. In account management, select
FreeGG and enter the account name and Cookie value. `access_token` and `user_id` can remain empty;
paste only the Cookie value, not a full `Cookie:` request header.

When an authenticated request receives 401, the service calls
`POST /api/user/auth/refresh`, stores any rotated `new_api_refresh` value, then retries the original
request once with the new Bearer JWT. Concurrent requests for the account share one refresh lock.
The credential is saved in the ignored `freegg_accounts.json` data file.

Cookie renewal maintains an existing valid session. It does not perform GitHub OAuth or restore a
session that FreeGG has revoked or expired; that requires a new working login at FreeGG.

## Verified public API details

| Purpose | API |
|---|---|
| Public settings | `GET /api/status` |
| Profile and balance | `GET /api/user/self` |
| Optional monthly state check | `GET /api/user/checkin?month=YYYY-MM` |
| Refresh web-session JWT | `POST /api/user/auth/refresh` |
| Refresh Cookie | `new_api_refresh` |

There is no check-in POST in the FreeGG integration; profile access plus a positive balance delta
is the success signal. The monthly status endpoint is only a fallback for recognizing an already
completed claim.
