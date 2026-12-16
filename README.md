# SignalBridge V2
A shared productivity capture prototype with authenticated relay ingestion, synthetic sample events and opt-in provider polling.

## Run
Python 3.10+: `python -m pip install -r requirements.txt`, then `python -m uvicorn app:app --reload`. Open http://localhost:8000. Register and sign in. Enable channels. Sample events are synthetic. Use HTTPS outside localhost.

## Provider polling
Enable a channel and choose Start provider sync. Supply an independently obtained short-lived access token with appropriate permissions. Slack also needs a channel ID; iCloud Mail needs an email and app-specific password. Tokens are held in browser memory and sent to the backend for each request, not stored in the database. Polling runs every 60 seconds while the page remains open. Stop sync or disconnect to stop polling. Use only authorized test accounts.

- Slack: conversations.history with channel history permissions and membership.
- Teams: Microsoft Graph delegated Chat.Read; reads recent messages from up to ten chats.
- Outlook Mail: Graph Mail.Read; recent message subjects.
- Outlook Calendar: Graph Calendars.Read; event subjects.
- Google Calendar: calendar.readonly; primary calendar event summaries.
- Apple Mail: iCloud IMAP mailbox headers, not direct access to the Apple Mail app.
- Siri: configure a user-invoked Shortcut to POST approved text to `/api/ingest/siri`.
- Android: configure an authorized voice capture client to POST approved text to `/api/ingest/android_voice`.

Relay requests require X-Signal-Key and JSON fields external_id and body. Never share keys. Provider adapters are unverified against live accounts; polling is bounded and does not implement pagination, token renewal or full incremental synchronization. OAuth login flows are not included.

## Architecture
```mermaid
flowchart LR
 A[Mobile browser] --> B[FastAPI]
 P[Provider polling] --> B
 R[Authorized voice relay] --> B
 B --> D[(SQLite)]
 T[Teams tab proposed] -.-> B
 G[Glean action proposed] -.-> B
```


## High-Level System Architecture

```mermaid
flowchart TD
    A[Slack] --> I[Provider Adapters]
    B[Microsoft Teams] --> I
    C[Outlook Mail] --> I
    D[Apple Mail] --> I
    E[Siri] --> J[Authorized Voice Relay]
    F[Android Voice] --> J
    G[Google Calendar] --> I
    H[Outlook Calendar] --> I

    I --> K[FastAPI Backend]
    J --> K
    K --> L[Authentication and Validation]
    L --> M[Deduplication]
    M --> N[(SQLite Database)]
    K <--> O[Responsive Web Dashboard]

    K -.-> P[Microsoft Teams Enterprise - Proposed]
    K -.-> Q[Glean Enterprise - Proposed]
```

SignalBridge uses a centralized architecture. All eight signal channels share a common FastAPI backend. Provider adapters and authorized voice relays capture information, validate requests and store events in SQLite. Users can view their captured activity through a responsive dashboard.

FastAPI provides validation and API documentation; Flask is an alternative. SQLite is portable; PostgreSQL is an alternative for concurrent workloads. A responsive browser interface avoids native builds; React Native is an alternative.

## User Workflow

```mermaid
flowchart TD
    A[Open SignalBridge] --> B{Existing User?}
    B -->|No| C[Register Account]
    B -->|Yes| D[Login]
    C --> D
    D --> E[Authentication]
    E --> F[Open Dashboard]
    F --> G[Select Signal Channel]
    G --> H[Enable Connection]
    H --> I{Capture Method}
    I --> J[Authorized Provider Polling]
    I --> K[Authorized Relay]
    I --> L[Synthetic Sample Event]
    J --> M[Store Captured Information]
    K --> M
    L --> M
    M --> N[View Activity Dashboard]
    N --> O[Disconnect Channel]
    O --> P[Stop Future Capture]
```

## Database
Users own sessions, connections and events. Unique user/source/external ID prevents duplicates. Passwords use salted PBKDF2; session and relay keys are hashed. Registration is capped at 100 accounts; concurrent capacity is unverified.

## Enterprise and mobile scope
Teams tab and Glean custom action require HTTPS hosting, tenant authorization and identity mapping; neither is implemented. Native mobile packaging and voice client setup are not included. Use synthetic data until production security and consent controls are reviewed.

## Tests
`python -m pytest -q` checks local registration, authentication, ingestion, deduplication, revocation and isolation. Live provider behavior requires separate testing.

## Application Screenshots

### Signal Channel Connections

The application supports eight productivity signal
channels with individual connection controls.


<img width="1236" height="677" alt="signal channels" src="https://github.com/user-attachments/assets/fe69ef1a-16c8-4b4f-abd7-bf827da475b7" />


