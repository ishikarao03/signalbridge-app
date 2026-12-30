# SignalBridge V2

SignalBridge collects activity from eight work and personal signals into one database. People can use it in a browser or phone, inside Microsoft Teams, and from Glean. It is a prototype: use test accounts and test data only.

## Status

| Part | Status |
| --- | --- |
| Register, sign in, connect and disconnect | Working |
| Phone-style calendar: month and week views, your own events, sample events | Working |
| Google and Outlook events in the calendar | Built and tested with test data; not verified with live accounts |
| Eight signal channels, sample events and relay | Working |
| Slack live capture | Built and tested with signed test events; needs a Slack app to go live |
| Microsoft Teams tab | Built; the package passes Microsoft's manifest schema. Not yet installed in a Teams tenant |
| Glean search action | Built and tested locally. Not yet tested in a Glean workspace |
| Other provider polling | Built; not verified with live accounts |
| Installable phone app | Not included; the web page adapts to phone screens |

## Run it

You need Python 3.10 or later.

```bash
python -m pip install -r requirements.txt
python -m uvicorn app:app --reload
```

Open http://localhost:8000. Register, sign in, connect a channel, then choose **Sample event**.

### Calendar

The **Calendar** tab opens first. Tap a date to see its events, swipe or use the arrows to change month, and use **+** to add an event. **Add sample events** fills the calendar for a demo.

Google and Outlook events appear after you start provider sync on their channel. Each sync covers one month back to one year ahead, includes every date of a repeating meeting, and follows moved, renamed and cancelled events. Events are shown in the device's time zone. Synced events are read-only, and events added here are not sent to Google or Outlook.

To use Slack, Teams or Glean, host the app at a public HTTPS address with permanent storage. Copy `.env.example` to `.env`, fill it in, and add `--env-file .env` to the `uvicorn` command. The Docker image keeps its database in `/data`, so mount a volume there.

### Permanent storage

SignalBridge uses Postgres when `DATABASE_URL` or `POSTGRES_URL` is set, and a local SQLite file otherwise. On Vercel, open the project's **Storage** tab, connect a Neon Postgres database, and redeploy. Tables are created on first start.

Open `/api/health` to check. `"storage":"postgres"` means data is kept. `"storage":"temporary"` means Vercel has no database connected, so accounts can disappear.

## Architecture

```mermaid
flowchart TD
    W[Web page on computer or phone] --> A[FastAPI app]
    T[Microsoft Teams tab] -->|same web page| A
    G[Glean action] -->|read-only search| A
    S[Slack live events] --> A
    V[Siri or Android voice relay] --> A
    A --> P[Provider readers]
    P --> X[Slack, Teams, Outlook, Google Calendar, iCloud Mail]
    A --> C[Shared core: sign-in, channels, storage]
    C --> D[(Postgres or SQLite)]
```

| File | Purpose |
| --- | --- |
| `core.py` | Shared database, sign-in, channel and storage functions |
| `app.py` | Accounts, channels, capture and the event feed |
| `providers.py` | Reads recent items from six providers |
| `calendar_events.py` | Calendar events: list, add, edit, delete, samples and sync |
| `slack_live.py` | Links a Slack workspace and receives live messages |
| `glean_action.py` | Glean sign-in and search |
| `static/` | Web page, used by both the browser and Teams |
| `teams/`, `slack/`, `glean/` | Setup files for each platform |

### Code reuse across both phases

- Teams shows the same web page as Phase 1, so there is no second interface.
- Glean searches the same `events` table.
- Live Slack messages and polled messages use the same storage function and item id, so a message is stored once.
- All eight signals share the same connect, capture, display and disconnect code.

## Technology choices

| Part | Chosen | Why | Alternative considered |
| --- | --- | --- | --- |
| Backend | FastAPI | Checks requests automatically and creates API documentation | Flask: needs extra packages for both |
| Database | Postgres when hosted, SQLite on a computer | Postgres keeps data between Vercel runs; SQLite needs no setup for local work | SQLite only: Vercel erases its file |
| Interface | Responsive web page | One page serves browsers, phones and Teams | React Native: gives an installable app but needs a second interface for Teams |
| Slack | Signed webhooks | Messages arrive when posted, even with the page closed | Polling: slower and depends on an open page |
| Teams | Personal tab | Reuses the web page | Bot: needs a separate conversation design |
| Glean | OpenAPI action with user sign-in | Data stays in SignalBridge and each person sees only their own | Indexing API: copies private items into the search index |

## Database

```mermaid
erDiagram
    users ||--o{ sessions : has
    users ||--o{ connections : has
    users ||--o{ events : owns
    users ||--o| slack_links : links
    users ||--o{ slack_states : starts
    users ||--o{ oauth_codes : approves
    users ||--o{ oauth_tokens : grants
    users { int id PK
        text email UK
        text password }
    sessions { text token PK
        int user_id FK
        int expires }
    connections { int user_id PK
        text source PK
        text secret }
    events { int id PK
        int user_id FK
        text source
        text external_id
        text body
        text mode
        text received
        text starts
        text ends
        int all_day
        text location }
    slack_links { int user_id PK
        text team_id }
    slack_states { text state PK
        int user_id FK
        int expires }
    oauth_codes { text code PK
        int user_id FK
        int expires }
    oauth_tokens { text token PK
        int user_id FK
        text kind
        int expires }
```

