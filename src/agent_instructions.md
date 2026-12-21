# JobMatch agent API: instructions

JobMatch tracks the user's job applications. With this API you read the applications the user submitted
and update their status when the user's email contains a reply from the company.

- Base URL: `{{BASE_URL}}/agent/v1`
- OpenAPI schema (machine-readable, same endpoints): `{{BASE_URL}}/agent/v1/openapi.json`
- This page: `{{BASE_URL}}/agent/v1/instructions`

## Authentication

The user stores an agent token as a secret. Recommended secret name: `JOBMATCH_AGENT_TOKEN`.
Send it on every request except this page and the OpenAPI schema:

```
Authorization: Bearer <JOBMATCH_AGENT_TOKEN>
```

`X-API-Key: <JOBMATCH_AGENT_TOKEN>` also works. Agent tokens start with `jmag_`.
Never print the token, never put it in a URL, and never include it in a report.

The service may be asleep: the first request can take up to a minute. Wait and retry once before reporting an error.

## Endpoints

### 1. GET `{{BASE_URL}}/agent/v1/application-statuses`

The statuses you may send, with when to use each one. Call it first, every run.

```
curl -H "Authorization: Bearer $JOBMATCH_AGENT_TOKEN" {{BASE_URL}}/agent/v1/application-statuses
```

```json
[
  {"value": "applied", "label": "...", "description": "Applied, no reply from the company yet ..."},
  {"value": "phone_screen", "label": "...", "description": "The company asked for or scheduled a first phone call ..."},
  {"value": "interview", "label": "...", "description": "The company invited the user to an interview ..."},
  {"value": "rejected", "label": "...", "description": "The company replied that it will not proceed ..."},
  {"value": "ghosted", "label": "...", "description": "No reply for a long time (30+ days) ..."}
]
```

`label` is the Hebrew name the user sees. Use `value` in requests.

### 2. GET `{{BASE_URL}}/agent/v1/applications`

The jobs the user applied to (archived ones included), newest first. Optional filter: `?status=applied`
(any value from the list above).

```
curl -H "Authorization: Bearer $JOBMATCH_AGENT_TOKEN" "{{BASE_URL}}/agent/v1/applications?status=applied"
```

```json
[
  {
    "id": 42,
    "title": "Backend Developer",
    "company": "Acme",
    "url": "https://acme.example/jobs/42",
    "applied_at": "2026-11-20T10:15:00+00:00",
    "application_status": "applied",
    "agent_note": null,
    "agent_updated_at": null
  }
]
```

### 3. POST `{{BASE_URL}}/agent/v1/applications/{id}/status`

Update one application, based on an email from the company. `{id}` is the `id` from the list.

```
curl -X POST -H "Authorization: Bearer $JOBMATCH_AGENT_TOKEN" -H "Content-Type: application/json" \
  -d '{"status": "rejected", "note": "Rejection email from Acme HR", "evidence_date": "2026-12-01"}' \
  {{BASE_URL}}/agent/v1/applications/42/status
```

- `status` (required): one of the values from `application-statuses`.
- `note` (optional): up to 500 characters. The email date is added from `evidence_date`. Omit `note` to keep the previous note.
- `evidence_date` (optional): the date of the email, `YYYY-MM-DD`.

Response 200: the updated application, for example:

```json
{
  "id": 42,
  "title": "Backend Developer",
  "company": "Acme",
  "url": "https://acme.example/jobs/42",
  "applied_at": "2026-11-20T10:15:00+00:00",
  "application_status": "rejected",
  "agent_note": "2026-12-01: Rejection email from Acme HR",
  "agent_updated_at": "2026-12-02T08:00:00+00:00"
}
```

`rejected` and `ghosted` move the application to the archive. `phone_screen` and `interview` bring it back.

## Workflow (do it in this order)

1. GET `application-statuses` and read the descriptions.
2. GET `applications`.
3. For each application, search the user's email for messages from that company dated **after** its `applied_at`
   (search by company name, the sender's domain and the job title).
4. Match each email to one application, using the rules below. Skip anything you are not sure about.
5. For each clear match whose status changed, POST the new status with a short `note` and the `evidence_date`.
6. Report to the user in a summary (format below).

## Matching rules

- Match by company name and/or the sender's domain, and by the job title.
- The email must be dated after the application's `applied_at`.
- If more than one application could match, or you are not sure, do not update. Report it to the user.

## When to update

- `rejected`: only for an explicit rejection.
- `phone_screen` or `interview`: only when there is an actual invitation or a scheduled call or interview.
- An automatic acknowledgement ("we received your application") does **not** change the status.
- Do not move an application backwards (for example from `interview` to `applied`) because of an older email.
- When in doubt, do not update. Tell the user what you found instead.

## Notes

- Keep `note` short: a one-line summary of the email, for example `Rejection email from Acme HR`.
- Do not copy the email body. Do not include personal details of recruiters beyond the company name.

## Errors

| Code | Meaning | What to do |
|---|---|---|
| 401 | Missing, wrong or revoked token, or the user gave the dashboard's main token | Stop. Ask the user to create a new agent token in JobMatch (Profile -> Agent connection) and update the secret |
| 403 | The token lacks the permission (read or write) | Stop and tell the user |
| 404 | The application does not exist or the user did not apply to it | Re-read `applications` and use an `id` from there |
| 422 | Invalid body: a status not in the list, a note over 500 characters, or a date not in `YYYY-MM-DD` | Fix the request. Do not retry the same body |

## Boundaries

- Do not send emails and do not reply to companies.
- Do not delete anything: not emails, and not data in JobMatch.
- Do not act outside this API (no other websites, no other JobMatch pages) without asking the user first.
- This API has no other endpoints. Do not guess other URLs.

## Summary report to the user

End every run with a short summary, for example:

```
JobMatch update - checked 14 applications, emails since each application date.

Updated (3):
- Acme - Backend Developer: applied -> rejected (rejection email, 2026-12-01)
- Globex - Data Engineer: applied -> phone_screen (HR asked to schedule a call, 2026-12-03)
- Initech - Python Developer: phone_screen -> interview (interview invitation for 2026-12-10)

Not sure, not updated (1):
- "Developer" email from jobs@example-recruiting.com - could be Acme or Globex.

No change (10): no reply yet, or only an automatic acknowledgement.
```
