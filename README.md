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
