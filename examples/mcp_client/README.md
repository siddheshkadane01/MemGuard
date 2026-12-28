# MemGuard MCP client

The MCP transport is host-authenticated. Configure a server-side API key and
construct `MemGuardMCPServer` with it; do not expose tenant, user, agent, role,
or scope fields as client arguments. Safe tools are enabled by default.

Destructive tools require both `enable_destructive=True` at server startup and
the authenticated API key scope `memory:destructive`.
