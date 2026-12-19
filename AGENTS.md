# Repository instructions

This is an offline synthetic engineering proof. Keep sibling repositories read-only.
Use explicit tenant, athlete, session, source, revision, device and protocol identities.
Never infer athlete identity from names, turn missing values into zero, or combine
incompatible device/protocol data. Preserve delivery audit and revision history.
Keep SQLite writes atomic with BEGIN IMMEDIATE and per-operation connections.
Run make check and make demo after changing behavior. No credentials, real athlete
records, external provider calls, medical claims or publication are in scope.
