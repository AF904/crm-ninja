# CRM Ninja

A simple shared sales CRM for a small team (V1).

- Leads with multiple contacts, tags, source, value and custom fields
- Pipeline board with drag-and-drop; stages are editable in Settings
- Leads table: sortable columns, inline stage/owner editing, bulk edit (stage, owner, tags, delete)
- Filters (stage, owner, tag, source, last contacted, tasks, value) and search across leads, contacts and notes
- Saved lists (shared filtered views)
- CSV import with column matching, grouping rows by company, duplicate handling; CSV export
- Follow-up tasks; call, email, text, meeting and note logging with outcomes

`index.html` is a single self-contained page. It runs as a Claude artifact and uses the
artifact `db` capability (shared data) and `user` capability (team member names).

## Roadmap

V2: predictive dialer on Twilio with compliant abandon-rate caps (3% US / 5% Canada),
DNC and calling-hours checks. See the V2 dialer plan doc.

## Run it locally with Docker

```bash
git clone https://github.com/AF904/crm-ninja.git
cd crm-ninja
docker build -t crm-ninja .
docker run -d -p 8080:80 --name crm-ninja crm-ninja
```

Then open http://localhost:8080.

Outside Claude the page runs in **local mode**: data is saved in your browser's
local storage only (not shared with the team). Inside the Claude artifact it uses the
shared team database.


## Full version (server, users and permissions)

The full version runs as a Django server with a Postgres database, the same building blocks as BillerBolt.
It adds sign-in, users, roles, teams, server-enforced permissions and an audit log. It uses the same screens as above.

```bash
cp .env.example .env        # then edit: secret key, owner username/password
docker compose up -d --build
```

Open http://localhost:8090 and sign in. Manage users, roles and teams at http://localhost:8090/admin/
(the "Users & teams" button in the CRM).

| Role | Sees | Can |
|---|---|---|
| Owner / Admin | all leads | everything: settings, fields (including delete), users, import/export |
| Manager | own + team members' + unassigned leads | edit, reassign within team, delete leads |
| Sales rep | own + unassigned leads (switchable) | edit own, claim unassigned, add tasks/notes; no deletes, no settings |
| View only | own + unassigned leads | read only |

Every create, change and delete is recorded in the Audit log (admin).

To move data from the browser-only version: Settings, Download full backup, then in the server version Settings, Restore / load JSON.

## Roadmap

1. Server, users, roles, permissions, audit log (done)
2. Twilio: browser calling, recording, inbound, two-way SMS, logged on the lead
3. Email: Gmail/Outlook sync, templates, sequences (via SendGrid/Gmail API, like BillerBolt)
4. Predictive dialer with legal abandon-rate caps (3% US / 5% Canada), DNC and calling-hours checks
5. Reporting, invites/MFA (allauth), field-level permissions, deploy to a server
