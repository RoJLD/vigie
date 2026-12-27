# Security

## Reporting a vulnerability

Please report it privately, through GitHub's private vulnerability reporting: the **Security** tab of this repository,
then **Report a vulnerability**. Do not open a public issue for it.

Say what you found, how to reproduce it and what it lets someone do. You will get an answer within seven days. A fix is
published with a note of what changed; you are credited unless you ask not to be.

## What matters here

Vigie reads code hosts and one machine, and writes nothing to them. What it must never do:

- send a host's token anywhere but to the host it was set for (tokens are read from environment variables, never
  written to a file, and are not sent along a redirect);
- keep or publish a reading: readings name repositories and where each is least protected. They stay in `data/`, out
  of git; the server sends them with `Cache-Control: no-store` and cut down (`src/readings.ts`);
- let a request choose what the server runs: the one command it may start, the departures collector, is fixed in
  `src/refresh.ts`, off unless `data/vigie.json` asks for it, and takes nothing from the page. `POST /api/departures/refresh` is
  the only route of this repository that does anything; it answers any program of this machine, and the most it causes is
  one start of that command per period;
- show as « in place » a protection it could not read: what was not read is said unknown.

A report on any of these is in scope, as is anything that makes the page run a script from a reading.

## Supported versions

The `main` branch.
