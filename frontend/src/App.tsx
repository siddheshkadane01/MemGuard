import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react'
import {
  Activity, ArrowDownUp, ArrowRight, Check, ChevronDown, CircleAlert,
  BarChart3, Database, FileClock, Filter, Layers3, LockKeyhole,
  LogOut, Search, ShieldCheck, Sparkles, X, GitBranch, Copy, KeyRound, Plus,
} from 'lucide-react'

type Page = 'Overview' | 'Memories' | 'Review queue' | 'Conflicts' | 'Metrics' | 'Audit log'
type Memory = {
  id: string; content: string; subject_key: string | null; memory_type: string
  scope: string; status: string; confidence: number; trust_level: number
  version: number; created_at: string; updated_at: string; extra_metadata?: Record<string, unknown>
}
type Candidate = {
  id: string; content: string; status: string; memory_type: string
  subject_key: string | null; source_authority: number; created_at: string
  decision_reason: string | null
}
type Conflict = {
  id: string; subject_key: string; status: string; confidence: number
  left_memory_id: string; right_memory_id: string; detection_reason: string
  created_at: string; resolution_note: string | null
}
type Audit = { id: string; event_type: string; created_at: string; actor_id: string | null; memory_id?: string | null; candidate_id?: string | null; event_data: Record<string, unknown> }
type History = { id: string; version_number: number; snapshot: Record<string, unknown>; created_at: string; change_reason: string }
type ApiError = { error?: { code?: string; message?: string } }
type AdminTenant = { id: string; name: string; slug: string }
type AdminPrincipal = { id: string; name: string; email: string | null; is_active: boolean }
type AdminApiKey = {
  id: string; tenant_id: string; user_id: string; agent_id: string | null
  name: string; description: string | null; key_prefix: string | null
  scopes: string[]; expires_at: string | null; last_used_at: string | null
  revoked_at: string | null; created_at: string
}
type AdminKeyCreated = AdminApiKey & { key: string }

const API_BASE_URL = (import.meta.env.VITE_MEMGUARD_API_BASE_URL ?? '').replace(/\/+$/, '')

const pages: { name: Page; icon: typeof Activity }[] = [
  { name: 'Overview', icon: Layers3 }, { name: 'Memories', icon: Database },
  { name: 'Review queue', icon: FileClock }, { name: 'Conflicts', icon: CircleAlert },
  { name: 'Metrics', icon: BarChart3 },
  { name: 'Audit log', icon: Activity },
]

