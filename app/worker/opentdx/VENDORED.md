# Vendored opentdx client

This directory is a vendored snapshot of the `opentdx` Python client (version 0.2.4)
from this repository's Git history, taken from the commit immediately before
`7c7dab4` ("chore: retire legacy Python client"). It is MIT licensed, like the
rest of the project. The original project is https://github.com/LisonEvf/opentdx.

TDXView uses only its `TdxClient.q_client()` A-share MAC TCP path from
`worker/live_service.py` for the optional live quote/watchlist/chart overlay.
No code under this directory starts a server; it is an outbound TCP client for
the TDX binary upstream protocol. The canonical Parquet warehouse and all
factor/backtest code remain independent of it.
