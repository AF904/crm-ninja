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

## Admin (full version)

Open **Admin** in the top menu. Owners and Admins see all of it. Anyone else sees only the parts
ticked for them in the **Admin access** column on Users & access (for example, a team lead who runs
the dialer gets *Dialer campaigns and live monitor* and *All calls, texts and recordings*).

- **Overview**: counts, email and phone health, whether the workers are running, database size.
- **Users & access**: users, roles, teams and Admin access.
- **Phone setup**: phone providers, numbers, calling settings, the Do Not Call list.
- **AI calling** (Owners and Admins only): Mistral and Anthropic API keys, the voice library and the AI disclosure line.
- **Audit log**: every change with who and when, a before/after view, and **Restore** for leads, tasks, activities, Lead Groups and settings.
- **Data**: a browser for every table (users, records, mail accounts, templates, campaigns, messages, suppressions, calls, texts, dialer queue, agent sessions) with search, filters, edit, delete and CSV export.
- **Settings**: links to the Settings page, plus the raw settings JSON for rare fixes.

The old Django screen at `/admin/` still works for the Owner (linked from Admin > Overview).

## Phone and predictive dialer (full version)

### Connect a provider (Admin > Phone setup > Add a provider)

- **Twilio** (recommended): browser calling, the predictive dialer, texts, recordings, voicemail and buying numbers.
  Paste the **Account SID** and **Auth Token** from the Twilio Console. CRM Ninja creates the API key and
  the browser-calling app, imports your numbers, and points their calls and texts at the CRM.
  Use an upgraded (paid) Twilio account. Before texting US numbers, register for A2P 10DLC in the Twilio Console.
  Twilio starts calls at 1 per second by default; raise **Calls started per second** on the provider after Twilio raises your limit.
- **voip.ms**: texts in and out, call history, and calling from your own SIP or desk phone (the CRM logs the call).
  voip.ms has no API to start calls, so it can't run the dialer or browser calling.
  In voip.ms > Main Menu > SOAP and REST/JSON API: set an API password, turn the API on, and allow the server's IP
  (the Lightsail static IP). Paste the **Incoming texts link** shown on the provider into each DID's *SMS URL Callback*.
- **Practice mode**: pretend calls and texts. Use it to train agents and try the dialer settings for free.

Webhooks need the public HTTPS address (`PUBLIC_URL`, set by `deploy/setup.sh`). Every Twilio webhook is checked against your Auth Token signature.

### Calls and texts

- A phone button sits at the bottom right of every page: keypad, caller ID choice, mute, keypad tones, notes, and a short wrap-up that saves the call to the lead's timeline.
- **Call** and **Text** on a contact in a lead use the CRM phone. Incoming calls ring everyone signed in (or the people set on the number), show the lead, and go to voicemail if nobody answers.
- **Phone > Calls**: history with recordings, missed calls and voicemails. **Phone > Texts**: two-way text conversations. **Phone > Report**: calls, talk time and results by person and by day.
- On the Leads page, select leads and use **💬 Text…** for a bulk text (with {{first_name}}, {{company}} fill-ins) or **📞 Add to dialer…**.
- Texting STOP adds the number to the Do Not Call list.

### Predictive dialer (Dialer in the top menu)

- **Campaigns** (needs *Dialer* access): add leads from a Lead Group, then set:
  - **Mode**: predictive (several lines per agent), power (one line per ready agent, never abandons), or preview (agent sees the lead, then clicks Call).
  - **Pacing**: lines per agent, fixed or automatic from the answer rate, with a maximum.
  - **Abandon limit**: a suggestion, not mandatory. The default is 3% (the US FCC limit); leave it empty for no limit. With a limit, the dialer slows down as it gets close. You also set how long an answered call waits for an agent, and the message callers hear when nobody is free.
  - **Answering machines**: detect, then hang up, leave a voicemail message (text or recording), or connect anyway.
  - **Caller ID**: which numbers to use, and local presence (same area code, then same state).
  - **Hours and retries**: calling hours in each lead's own time zone (suggested 8 AM to 9 PM, can be turned off), days, ring time, attempts, minutes between attempts, which results to retry, and trying every contact number.
  - **Script**: with fill-ins like {{contact.first_name}}, {{lead.name}} and custom fields.
  - **Dispositions**: buttons (keys 1–9) that finish the lead, call it again later, schedule a call back (with a task), try the next number, add it to Do Not Call, and move the lead's stage.