async function request<T>(path: string, key: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE_URL}/api/v1${path}`, {
    ...init,
    headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json', ...init.headers },
  })
  if (!response.ok) {
    const body = await response.json().catch(() => ({})) as ApiError
    throw new Error(body.error?.message ?? `Request failed (${response.status})`)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

function dateLabel(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '—' : new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }).format(date)
}

function shortId(id: string) { return `${id.slice(0, 8)}…${id.slice(-4)}` }

export default function App() {
  const [page, setPage] = useState<Page>('Overview')
  const [apiKey, setApiKey] = useState(() => sessionStorage.getItem('memguard.apiKey') ?? '')
  const [adminToken, setAdminToken] = useState(() => sessionStorage.getItem('memguard.adminToken') ?? '')
  const [keyDraft, setKeyDraft] = useState(apiKey)
  const [memories, setMemories] = useState<Memory[]>([])
  const [candidates, setCandidates] = useState<Candidate[]>([])
  const [conflicts, setConflicts] = useState<Conflict[]>([])
  const [audit, setAudit] = useState<Audit[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [filterText, setFilterText] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const [toast, setToast] = useState('')
  const [selectedMemory, setSelectedMemory] = useState<Memory | null>(null)
  const [history, setHistory] = useState<History[]>([])
  const [historyLoading, setHistoryLoading] = useState(false)

  const refresh = useCallback(async () => {
    if (!apiKey) return
    setLoading(true); setError('')
    try {
      const [m, c, f, a] = await Promise.all([
        request<Memory[]>('/memories?limit=100', apiKey),
        request<Candidate[]>('/memories/candidates', apiKey),
        request<Conflict[]>('/conflicts?status=open&limit=100', apiKey),
        request<Audit[]>('/audit/events?limit=100', apiKey),
      ])
      setMemories(m); setCandidates(c); setConflicts(f); setAudit(a)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not load MemGuard data.')
    } finally { setLoading(false) }
  }, [apiKey])

  useEffect(() => { void refresh() }, [refresh])
  useEffect(() => {
    if (!toast) return
    const timer = window.setTimeout(() => setToast(''), 3200)
    return () => window.clearTimeout(timer)
  }, [toast])

  const activeMemories = memories.filter((memory) => memory.status === 'active').length
  const needsReview = candidates.filter((candidate) => candidate.status === 'needs_review').length
  const visibleMemories = useMemo(() => memories.filter((memory) => {
    const queryMatch = `${memory.content} ${memory.subject_key ?? ''} ${memory.memory_type}`.toLowerCase().includes(filterText.toLowerCase())
    return queryMatch && (statusFilter === 'all' || memory.status === statusFilter)
  }), [filterText, memories, statusFilter])

  function saveKey(event: FormEvent) {
    event.preventDefault()
    const value = keyDraft.trim()
    if (!value) return
    sessionStorage.setItem('memguard.apiKey', value)
    setApiKey(value)
  }
  function disconnect() {
    sessionStorage.removeItem('memguard.apiKey'); setApiKey(''); setKeyDraft('')
    setMemories([]); setCandidates([]); setConflicts([]); setAudit([])
  }
  async function loginAdmin(username: string, password: string) {
    const response = await fetch(`${API_BASE_URL}/api/v1/admin/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    })
    if (!response.ok) {
      const body = await response.json().catch(() => ({})) as ApiError
      throw new Error(body.error?.message ?? `Login failed (${response.status})`)
    }
    const result = await response.json() as { access_token: string }
    sessionStorage.setItem('memguard.adminToken', result.access_token)
    sessionStorage.removeItem('memguard.apiKey')
    setApiKey('')
    setKeyDraft('')
    setAdminToken(result.access_token)
  }
  function logoutAdmin() {
    sessionStorage.removeItem('memguard.adminToken')
    setAdminToken('')
  }
  async function reviewCandidate(candidate: Candidate, decision: 'admit' | 'reject') {
    try {
      await request(`/memories/candidates/${candidate.id}/review`, apiKey, {
        method: 'POST', body: JSON.stringify({ decision, reason: decision === 'admit' ? 'Approved in MemGuard dashboard' : 'Rejected in MemGuard dashboard' }),
      })
      setToast(decision === 'admit' ? 'Candidate approved' : 'Candidate rejected')
      await refresh()
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Review could not be saved.') }
  }
  async function resolveConflict(conflict: Conflict, resolution: 'confirm' | 'dismiss') {
    try {
      await request(`/conflicts/${conflict.id}/resolve`, apiKey, {
        method: 'POST', body: JSON.stringify({ resolution, note: resolution === 'dismiss' ? 'Dismissed in dashboard' : 'Confirmed in dashboard' }),
      })
      setToast(resolution === 'dismiss' ? 'Conflict dismissed' : 'Conflict confirmed')
      await refresh()
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Resolution could not be saved.') }
  }
  async function inspectMemory(memory: Memory) {
    setSelectedMemory(memory); setHistory([]); setHistoryLoading(true)
    try { setHistory(await request<History[]>(`/memories/${memory.id}/history`, apiKey)) }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Memory history could not be loaded.') }
    finally { setHistoryLoading(false) }
  }
  async function flagMemory(memory: Memory) {
    try {
      await request(`/memories/${memory.id}/flag`, apiKey, { method: 'POST', body: JSON.stringify({ expected_version: memory.version, reason: 'Flagged for review in MemGuard dashboard' }) })
      setToast('Memory flagged for review'); setSelectedMemory(null); await refresh()
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Memory could not be flagged.') }
  }

  if (adminToken) return <AdminDashboard token={adminToken} onLogout={logoutAdmin} />
  if (!apiKey) return <ConnectScreen draft={keyDraft} setDraft={setKeyDraft} onSubmit={saveKey} onAdminLogin={loginAdmin} />

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark"><span /></div><span>memguard</span><span className="brand-beta">CONTROL</span></div>
        <div className="workspace-picker"><div className="workspace-avatar">M</div><div className="workspace-copy"><strong>My workspace</strong><span>Personal environment</span></div><ChevronDown size={15} /></div>
        <div className="nav-label">WORKSPACE</div>
        <nav className="nav-list">
          {pages.map(({ name, icon: Icon }) => <button key={name} className={`nav-item ${page === name ? 'selected' : ''}`} onClick={() => setPage(name)}><Icon size={17} strokeWidth={1.8} /><span>{name}</span>{name === 'Review queue' && needsReview > 0 && <b className="nav-count">{needsReview}</b>}</button>)}
        </nav>
        <div className="sidebar-bottom">
          <div className="system-card"><span className="live-dot" /><div><strong>System operational</strong><small>Governance layer online</small></div><ShieldCheck size={16} /></div>
          <button className="account-row" onClick={disconnect}><div className="account-avatar">S</div><div className="account-copy"><strong>Connected user</strong><span>API key session</span></div><LogOut size={15} /></button>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="breadcrumb"><span>Workspace</span><span className="crumb-slash">/</span><strong>{page}</strong></div>
          <div className="top-actions"><div className="secure-label"><LockKeyhole size={13} /> Tenant scoped</div><button className="icon-button" title="Refresh data" onClick={() => void refresh()}><ArrowDownUp size={16} /></button><div className="top-avatar">S</div></div>
        </header>
        <div className="content-wrap">
          {error && <div className="error-banner"><CircleAlert size={17} /><span>{error}</span><button onClick={() => setError('')}><X size={15} /></button></div>}
          {page === 'Overview' && <Overview memories={memories} active={activeMemories} reviews={needsReview} conflicts={conflicts.length} audit={audit} loading={loading} onNavigate={setPage} />}
          {page === 'Memories' && <MemoriesPage memories={visibleMemories} query={filterText} setQuery={setFilterText} status={statusFilter} setStatus={setStatusFilter} loading={loading} onInspect={inspectMemory} />}
          {page === 'Review queue' && <ReviewPage candidates={candidates} onReview={reviewCandidate} loading={loading} />}
          {page === 'Conflicts' && <ConflictsPage conflicts={conflicts} memories={memories} onResolve={resolveConflict} loading={loading} />}
          {page === 'Metrics' && <MetricsPage memories={memories} candidates={candidates} conflicts={conflicts} audit={audit} loading={loading} />}
          {page === 'Audit log' && <AuditPage events={audit} loading={loading} />}
          <footer className="footer"><span>MemGuard control plane</span><span>Data is scoped to your authenticated identity</span></footer>
        </div>
      </main>
      {selectedMemory && <MemoryDrawer memory={selectedMemory} history={history} loading={historyLoading} onClose={() => setSelectedMemory(null)} onFlag={() => void flagMemory(selectedMemory)} />}
      {toast && <div className="toast"><Check size={16} />{toast}</div>}
    </div>
  )
}

function ConnectScreen({ draft, setDraft, onSubmit, onAdminLogin }: { draft: string; setDraft: (value: string) => void; onSubmit: (event: FormEvent) => void; onAdminLogin: (username: string, password: string) => Promise<void> }) {
  const [adminMode, setAdminMode] = useState(false)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [loginError, setLoginError] = useState('')
  const [loginBusy, setLoginBusy] = useState(false)
  async function submitAdminLogin(event: FormEvent) {
    event.preventDefault()
    setLoginBusy(true); setLoginError('')
    try { await onAdminLogin(username, password) }
    catch (cause) { setLoginError(cause instanceof Error ? cause.message : 'Admin sign-in failed.') }
    finally { setLoginBusy(false) }
  }
  return <div className="connect-page"><div className="connect-card"><div className="brand connect-brand"><div className="brand-mark"><span /></div><span>memguard</span></div><div className="connect-eyebrow"><span className="live-dot" /> MEMORY INFRASTRUCTURE</div><h1>{adminMode ? <>Admin <em>access.</em></> : <>Memory for future<br /><em>interactions.</em></>}</h1><p>{adminMode ? 'Sign in to manage tenant API keys and their access.' : 'MemGuard gives your agents a persistent memory layer across interactions. Connect to the dashboard to see what they remember and review proposed changes.'}</p>{adminMode ? <form onSubmit={(event) => void submitAdminLogin(event)}><label htmlFor="admin-username">Username</label><input id="admin-username" autoComplete="username" value={username} onChange={(event) => setUsername(event.target.value)} required /><label htmlFor="admin-password">Password</label><input id="admin-password" type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required />{loginError && <div className="admin-login-error" role="alert">{loginError}</div>}<button className="primary-button" type="submit" disabled={loginBusy}>{loginBusy ? 'Signing in…' : 'Sign in securely'} <ArrowRight size={16} /></button><button className="admin-switch" type="button" onClick={() => { setAdminMode(false); setLoginError('') }}>Connect with an API key instead</button></form> : <><form onSubmit={onSubmit}><label htmlFor="api-key">API key</label><input id="api-key" type="password" autoComplete="off" placeholder="mg_live_…" value={draft} onChange={(event) => setDraft(event.target.value)} /><button className="primary-button" type="submit">Connect securely <ArrowRight size={16} /></button></form><div className="connect-foot"><LockKeyhole size={14} /> Key is kept in this browser session only</div><button className="admin-switch" type="button" onClick={() => setAdminMode(true)}>Administrator? Sign in to manage API keys <ArrowRight size={14} /></button></>}
    <section className="enterprise-intro" aria-labelledby="enterprise-title">
      <h2 id="enterprise-title">How your memory layer works</h2>
      <p>Your applications and AI agents can carry useful context into future interactions through MemGuard.</p>
      <ol>
        <li><strong>Connect</strong><span>Connect your application or agent to the MemGuard API.</span></li>
        <li><strong>Submit</strong><span>Agents propose useful context, such as “Customer prefers email.”</span></li>
        <li><strong>Review</strong><span>MemGuard evaluates proposed memories against its policies.</span></li>
        <li><strong>Store</strong><span>Accepted memories persist for future interactions.</span></li>
        <li><strong>View</strong><span>Use this dashboard to browse memories and pending reviews.</span></li>
      </ol>
    </section>
    </div><div className="connect-side"><div className="orbit orbit-one" /><div className="orbit orbit-two" /><div className="connect-art"><div className="art-node art-core"><ShieldCheck size={28} /></div><div className="art-node art-a"><Database size={19} /></div><div className="art-node art-b"><Sparkles size={19} /></div><div className="art-node art-c"><Activity size={19} /></div><div className="art-line line-a" /><div className="art-line line-b" /><div className="art-line line-c" /><div className="art-caption">Context that carries forward.<br />A clear view of memory.</div></div><div className="connect-version">MEMGUARD / CONTROL PLANE</div></div></div>
}

async function adminRequest<T>(path: string, token: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE_URL}/api/v1/admin${path}`, {
    ...init,
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', ...init.headers },
  })
  if (!response.ok) {
    const body = await response.json().catch(() => ({})) as ApiError
    throw new Error(body.error?.message ?? `Request failed (${response.status})`)
  }
  return response.json() as Promise<T>
}

function AdminDashboard({ token, onLogout }: { token: string; onLogout: () => void }) {
  const [tenantIdDraft, setTenantIdDraft] = useState('')
  const [tenant, setTenant] = useState<AdminTenant | null>(null)
  const [users, setUsers] = useState<AdminPrincipal[]>([])
  const [agents, setAgents] = useState<AdminPrincipal[]>([])
  const [keys, setKeys] = useState<AdminApiKey[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [formOpen, setFormOpen] = useState(false)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [userId, setUserId] = useState('')
  const [agentId, setAgentId] = useState('')
  const [scopes, setScopes] = useState<string[]>(['memory:read'])
  const [expiry, setExpiry] = useState('')
  const [createdKey, setCreatedKey] = useState('')
  const [copyStatus, setCopyStatus] = useState('')

  const loadTenant = useCallback(async (id = tenantIdDraft.trim()) => {
    if (!id) { setError('Enter the tenant UUID to manage its API keys.'); return }
    setBusy(true); setError(''); setSuccess(''); setCreatedKey('')
    try {
      const [tenantResult, userResult, agentResult, keyResult] = await Promise.all([
        adminRequest<AdminTenant>(`/tenants/${encodeURIComponent(id)}`, token),
        adminRequest<AdminPrincipal[]>(`/tenants/${encodeURIComponent(id)}/users`, token),
        adminRequest<AdminPrincipal[]>(`/tenants/${encodeURIComponent(id)}/agents`, token),
        adminRequest<AdminApiKey[]>(`/tenants/${encodeURIComponent(id)}/api-keys`, token),
      ])
      setTenant(tenantResult); setUsers(userResult); setAgents(agentResult); setKeys(keyResult)
      setTenantIdDraft(id)
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Tenant data could not be loaded.') }
    finally { setBusy(false) }
  }, [tenantIdDraft, token])

  async function submitCreateKey(event: FormEvent) {
    event.preventDefault()
    if (!tenant) return
    setBusy(true); setError(''); setSuccess('')
    try {
      const payload = {
        user_id: userId,
        agent_id: agentId || null,
        name: name.trim(),
        description: description.trim() || null,
        scopes,
        expires_at: expiry ? new Date(expiry).toISOString() : null,
      }
      const result = await adminRequest<AdminKeyCreated>(`/tenants/${tenant.id}/api-keys`, token, {
        method: 'POST', body: JSON.stringify(payload),
      })
      setName(''); setDescription(''); setExpiry(''); setAgentId(''); setScopes(['memory:read'])
      await loadTenant(tenant.id)
      setCreatedKey(result.key)
      setSuccess('API key created. Copy it now; it will only be shown once.')
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'API key could not be created.') }
    finally { setBusy(false) }
  }

  async function revokeKey(key: AdminApiKey) {
    if (!tenant || !window.confirm(`Revoke "${key.name}"? Applications using it will lose access immediately.`)) return
    setBusy(true); setError(''); setSuccess('')
    try {
      await adminRequest<AdminApiKey>(`/tenants/${tenant.id}/api-keys/${key.id}/revoke`, token, { method: 'POST' })
      setSuccess(`${key.name} was revoked.`)
      await loadTenant(tenant.id)
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'API key could not be revoked.') }
    finally { setBusy(false) }
  }

  async function rotateKey(key: AdminApiKey) {
    if (!tenant || !window.confirm(`Rotate "${key.name}"? The current key will stop working immediately.`)) return
    setBusy(true); setError(''); setSuccess('')
    try {
      const replacement = await adminRequest<AdminKeyCreated>(`/tenants/${tenant.id}/api-keys/${key.id}/rotate`, token, {
        method: 'POST',
        body: JSON.stringify({
          user_id: key.user_id,
          agent_id: key.agent_id,
          name: key.name,
          description: key.description,
          scopes: key.scopes,
          expires_at: key.expires_at,
        }),
      })
      await loadTenant(tenant.id)
      setCreatedKey(replacement.key)
      setSuccess('API key rotated. Copy the replacement key now; it will only be shown once.')
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'API key could not be rotated.') }
    finally { setBusy(false) }
  }

  async function copyCreatedKey() {
    try {
      await navigator.clipboard.writeText(createdKey)
      setCopyStatus('Copied to clipboard')
      window.setTimeout(() => setCopyStatus(''), 1800)
    } catch { setCopyStatus('Clipboard access unavailable; select and copy the key manually.') }
  }

  function toggleScope(scope: string) {
    setScopes((current) => current.includes(scope) ? current.filter((value) => value !== scope) : [...current, scope])
  }

  return <div className="admin-shell">
    <aside className="admin-sidebar">
      <div className="brand"><div className="brand-mark"><span /></div><span>memguard</span><span className="brand-beta">ADMIN</span></div>
      <div className="admin-nav-label">CONTROL PLANE</div>
      <div className="admin-nav-item selected"><KeyRound size={17} /><span>API keys</span></div>
      <div className="admin-sidebar-bottom"><div className="system-card"><span className="live-dot" /><div><strong>Admin session</strong><small>JWT authenticated</small></div><ShieldCheck size={16} /></div><button className="account-row" onClick={onLogout}><div className="account-avatar">A</div><div className="account-copy"><strong>Administrator</strong><span>Sign out securely</span></div><LogOut size={15} /></button></div>
    </aside>
    <main className="admin-main">
      <header className="topbar"><div className="breadcrumb"><span>Administration</span><span className="crumb-slash">/</span><strong>API keys</strong></div><div className="top-actions"><div className="secure-label"><LockKeyhole size={13} /> Admin-only access</div><button className="icon-button" title="Sign out" onClick={onLogout}><LogOut size={16} /></button></div></header>
      <div className="admin-content">
        <div className="page-heading"><div><div className="eyebrow">CREDENTIAL MANAGEMENT</div><h1>API keys</h1><p>Issue and revoke tenant-scoped <code>mg_live_…</code> keys. New keys are shown only once.</p></div></div>
        <section className="panel admin-tenant-panel">
          <div className="panel-heading"><div><h2>Select a tenant</h2><p>Use the tenant UUID from the customer request.</p></div><div className="admin-tenant-icon"><Database size={17} /></div></div>
          <form className="admin-tenant-form" onSubmit={(event) => { event.preventDefault(); void loadTenant() }}>
            <label htmlFor="tenant-uuid">Tenant UUID</label><input id="tenant-uuid" value={tenantIdDraft} onChange={(event) => setTenantIdDraft(event.target.value)} placeholder="00000000-0000-0000-0000-000000000000" />
            <button className="primary-button" type="submit" disabled={busy}>{busy ? 'Loading…' : 'Load tenant'} <ArrowRight size={15} /></button>
          </form>
          {tenant && <div className="admin-tenant-summary"><div className="workspace-avatar">{tenant.name.slice(0, 1).toUpperCase()}</div><div><strong>{tenant.name}</strong><span>{tenant.slug} · {tenant.id}</span></div><span className="admin-key-count">{keys.length} keys</span></div>}
        </section>
        {error && <div className="error-banner"><CircleAlert size={17} /><span>{error}</span><button onClick={() => setError('')}><X size={15} /></button></div>}
        {success && <div className="admin-success-banner"><Check size={16} /><span>{success}</span><button onClick={() => setSuccess('')}><X size={15} /></button></div>}
        {createdKey && <section className="admin-reveal-panel" aria-live="polite"><div className="admin-reveal-icon"><KeyRound size={19} /></div><div className="admin-reveal-copy"><strong>Copy this key now</strong><p>MemGuard cannot show the full key again after you dismiss this panel.</p><code>{createdKey}</code>{copyStatus && <small>{copyStatus}</small>}</div><div className="admin-reveal-actions"><button className="secondary-button" onClick={() => void copyCreatedKey()}><Copy size={15} /> Copy key</button><button className="icon-button" title="Dismiss one-time key" onClick={() => { setCreatedKey(''); setCopyStatus('') }}><X size={16} /></button></div></section>}
        {tenant && <section className="panel admin-keys-panel">
          <div className="panel-heading"><div><h2>Issued keys</h2><p>Manage credentials for {tenant.name}.</p></div><button className="primary-button admin-create-button" onClick={() => setFormOpen((value) => !value)}><Plus size={15} /> {formOpen ? 'Close form' : 'Generate key'}</button></div>
          {formOpen && <form className="admin-key-form" onSubmit={(event) => void submitCreateKey(event)}>
            <div className="admin-form-grid">
              <div><label htmlFor="key-name">Key name</label><input id="key-name" value={name} onChange={(event) => setName(event.target.value)} placeholder="Production integration" required maxLength={100} /></div>
              <div><label htmlFor="key-user">User</label><select id="key-user" value={userId} onChange={(event) => setUserId(event.target.value)} required><option value="">Select a user</option>{users.map((user) => <option key={user.id} value={user.id}>{user.name}{user.email ? ` · ${user.email}` : ''}</option>)}</select></div>
              <div><label htmlFor="key-agent">Agent (optional)</label><select id="key-agent" value={agentId} onChange={(event) => setAgentId(event.target.value)}><option value="">No specific agent</option>{agents.map((agent) => <option key={agent.id} value={agent.id}>{agent.name}</option>)}</select></div>
              <div><label htmlFor="key-expiry">Expiration (optional)</label><input id="key-expiry" type="datetime-local" value={expiry} onChange={(event) => setExpiry(event.target.value)} /></div>
              <div className="admin-form-wide"><label htmlFor="key-description">Description (optional)</label><input id="key-description" value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Purpose or request reference" maxLength={500} /></div>
            </div>
            <fieldset className="admin-scopes"><legend>Access scopes</legend><div className="admin-scope-grid">{['memory:read', 'memory:tenant_shared', 'memory:admin', 'memory:destructive'].map((scope) => <label key={scope}><input type="checkbox" checked={scopes.includes(scope)} onChange={() => toggleScope(scope)} /> <code>{scope}</code></label>)}</div><p className="admin-scope-help">Tenant-shared expands memory visibility; admin bypasses memory visibility filters; destructive enables destructive MCP tools when configured.</p></fieldset>
            <div className="admin-form-footer"><span>Key material is stored only as a keyed digest.</span><button className="primary-button" type="submit" disabled={busy || !userId || scopes.length === 0}>{busy ? 'Generating…' : 'Generate API key'} <ArrowRight size={15} /></button></div>
          </form>}
          {keys.length === 0 ? <div className="admin-empty"><KeyRound size={22} /><strong>No API keys yet</strong><span>Create the first key for this tenant.</span></div> : <div className="admin-key-list">{keys.map((key) => {
            const expired = key.expires_at ? new Date(key.expires_at).getTime() <= Date.now() : false
            const state = key.revoked_at ? 'Revoked' : expired ? 'Expired' : 'Active'
            return <article className="admin-key-row" key={key.id}><div className={`admin-key-symbol ${state.toLowerCase()}`}><KeyRound size={17} /></div><div className="admin-key-main"><div className="admin-key-title"><strong>{key.name}</strong><span className={`admin-key-status ${state.toLowerCase()}`}>{state}</span></div><div className="admin-key-prefix"><code>mg_live_{key.key_prefix ?? '••••••••'}…</code><span>Created {dateLabel(key.created_at)}</span></div><div className="admin-key-scopes">{key.scopes.map((scope) => <span key={scope}>{scope}</span>)}</div>{key.description && <p className="admin-key-description">{key.description}</p>}<small>User {shortId(key.user_id)}{key.agent_id ? ` · Agent ${shortId(key.agent_id)}` : ''}{key.expires_at ? ` · Expires ${dateLabel(key.expires_at)}` : ' · No expiry'}</small></div>{state === 'Active' && <div className="admin-key-actions"><button className="admin-rotate-button" disabled={busy} onClick={() => void rotateKey(key)}>Rotate</button><button className="admin-revoke-button" disabled={busy} onClick={() => void revokeKey(key)}>Revoke</button></div>}</article>
          })}</div>}
        </section>}
        <footer className="footer"><span>MemGuard control plane</span><span>Key secrets are never persisted or logged</span></footer>
      </div>
    </main>
  </div>
}

function PageHeader({ eyebrow, title, description, action }: { eyebrow: string; title: string; description: string; action?: ReactNode }) {
  return <div className="page-heading"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{description}</p></div>{action}</div>
}

function Overview({ memories, active, reviews, conflicts, audit, loading, onNavigate }: { memories: Memory[]; active: number; reviews: number; conflicts: number; audit: Audit[]; loading: boolean; onNavigate: (page: Page) => void }) {
  const recent = [...memories].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 5)
  const days = Array.from({ length: 12 }, (_, index) => { const day = new Date(); day.setHours(0, 0, 0, 0); day.setDate(day.getDate() - (11 - index)); return day })
  const counts = days.map((day) => memories.filter((memory) => { const created = new Date(memory.created_at); return created >= day && created < new Date(day.getTime() + 86400000) }).length)
  const peak = Math.max(1, ...counts)
  return <>
    <PageHeader eyebrow="CONTROL CENTER" title="Memory, in view." description="A clear read on what your agents remember and what needs your attention." action={<button className="secondary-button" onClick={() => onNavigate('Memories')}><Database size={15} /> Explore memories</button>} />
    <section className="stat-grid">
      <StatCard label="Active memories" value={active} sub={`${memories.length} total records`} icon={Database} tone="blue" trend="Canonical" />
      <StatCard label="Awaiting review" value={reviews} sub="Owner decision required" icon={FileClock} tone="amber" trend={reviews ? 'Needs attention' : 'All clear'} />
      <StatCard label="Open conflicts" value={conflicts} sub="Contradictions to resolve" icon={CircleAlert} tone="rose" trend={conflicts ? 'Review queue' : 'No conflicts'} />
      <StatCard label="Recent activity" value={audit.length} sub="Visible audit events" icon={Activity} tone="green" trend="Last 100 events" />
    </section>
    <section className="overview-grid">
      <div className="panel activity-panel"><div className="panel-heading"><div><h2>Memory activity</h2><p>New records by day in the loaded set</p></div><button className="text-button" onClick={() => onNavigate('Memories')}>View all <ArrowRight size={14} /></button></div><div className="chart-wrap"><div className="chart-labels"><span>{peak}</span><span>{Math.ceil(peak * .66)}</span><span>{Math.ceil(peak * .33)}</span><span>0</span></div><div className="chart"><div className="chart-grid"><i /><i /><i /><i /></div><div className="chart-bars">{counts.map((count, index) => <div key={index} title={`${days[index].toLocaleDateString()}: ${count} records`} className={`chart-bar ${index > 8 ? 'recent' : ''}`} style={{ height: `${count ? Math.max(5, count / peak * 100) : 0}%` }}><span /></div>)}</div><div className="chart-x"><span>12 days ago</span><span>Today</span></div></div></div><div className="chart-legend"><span><i className="legend-blue" /> Memory records</span><span className="chart-note">Loaded records only</span></div></div>
      <div className="panel governance-panel"><div className="panel-heading"><div><h2>Governance health</h2><p>Control signals from your workspace</p></div><div className="health-mark"><ShieldCheck size={18} /></div></div><div className="health-score"><div className="health-ring"><span><ShieldCheck size={20} /></span></div><div><strong>{conflicts + reviews === 0 ? 'No open decisions' : 'Review recommended'}</strong><p>{conflicts + reviews === 0 ? 'No unresolved items in the loaded queues.' : `${reviews + conflicts} items are waiting for attention.`}</p></div></div><div className="health-list"><HealthRow label="Access scope" value="Backend enforced" good /><HealthRow label="Audit trail" value={`${audit.length} loaded events`} good /><HealthRow label="Memory freshness" value="Timestamps available" good /></div><button className="outline-wide" onClick={() => onNavigate('Review queue')}>Open governance queue <ArrowRight size={14} /></button></div>
    </section>
    <section className="panel recent-panel"><div className="panel-heading"><div><h2>Recently updated</h2><p>The latest changes to your memory store</p></div><button className="text-button" onClick={() => onNavigate('Memories')}>All memories <ArrowRight size={14} /></button></div><MemoryTable memories={recent} loading={loading} compact /></section>
  </>
}

function StatCard({ label, value, sub, icon: Icon, tone, trend }: { label: string; value: number; sub: string; icon: typeof Activity; tone: string; trend: string }) {
  return <div className="stat-card"><div className="stat-top"><span>{label}</span><div className={`stat-icon ${tone}`}><Icon size={17} /></div></div><div className="stat-value">{value}<span className={`stat-trend ${tone}`}>{trend}</span></div><div className="stat-sub">{sub}</div></div>
}
function HealthRow({ label, value, good }: { label: string; value: string; good?: boolean }) { return <div className="health-row"><span>{label}</span><span className={good ? 'health-good' : ''}><i />{value}</span></div> }

function MemoriesPage({ memories, query, setQuery, status, setStatus, loading, onInspect }: { memories: Memory[]; query: string; setQuery: (value: string) => void; status: string; setStatus: (value: string) => void; loading: boolean; onInspect: (memory: Memory) => void }) {
  return <><PageHeader eyebrow="MEMORY STORE" title="What’s remembered." description="Browse canonical memories visible to your authenticated scope." /><div className="toolbar"><div className="search-field"><Search size={16} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search memory content or subject" /></div><div className="select-wrap"><Filter size={15} /><select value={status} onChange={(event) => setStatus(event.target.value)}><option value="all">All statuses</option><option value="active">Active</option><option value="flagged">Flagged</option><option value="superseded">Superseded</option><option value="expired">Expired</option></select><ChevronDown size={14} /></div><span className="result-count">{memories.length} loaded records</span></div><div className="panel table-panel"><MemoryTable memories={memories} loading={loading} onInspect={onInspect} /></div></>
}

function MemoryTable({ memories, loading, compact = false, onInspect }: { memories: Memory[]; loading: boolean; compact?: boolean; onInspect?: (memory: Memory) => void }) {
  if (loading && !memories.length) return <div className="empty-state"><div className="spinner" />Loading memories</div>
  if (!memories.length) return <div className="empty-state"><Database size={22} /><strong>No memories found</strong><span>Records will appear here as they become visible to your scope.</span></div>
  return <div className="table-scroll"><table><thead><tr><th>MEMORY</th><th>TYPE</th><th>STATUS</th><th>CONFIDENCE</th><th>UPDATED</th>{onInspect && <th />}</tr></thead><tbody>{memories.map((memory) => <tr key={memory.id}><td><div className="memory-cell"><div className="row-glyph"><Database size={15} /></div><div className="memory-text"><strong>{memory.subject_key || memory.content.slice(0, 74)}</strong><span>{compact ? memory.content.slice(0, 88) : `${memory.scope} · ${shortId(memory.id)}`}</span></div></div></td><td><span className="type-chip">{memory.memory_type}</span></td><td><StatusBadge status={memory.status} /></td><td><div className="confidence"><span>{Math.round(memory.confidence * 100)}%</span><i><b style={{ width: `${memory.confidence * 100}%` }} /></i></div></td><td className="date-cell">{dateLabel(memory.updated_at)}</td>{onInspect && <td><button className="row-open" onClick={() => onInspect(memory)}>Inspect <ArrowRight size={13} /></button></td>}</tr>)}</tbody></table></div>
}
function StatusBadge({ status }: { status: string }) { return <span className={`status-badge ${status.replaceAll('_', '-')}`}><i />{status.replaceAll('_', ' ')}</span> }

function MemoryDrawer({ memory, history, loading, onClose, onFlag }: { memory: Memory; history: History[]; loading: boolean; onClose: () => void; onFlag: () => void }) {
  const lineage = memory.extra_metadata?.source_memory_ids
  return <div className="drawer-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}><aside className="memory-drawer"><div className="drawer-top"><div><div className="eyebrow">MEMORY RECORD</div><h2>Provenance & history</h2></div><button className="icon-button" aria-label="Close details" onClick={onClose}><X size={17} /></button></div><div className="drawer-content"><div className="drawer-content-text">{memory.content}</div><div className="drawer-meta-grid"><div><span>TYPE</span><strong>{memory.memory_type}</strong></div><div><span>STATUS</span><StatusBadge status={memory.status} /></div><div><span>CONFIDENCE</span><strong>{Math.round(memory.confidence * 100)}%</strong></div><div><span>TRUST</span><strong>{Math.round(memory.trust_level * 100)}%</strong></div><div><span>SCOPE</span><strong>{memory.scope}</strong></div><div><span>VERSION</span><strong>v{memory.version}</strong></div></div><div className="drawer-section"><h3><GitBranch size={15} /> Lineage</h3>{Array.isArray(lineage) && lineage.length ? <div className="lineage-list">{lineage.map((id) => <div key={String(id)}><span className="lineage-node" />Source memory <code>{shortId(String(id))}</code></div>)}</div> : <p>No source memory links recorded in this memory’s metadata.</p>}</div><div className="drawer-section"><h3><FileClock size={15} /> Version history</h3>{loading ? <p>Loading version history</p> : history.length ? <div className="history-list">{history.map((entry) => <div className="history-item" key={entry.id}><div><strong>Version {entry.version_number}</strong><time>{dateLabel(entry.created_at)}</time></div><p>{String(entry.snapshot.content ?? 'Version snapshot')}</p><small>{entry.change_reason}</small></div>)}</div> : <p>No earlier versions are available for this record.</p>}</div><div className="drawer-id">Record ID <code>{memory.id}</code><span>Created {dateLabel(memory.created_at)} · Updated {dateLabel(memory.updated_at)}</span></div></div><div className="drawer-actions"><button className="secondary-button" onClick={onClose}>Close</button><button className="primary-button compact-button" onClick={onFlag} disabled={memory.status !== 'active'}>Flag for review</button></div></aside></div>
}

function ReviewPage({ candidates, onReview, loading }: { candidates: Candidate[]; onReview: (candidate: Candidate, decision: 'admit' | 'reject') => void; loading: boolean }) {
  const queue = candidates.filter((candidate) => candidate.status === 'needs_review')
  return <><PageHeader eyebrow="OWNER REVIEW" title="A human in the loop." description="Candidates that need an explicit owner decision before admission." action={<div className="queue-count"><span>{queue.length}</span> pending decision{queue.length === 1 ? '' : 's'}</div>} />{loading && !candidates.length ? <div className="panel empty-state">Loading review queue</div> : queue.length ? <div className="review-list">{queue.map((candidate) => <article className="review-card" key={candidate.id}><div className="review-card-top"><div className="review-type"><div className="row-glyph amber-glyph"><FileClock size={16} /></div><div><span className="eyebrow">{candidate.memory_type} memory</span><strong>{candidate.subject_key || 'Uncategorized candidate'}</strong></div></div><StatusBadge status={candidate.status} /></div><blockquote>{candidate.content}</blockquote><div className="review-meta"><span>Source authority <strong>{Math.round(candidate.source_authority * 100)}%</strong></span><span>Submitted {dateLabel(candidate.created_at)}</span><span>Reason: {candidate.decision_reason ?? 'Review required'}</span></div><div className="review-actions"><button className="reject-button" onClick={() => onReview(candidate, 'reject')}>Reject</button><button className="primary-button compact-button" onClick={() => onReview(candidate, 'admit')}><Check size={15} /> Approve memory</button></div></article>)}</div> : <div className="panel empty-state"><div className="empty-icon green-empty"><Check size={20} /></div><strong>Queue is clear</strong><span>No candidates currently need your review.</span></div>}</>
}

function ConflictsPage({ conflicts, memories, onResolve, loading }: { conflicts: Conflict[]; memories: Memory[]; onResolve: (conflict: Conflict, resolution: 'confirm' | 'dismiss') => void; loading: boolean }) {
  const memoryMap = new Map(memories.map((memory) => [memory.id, memory]))
  return <><PageHeader eyebrow="CONFLICT REVIEW" title="When facts disagree." description="Resolve contradictory memories while preserving a clear governance record." action={<div className="queue-count conflict-count"><span>{conflicts.length}</span> open conflict{conflicts.length === 1 ? '' : 's'}</div>} />{loading && !conflicts.length ? <div className="panel empty-state">Loading conflict cases</div> : conflicts.length ? <div className="conflict-list">{conflicts.map((conflict) => { const left = memoryMap.get(conflict.left_memory_id); const right = memoryMap.get(conflict.right_memory_id); return <article className="panel conflict-card" key={conflict.id}><div className="conflict-head"><div><div className="eyebrow">SUBJECT KEY</div><h2>{conflict.subject_key}</h2></div><span className="confidence-pill"><CircleAlert size={14} /> {Math.round(conflict.confidence * 100)}% mismatch</span></div><div className="conflict-compare"><div className="fact-box"><span className="fact-label">MEMORY A <span>{left?.status ?? shortId(conflict.left_memory_id)}</span></span><p>{left?.content ?? `Memory ${shortId(conflict.left_memory_id)} is outside the current loaded page.`}</p><small>{left ? `Trust ${Math.round(left.trust_level * 100)}% · updated ${dateLabel(left.updated_at)}` : shortId(conflict.left_memory_id)}</small></div><div className="versus">VS</div><div className="fact-box fact-new"><span className="fact-label">MEMORY B <span>{right?.status ?? shortId(conflict.right_memory_id)}</span></span><p>{right?.content ?? `Memory ${shortId(conflict.right_memory_id)} is outside the current loaded page.`}</p><small>{right ? `Trust ${Math.round(right.trust_level * 100)}% · updated ${dateLabel(right.updated_at)}` : shortId(conflict.right_memory_id)}</small></div></div><div className="conflict-footer"><span>Detected {dateLabel(conflict.created_at)} · {conflict.detection_reason.replaceAll('_', ' ')}</span><div><button className="reject-button" onClick={() => onResolve(conflict, 'dismiss')}>Dismiss</button><button className="secondary-button small-button" onClick={() => onResolve(conflict, 'confirm')}><Check size={14} /> Confirm conflict</button></div></div></article> })}</div> : <div className="panel empty-state"><div className="empty-icon green-empty"><ShieldCheck size={20} /></div><strong>No open conflicts</strong><span>Contradictory memories will appear here for review.</span></div>}</>
}

function AuditPage({ events, loading }: { events: Audit[]; loading: boolean }) {
  return <><PageHeader eyebrow="AUDIT TRAIL" title="A record of decisions." description="Governance events visible within your authenticated tenant and memory scope." /><div className="panel table-panel">{loading && !events.length ? <div className="empty-state">Loading audit events</div> : events.length ? <div className="audit-list">{events.map((event) => <div className="audit-row" key={event.id}><div className="audit-icon"><Activity size={15} /></div><div className="audit-main"><strong>{event.event_type.replaceAll('.', ' ').replaceAll('_', ' ')}</strong><span>{event.memory_id ? `Memory ${shortId(event.memory_id)}` : event.candidate_id ? `Candidate ${shortId(event.candidate_id)}` : 'Governance event'}{event.actor_id ? ` · Actor ${shortId(event.actor_id)}` : ''}</span></div><time>{dateLabel(event.created_at)}</time><button className="icon-button audit-more" title="View event details" onClick={(e) => e.currentTarget.nextElementSibling?.classList.toggle('open')}><ChevronDown size={15} /></button><pre className="audit-details">{JSON.stringify(event.event_data, null, 2)}</pre></div>)}</div> : <div className="empty-state"><Activity size={22} /><strong>No audit activity yet</strong><span>Events will appear as governed actions are recorded.</span></div>}</div></>
}

function MetricsPage({ memories, candidates, conflicts, audit, loading }: { memories: Memory[]; candidates: Candidate[]; conflicts: Conflict[]; audit: Audit[]; loading: boolean }) {
  const statusCounts = new Map<string, number>()
  const typeCounts = new Map<string, number>()
  memories.forEach((memory) => { statusCounts.set(memory.status, (statusCounts.get(memory.status) ?? 0) + 1); typeCounts.set(memory.memory_type, (typeCounts.get(memory.memory_type) ?? 0) + 1) })
  const rows = (values: Map<string, number>) => [...values].sort(([a], [b]) => a.localeCompare(b))
  return <><PageHeader eyebrow="WORKSPACE METRICS" title="Signals, with context." description="Counts reflect the records returned to this session by the scoped API." />{loading && !memories.length ? <div className="panel empty-state">Loading workspace metrics</div> : <><section className="stat-grid"><StatCard label="Loaded memories" value={memories.length} sub="API page limit: 100" icon={Database} tone="blue" trend="Visible set" /><StatCard label="Candidates" value={candidates.length} sub="Latest API response" icon={FileClock} tone="amber" trend="Visible set" /><StatCard label="Open conflicts" value={conflicts.length} sub="Open conflict cases" icon={CircleAlert} tone="rose" trend="Current queue" /><StatCard label="Audit events" value={audit.length} sub="Latest API response" icon={Activity} tone="green" trend="Latest 100" /></section><section className="metrics-grid"><MetricBreakdown title="Memory status" rows={rows(statusCounts)} total={memories.length} /><MetricBreakdown title="Memory type" rows={rows(typeCounts)} total={memories.length} /></section><p className="metrics-note">These are page-level counts from the most recent API responses. They are not tenant-wide totals when additional records exist beyond the endpoint limits.</p></>}</>
}

function MetricBreakdown({ title, rows, total }: { title: string; rows: [string, number][]; total: number }) {
  return <section className="panel metric-panel"><div className="panel-heading"><div><h2>{title}</h2><p>Distribution in the loaded memory set</p></div><span className="type-chip">{total} records</span></div>{rows.length ? <div className="metric-rows">{rows.map(([label, count]) => <div className="metric-row" key={label}><div><span>{label.replaceAll('_', ' ')}</span><strong>{count}</strong></div><div className="metric-track"><i style={{ width: `${total ? count / total * 100 : 0}%` }} /></div></div>)}</div> : <div className="metric-empty">No memory records returned.</div>}</section>
}
