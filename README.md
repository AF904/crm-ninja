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

Next: Twilio calling and SMS, then the predictive dialer. See the V2 dialer plan doc.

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

## Put it online (Amazon Lightsail)

1. Create a Lightsail instance: Linux/Unix, OS only, Ubuntu 24.04, the 4 GB plan. Attach a static IP. Open port 443 (HTTPS) in its firewall.
2. Add an A record for your address (e.g. `crm.billerbolt.com`) pointing to the static IP.
3. Open the instance's browser SSH window and run:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/AF904/crm-ninja/main/deploy/setup.sh | bash
   ```
   It installs Docker, asks for your address and owner login, and starts everything with automatic HTTPS (Caddy + Let's Encrypt). Run the same command to update.
4. Optional: copy your data from your PC. On the PC:
   ```powershell
   cd $HOME\crm-ninja; docker compose exec -T web python manage.py dumpdata --exclude contenttypes --exclude auth.permission --exclude admin.logentry --exclude sessions -o /tmp/crm.json; docker compose cp web:/tmp/crm.json crm-backup.json
   ```
   Upload `crm-backup.json` in the SSH window, then run `bash ~/crm-ninja/deploy/restore.sh`.

## Email (full version)

Open **Email** in the top menu.

- **Inbox**: conversations from every connected mailbox, with folders (Inbox, Starred, Snoozed, Drafts, Scheduled, Outbox, Sent, Archive, Trash, Failed), search, reply, reply all, forward, archive, snooze, star and keyboard shortcuts. Mail to and from a lead's contacts is linked to the lead and shows on its timeline.
- **Compose**: a movable, resizable window. Merge fields, templates, a signature, open and click tracking, schedule send, and drafts.
- **Templates**: a drag-and-drop builder (heading, text, button, image, two columns, divider, spacer, social links, custom HTML, signature) plus an HTML code view, and desktop and phone previews filled in for a real lead.
- **Drips & blasts**: blasts go to a Lead Group now or at a set time. Drips send a series of emails days apart and stop on reply, unsubscribe or bounce. Each campaign has its own sending limits (per hour, days and hours) and stats.
- **Accounts**: Gmail / Google Workspace, Microsoft 365, any IMAP/SMTP host, or Mailgun for bulk sending. Passwords and API keys are stored encrypted.
- Bulk email automatically gets your mailing address and an unsubscribe link (CAN-SPAM / CASL). Unsubscribes and bounces go on a do-not-email list.

The `worker` container sends scheduled mail, runs campaigns and checks mailboxes every 2 minutes.
Open and click tracking and unsubscribe links only work for recipients once CRM Ninja runs on a public web address. Set `PUBLIC_URL=https://crm.yourdomain.com` in `.env` when you deploy. On localhost, sending and receiving work, but recipients can't reach the tracking links.

## Roadmap

1. Server, users, roles, permissions, audit log (done)
2. Email: inbox, templates, drips, blasts (done)
3. Twilio: browser calling, recording, inbound, two-way SMS, logged on the lead
4. Predictive dialer with legal abandon-rate caps (3% US / 5% Canada), DNC and calling-hours checks
5. Reporting, invites/MFA (allauth), field-level permissions, deploy to a server