- **Dial**: agents pick a running campaign and put on a headset. A live answer pops the lead with the script. After the call they pick a disposition. They can pause with a reason, pause after the current call, mute, and hang up.
- **Live monitor**: dialed, connected, answer rate, abandon rate today and over 30 days, lines per agent right now, ringing calls, every agent's state and time, **Listen**, **Whisper** (only the agent hears you) and **Barge** (Twilio), and force pause or sign out.
- Every dialer call is logged on the lead's timeline with the disposition, notes and recording.

The `phone` container runs the dialer every second, sends queued texts, and checks voip.ms.

**Before dialing for real**: you're responsible for the rules where you call. In the US that includes consent for
calls to cell phones made with a dialer (TCPA), the 3% abandon limit and a message on abandoned calls, calling
hours, and the National Do Not Call Registry (load scrubbed numbers into the Do Not Call list). In Canada the
CRTC Unsolicited Telecommunications Rules apply (5% abandon limit). CRM Ninja suggests these settings but doesn't
force them.

## AI calling (full version)

An AI agent talks to the people the dialer reaches, in a Mistral or ElevenLabs voice you pick, follows your campaign's
instructions, picks a result from the campaign's dispositions, and hands calls to a person when needed.

How a call works: Twilio streams the call's audio both ways to the **voiceai** service. Mistral realtime
speech-to-text turns the caller's words into text and decides when they've finished talking. Claude
(Anthropic) writes the reply, streaming. Mistral realtime text-to-speech speaks it as it's written, converted to
phone audio (8 kHz μ-law). If the caller talks over the AI, it stops and listens, like a person would.

**ElevenLabs instead of Mistral**: pick **Voice service: ElevenLabs** in Admin > AI calling and add an ElevenLabs key.
ElevenLabs Scribe realtime then does the listening (it decides when the caller has finished) and ElevenLabs
text-to-speech does the talking; Claude still writes the words. Each service keeps its own default voice, and a
campaign voice from the other service is skipped (the default voice is used instead). The ElevenLabs key needs access
to Text to Speech, Speech to Text, Voices and Models. With ElevenLabs, replies aren't started early (it has no
"probably finished" signal), so turn-taking can be a touch slower than Mistral's.

- **Admin > AI calling** (Owners and Admins only):
  - **Voice service**: Mistral or ElevenLabs, for speech-to-text and the AI's voice.
  - **Mistral**, **ElevenLabs** and **Anthropic** API keys (you need the key of the voice service you picked, plus Anthropic). They're stored encrypted and never shown again (only the last 4 characters).
    **Test** checks each key by listing the models it can use.
  - **Try it**: **Practice in the browser** (talk with your mic, or type, and hear the AI; no phone call) and
    **Test AI call** (the AI calls your cell through Twilio while you watch the transcript live, with Hang up and
    Take over).
  - **Voice library**: every voice of the chosen service your key can use (with ElevenLabs: premade, cloned and library voices). **▶ Play sample** makes a sample once and keeps it.
    **Make default** picks the voice campaigns use unless they choose their own.
  - **AI disclosure**: the AI says it's an AI in its first line (on by default). `{{company}}` is your company name from Email settings.
  - **Recent AI calls**: outcome, summary, cost estimate and the full transcript of each AI call.
- **Dialer > Campaigns** (needs *Dialer* access): set **Dialing mode** to **AI agent**, then in the **AI agent** tab pick
  the voice, the opening line, instructions for the AI, the goal, who to hand calls to (the next free agent on the
  campaign, or a phone number), the longest call, **Concurrent AI calls** (how many calls the AI has going at once),
  and **Only call contacts with consent** (on by default; only the Owner can turn it off).
  **🎙 Practice this script in the browser** tries the saved campaign settings with your mic.
  AI mode needs no agents. Agents who join the campaign take the AI's transfers ("One moment, I'll connect you.").
  Calling hours, Do Not Call, retries and the provider's calls per second all still apply.
- **What the AI can do on a call**: end the call with one of the campaign's dispositions (and a callback time if they
  asked for one), hand the call to a person, and add the number to Do Not Call when someone asks. The disposition
  works like an agent's: callbacks, retries, next number, stage changes.
