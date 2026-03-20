# FlowRadar — Vue 3 Frontend Reference (Phase 2+)

> Written during Phase 2 after auth endpoints were defined.
> Update this document throughout Phase 3 as SSE endpoints migrate to Django.

---

## Auth Architecture

### Token Storage

Tokens are stored in `localStorage` with keys:

| Key | Content |
|---|---|
| `fr_access` | JWT access token (60 min TTL) |
| `fr_refresh` | JWT refresh token (7 day TTL) |

**Why localStorage and not cookies?**
`EventSource` (SSE) cannot send custom headers. Using `httpOnly` cookies would solve
the SSE auth problem, but adds CSRF complexity. Decision: localStorage + URL token
for SSE is resolved in Phase 3 (see Open Questions below).

---

## Store: `authStore.ts`

Location: `frontend/src/stores/authStore.ts`

### State

| Field | Type | Description |
|---|---|---|
| `user` | `AuthUser \| null` | Hydrated after login or `fetchMe()` |
| `accessToken` | `string \| null` | Current JWT access token |
| `isAuthenticated` | `computed<boolean>` | `true` if `accessToken` is not null |

### AuthUser interface

```typescript
interface AuthUser {
  id: number
  email: string
  username: string
  plan_tier: 'free' | 'pro' | 'analyst'  // extended in Phase 4
  is_beta_tester: boolean
  date_joined: string
  last_login: string | null
}
```

### Actions

| Action | Signature | Notes |
|---|---|---|
| `login()` | `(email, password) => Promise<void>` | Calls `POST /api/auth/login`, stores tokens + user |
| `register()` | `(email, username, password, confirm) => Promise<void>` | Calls `POST /api/auth/register` |
| `logout()` | `() => void` | Clears localStorage + resets state |
| `fetchMe()` | `() => Promise<void>` | Called in `App.vue` `onMounted` to rehydrate user from token |
| `refreshAccessToken()` | `() => Promise<boolean>` | Used internally by `useAuth.authFetch()` |

### Token lifecycle

```
User logs in
  → login() calls POST /api/auth/login
  → stores access (60 min) + refresh (7 days) in localStorage
  → sets user state

App reloaded
  → authStore reads fr_access from localStorage on init
  → App.vue onMounted: if isAuthenticated && !user → fetchMe()
  → fetchMe() calls GET /api/auth/me with Bearer header
  → On 401: clearTokens() → user must re-login

Protected API call
  → authFetch() attaches Bearer header automatically
  → On 401: refreshAccessToken() → retry request once
  → If refresh also fails: logout() + redirect to /login

Logout
  → logout() clears localStorage + user state
  → router.push('/login')
```

---

## Composable: `useAuth.ts`

Location: `frontend/src/composables/useAuth.ts`

Provides `authFetch()` — a drop-in replacement for `fetch()` that handles JWT:

```typescript
const { authFetch } = useAuth()

// Use exactly like fetch()
const res = await authFetch('/api/history?page_size=50')
const data = await res.json()
```

**Stores to update in Phase 3** (replace `fetch()` with `authFetch()`):
- `analysisStore.ts` — `fetchHistory()`, `fetchLakeStatus()`, `deleteRun()`
- `betaStore.ts` — all fetch calls
- `swingStore.ts` — all fetch calls
- `marketQuotesStore.ts` — all fetch calls

---

## Router: Protected Routes

Location: `frontend/src/router/index.ts`

### Route meta convention

```typescript
// Protected (requires login)
{ path: '/', component: MainView, meta: { requiresAuth: true } }

// Public (redirect to / if already authenticated)
{ path: '/login', component: LoginView, meta: { requiresAuth: false } }
```

### Navigation guard

```typescript
router.beforeEach(async (to) => {
  const authStore = useAuthStore()

  if (to.meta.requiresAuth && !authStore.isAuthenticated) {
    return { path: '/login' }         // → redirect to login
  }
  if (!to.meta.requiresAuth && authStore.isAuthenticated) {
    return { path: '/' }              // → already logged in, go home
  }
})
```

### Current route table

| Path | Component | requiresAuth |
|---|---|---|
| `/login` | LoginView | `false` |
| `/register` | RegisterView | `false` |
| `/` | MainView | `true` |
| `/beta` | BetaView | `true` |
| `/legacy` | LegacyView | `true` |
| `/history` | HistoryView | `true` |
| `/guide` | GuideView | `true` |
| `/swing` | SwingView | `true` |

