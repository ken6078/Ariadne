# Gadael Source Instrumentation Repair - 2026-05-25

## Problem

Gadael previously used V8 precise-coverage ranges converted to an Istanbul-shaped payload. The run `20260525_1622` reported `100.00%` line coverage, but its denominator contained only `49` statement entries and `21` branch outcomes. Files not executed during that run never entered the denominator.

## Change

- Added `docker/gadael_source_coverage_register.js`.
- Reused `istanbul@0.4.5`, already installed in the upstream Gadael image.
- Instrumented the Node production source roots before the app loads: `app.js`, `config.js`, `models.js`, `api/`, `modules/`, `rest/`, and `schema/`.
- Initialized zero-count records for the full server source universe.
- Implemented `/coverage/object`, `/coverage/reset`, and `/health`; reset mutates counts in place so loaded modules retain valid counter references.
- Updated compose and launcher metadata to label this as `server-source-only`.

## Verification

| Check | Result |
| --- | --- |
| Parse/source preload | `250 files / 8981 statements / 2762 branch outcomes`, `0` skipped |
| Real compose startup | Same fixed denominator returned by `/health` and `/coverage/object` |
| After HTTP interaction | Denominator unchanged at `250 / 8981 / 2762` |
| After reset plus read-only application route | Covered statements rose `0 -> 70`; denominator remained `250 / 8981 / 2762` |

## Interpretation

This repairs Gadael's denominator for server-side comparisons and prevents false perfect scores. It does not yet make the number directly comparable to a whole-application TEMAC result: Gadael also includes browser-side Angular source, and that client coverage is intentionally excluded until we add a collection channel or confirm that the benchmark uses the same server-only scope.

## Update - 2026-05-26

The `250 files / 8981 statements / 2762 branch outcomes` verification above was collected from `webinage/gadael:master-16`, whose bundled `package.json` reports version `0.0.9`. TEMAC documents its Gadael subject as version `0.1.4`; the launcher therefore now builds `agentoccam/gadael:0.1.4-coverage` from the checksum-verified npm `gadael@0.1.4` release.

An isolated smoke run of the new image reports a fixed server denominator of `262 files / 9305 statements / 2893 branch outcomes`, with `0` skipped files. The compose configuration also now supplies `CALLBACK_URL`, `APP_LANGUAGE=en`, `POSTPONE=true`, and a local MailHog SMTP sink. This repairs two concrete runtime blockers observed in the old run: invitation submission no longer fails on `url.parse(undefined)` or missing local SMTP.

The remaining comparability caveat remains unchanged: this collector measures Node server source only. The public `gadael@0.1.4` metadata describes a Node.js server with an AngularJS frontend, while TEMAC Table II labels the server LOC column as Java; a paper-equivalent claim requires confirmation of the authors' packaged image and metric scope.
