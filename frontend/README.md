# ServiceDesk AI: frontend

React 19 + Vite + Tailwind CSS 4 + React Router 7. The whole app is described in the [root README](../README.md);
this file only covers working in this folder.

```powershell
npm install
npm run dev        # http://localhost:5173, proxies /api to http://127.0.0.1:8000 (start the backend first)
npm test           # Vitest + React Testing Library (jsdom)
npm run lint       # oxlint
npm run build      # production build into dist/
```

## How it is organised

| Path | What |
|---|---|
| `src/api/client.js` | The only place that calls `fetch`. Adds the Bearer token, turns FastAPI errors into readable messages, signs the user out on an expired session. |
| `src/auth/` | `AuthProvider` (session, login, register), `RequireAuth` and `RequireRole` guards. |
| `src/pages/` | One file per screen. Role differences are decided by the backend; the UI only hides what a role cannot use. |
| `src/components/` | Shared pieces (badges, SLA badge, notification bell, workflow run steps, states). |
| `src/lib/constants.js` | Navigation per role and the label tables. |
| `src/test/` | Test harness: `mockApi` (a fake backend that records every call) and `renderApp` (the real app, signed in as a chosen role). |

## Testing approach

Tests render the **real application** and fake only the network, so routing, the auth guards, data fetching and the pages are
exercised together. Each test file also checks what must *not* happen (for example that an employee's page makes no
workflow requests). Hiding a button is a convenience, not security: the access rules are enforced and tested on the server.