- **Results**: each AI call is logged on the lead's timeline with its length, summary and outcome (and the
  recording, if recording is on). **Live monitor** shows the AI's calls with the last few lines of the conversation,
  and **Take over** sends a live AI call to your browser phone. (Listen / Whisper / Barge only work on agent calls.)
- **Consent**: tick **Agreed to AI calls** on a contact. In the US the FCC treats AI voices as "artificial voice" under
  the TCPA, so AI calls to cell phones need prior express consent.
- **With the Practice provider**, AI mode pretends: the "AI" picks a random disposition so you can see how the queue
  and results behave. Nobody is called.

**Response time**: from the moment the caller stops talking to the first word of the reply is usually **1 to 2 seconds**:
about 0.5 to 0.9 s for Mistral to be sure they've finished, then Claude's first words, then about 0.6 s for Mistral
to start speaking. The AI starts thinking early when the caller has probably finished, and throws that away if they
keep talking. Each reply's times are saved with the call (see the transcript), and the practice page shows them.
Set `AI_TURN_SILENCE_MS` lower for faster replies (and more interruptions).

### The voiceai service

`docker-compose.yml` runs it as the `voiceai` container (Starlette + uvicorn, same image and database as `web`).
Locally it's at http://localhost:8091 (the practice page connects there). In production Caddy sends
`https://<your domain>/voice-ai/...` to it; nothing else to open. Twilio connects to `wss://<your domain>/voice-ai/stream`
with a signed, single-use token, so test calls and AI dialing need the CRM on its public HTTPS address (they can't
reach your laptop). The practice page works locally.

Settings (`.env`, all optional):

| Setting | What it does | Default |
|---|---|---|
| `ANTHROPIC_MODEL` | Claude model for the conversation | `claude-sonnet-5-5` |
| `AI_EFFORT` | Claude effort: `low` is fastest | `low` |
| `MISTRAL_TTS_MODEL` | Mistral text-to-speech model (calls and samples) | `voxtral-mini-tts-3-0` |
| `MISTRAL_STT_MODEL` | Mistral realtime speech-to-text model | `voxtral-mini-transcribe-realtime-3-0` |
| `ELEVENLABS_TTS_MODEL` | ElevenLabs text-to-speech model (calls and samples) | `eleven_flash_v2_5` |
| `ELEVENLABS_STT_MODEL` | ElevenLabs realtime speech-to-text model | `scribe_v2_realtime` |
| `AI_LANGUAGE` | Language hint for speech-to-text, e.g. `en` | (detected) |
| `AI_TURN_SILENCE_MS` | Silence that ends the caller's turn | `500` |
| `AI_SPECULATE` | Start the reply early when the caller has probably finished (`0` to turn off) | `1` |
| `VOICEAI_PORT` | Local port of the voiceai service | `8091` |
| `AI_RATE_CLAUDE_IN_PER_M`, `AI_RATE_CLAUDE_OUT_PER_M` | Claude price per million tokens, for the cost estimate | `2`, `10` |
| `AI_RATE_TTS_PER_1K_CHARS`, `AI_RATE_STT_PER_MIN`, `AI_RATE_PHONE_PER_MIN` | Speech (Mistral or ElevenLabs) and Twilio prices, for the cost estimate | not set (left out of the estimate) |
| `AI_MEDIA_DIR` | Where voice samples are cached | `server/media/ai` |

Claude requests use server-side fallbacks (`fallbacks: "default"`): if Claude declines a request, the API retries it
on a fallback model instead of the call going silent.

**Costs**: you pay Anthropic (Claude tokens: a few cents for a typical 2 to 3 minute call), Mistral or ElevenLabs (speech-to-text by
the minute, text-to-speech by the character) and Twilio (call minutes, plus recording if it's on). Each AI call
shows an estimate. The Claude part uses the rates above; add your Mistral and Twilio rates in `.env` to include them.
Voice samples cost once each; testing a key is free.

## Roadmap

1. Server, users, roles, permissions, audit log (done)
2. Email: inbox, templates, drips, blasts (done)
3. Admin screen inside the CRM, with per-person Admin access (done)
4. Phone: Twilio and voip.ms, browser calling, recording, voicemail, two-way texts, logged on the lead (done)
5. Predictive, power and preview dialer with live monitor (done)
6. AI calling: AI agent dialing with Mistral voices and Claude, transfers, test calls, practice in the browser (done)
7. Next: invites and two-step sign-in, more providers (Telnyx, SignalWire)
