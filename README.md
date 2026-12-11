# CRM Ninja

A simple shared sales CRM for a small team (V1).

- Leads and contacts with notes and an activity log
- Pipeline board: New, Contacted, Qualified, Proposal, Won, Lost (drag to move)
- Follow-up tasks with due dates and owners
- Click to call, text or email, then log the outcome

`index.html` is a single self-contained page. It runs as a Claude artifact and uses the
artifact `db` capability (shared data) and `user` capability (team member names).

## Roadmap

V2: predictive dialer on Twilio with compliant abandon-rate caps (3% US / 5% Canada),
DNC and calling-hours checks. See the V2 dialer plan doc.