---

## Auth Endpoints (Django / DRF)

All endpoints are on the Django server (`localhost:8001` in dev migration phase,
`localhost:8000` after FastAPI is removed in Phase 3).

| Method | URL | Auth required | Description |
|---|---|---|---|
| `POST` | `/api/auth/register` | ❌ | Create account → returns JWT pair + user |
| `POST` | `/api/auth/login` | ❌ | Login → returns JWT pair + user |
| `POST` | `/api/auth/token/refresh` | ❌ | Refresh access token using refresh token |
| `GET` | `/api/auth/me` | ✅ Bearer | Returns current user profile |

### Request / Response shapes

**POST /api/auth/register**
```json
// Request
{ "email": "user@example.com", "username": "trader99", "password": "SecurePass1!", "password_confirm": "SecurePass1!" }

// 201 Response
{ "user": { "id": 1, "email": "...", "username": "...", "plan_tier": "free", "is_beta_tester": false, "date_joined": "...", "last_login": null },
  "access": "<jwt>", "refresh": "<jwt>" }

// 400 Error
{ "email": ["A user with this email already exists."] }
```

**POST /api/auth/login**
```json
// Request
{ "email": "user@example.com", "password": "SecurePass1!" }

// 200 Response — same shape as register
// 400 Error
{ "non_field_errors": ["Invalid email or password."] }
```

**POST /api/auth/token/refresh**
```json
// Request
{ "refresh": "<refresh_token>" }

// 200 Response
{ "access": "<new_access_token>" }

// 401 — refresh expired → force re-login
```

**GET /api/auth/me**
```json
// Header: Authorization: Bearer <access_token>

// 200 Response
{ "id": 1, "email": "user@example.com", "username": "trader99", "plan_tier": "free",
  "is_beta_tester": false, "date_joined": "2026-03-20T12:43:18Z", "last_login": "..." }
```

---

## Nav Bar: Auth Integration

`App.vue` shows nav tabs and user menu **only when authenticated**.
When logged out, only the logo is shown (tabs are hidden).

User info in nav bar:
- Username shown (small, `font-mono`)
- Logout button (icon + text, hidden on mobile)

---

## i18n Keys Added (Phase 2)

New `auth` namespace added to both `en.ts` and `pl.ts`:

```typescript
auth: {
  loginTitle, loginSubtitle, loginButton, loggingIn, loginError, loginLink,
  registerTitle, registerSubtitle, registerButton, registering, registerError, registerLink,
  emailLabel, emailPlaceholder,
  usernameLabel, usernamePlaceholder,
  passwordLabel, passwordPlaceholder, passwordNewPlaceholder,
  passwordConfirmLabel, passwordConfirmPlaceholder,
  passwordMismatch, noAccount, hasAccount, sessionExpired,
}
```

Also added `nav.logout` to both locales.

---

## SSE Auth — Open Question (resolve before Phase 3)

Browser `EventSource` API does **not** support custom headers. Current SSE endpoints
(`/api/analysis/stream`, `/api/lake/upload/*`, etc.) are still on FastAPI (no auth).

When these endpoints migrate to Django in Phase 3, auth must be handled differently.

**Option A: Short-lived URL token (recommended)**
```typescript
// Before opening EventSource:
const token = await getOneTimeStreamToken()   // POST /api/auth/stream-token
const es = new EventSource(`/api/analysis/stream?token=${token}&ticker=AAPL`)

// Django validates the one-time token (stored in cache, expires in 30s)
```

**Option B: Cookie-based auth**
```typescript
// On login, also set a session cookie (httpOnly, SameSite=Strict)
// EventSource sends cookies automatically
// Simpler but requires CSRF handling
```

**Decision:** Document in this file before starting Phase 3 SSE migration.

---

## Plan Tier Gating (Phase 4 prep)

When Phase 4 billing is implemented, the `plan_tier` field on `AuthUser` determines
feature access. Frontend pattern for gating:

```typescript
// In a component
const authStore = useAuthStore()
const canRunBeta = computed(() =>
  authStore.user?.plan_tier === 'pro' || authStore.user?.plan_tier === 'analyst'
)
```

Backend will return `403` with `{ "code": "plan_required", "required_plan": "pro" }`
for gated endpoints. Frontend should show an upgrade prompt on this error code.