A unique rule on user, source and external id prevents duplicates. Passwords use salted PBKDF2. Session tokens, channel keys, sign-in codes and Glean tokens are stored only as hashes. Slack and other provider tokens are not stored. Captured text is not encrypted.

## Connect Slack

1. Replace `YOUR-APP.example.com` in `slack/manifest.yaml` with your address.
2. Create the Slack app from the manifest at https://api.slack.com/apps. Slack cannot check the events address yet, which is expected.
3. Copy the app's client ID, client secret and signing secret into `.env`, set `PUBLIC_URL`, and start SignalBridge. Then retry the address check under **Event Subscriptions** in Slack.
4. In SignalBridge, choose **Link Slack workspace** and approve.
5. Add the SignalBridge app to a public channel and post a message there.

Only public channels that contain the app are captured. Everyone who links the same workspace receives those messages. Private channels, direct messages, edits and deletions are ignored.

## Add the Teams tab

1. Run `python teams/build_package.py https://your-app-address`.
2. In Teams, open **Apps**, then **Manage your apps**, and upload `teams/signalbridge-teams.zip`. Your administrator must allow custom apps.
3. Open SignalBridge and sign in with a SignalBridge account.

Microsoft single sign-on is not included. Link Slack from a normal browser, not from inside Teams.

## Add the Glean action

You need a Glean admin or app developer role.

1. Replace `YOUR-APP.example.com` in `glean/openapi.yaml` with your address.
2. In Glean, create a custom retrieval action and upload that file.
3. Choose **OAuth User** and set the authorization address to `/oauth/authorize` and the token address to `/oauth/token` on your app.
4. Set `GLEAN_CLIENT_ID` and `GLEAN_CLIENT_SECRET` to long random values of your own, and enter the same values in Glean.
5. Copy Glean's callback URL into `GLEAN_REDIRECT_URI` and restart the app.

Each person signs in with their own SignalBridge account and sees only their own items. **Remove Glean access** in the app ends that access.

## Other providers and voice

Choose **Start provider sync** and enter a short-lived access token. The page then checks every 60 seconds while it stays open.

| Channel | What it needs |
| --- | --- |
| Slack polling | Token with channel history permission, and a channel ID |
| Teams messages | Microsoft Graph token with `Chat.Read` |
| Outlook Mail | Microsoft Graph token with `Mail.Read` |
| Outlook Calendar | Microsoft Graph token with `Calendars.Read` |
| Google Calendar | Token with `calendar.readonly` |
| Apple Mail | iCloud email and app-specific password |
| Siri and Android voice | A shortcut or client that posts text to `/api/ingest/siri` or `/api/ingest/android_voice` |

Relay requests need the `X-Signal-Key` header and JSON with `external_id` and `body`. The key is shown once, when you connect the channel.

## AI-assisted development

- **Tools:** Claude, by Anthropic. Claude Opus 5.5 is credited on an earlier commit. Claude Opus 5.6 wrote the shared core, Slack, Teams and Glean code, their tests and this README.
- **Research:** Claude looked up Slack, Microsoft Teams and Glean developer documentation before choosing each integration.
- **Approach:** new code was built on a separate branch around one shared core, with tests for each integration.
- **Checks:** automated tests, a run through the web page in Chrome, and a check of the Teams package against Microsoft's schema.
- **Review:** the changes are proposed on a branch so that the project owner can review them before merging.

## Tests

Run `python -m pytest -q`. To run the same tests on Postgres, set `TEST_DATABASE_URL` to an empty throwaway database first. The tests cover accounts, all eight channels, duplicates, separation between users, Slack signatures and sign-in, Glean sign-in and access limits, and the Teams package. They also cover calendar dates, changes and cancellations. They use local test data and do not contact live services.

## Demo steps

1. Show the README status table and the architecture diagram.
2. Register and sign in. In Calendar, add sample events, tap a date and add an event. In Channels, connect one and add a sample event.
3. If Slack is set up, post in the linked channel and watch the message appear within a few seconds.
4. Open the SignalBridge tab in Teams, if installed, and show the same feed.
5. Search for the same item from Glean, if connected.
6. Disconnect Slack, post again, and show that nothing new is captured.

## Known limits

- Teams users sign in with a SignalBridge account, not their Microsoft account.
- Only Slack has live capture. Other providers need a pasted token and an open page.
- Calendar sync reads the main calendar only, up to 2,500 events. Dated events appear in the Calendar tab, not in Activity.
- Sign-in attempts are not limited. Users can delete events they added, but not captured items.

## Application Screenshots

### Signal Channel Connections

The application supports eight productivity signal
channels with individual connection controls.


<img width="1236" height="677" alt="signal channels" src="https://github.com/user-attachments/assets/fe69ef1a-16c8-4b4f-abd7-bf827da475b7" />
