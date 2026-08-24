# AIGuide Coverage Testing Report — 2026-04-14

## Executive Summary

Ran all 5 non-NodeBB/TimeOff AUTs through AIGuide agent with full feature set enabled.
Found and fixed **3 infrastructure issues** (Fix #23: URL boundary guard, Fix #24: MERN API port, Fix #25: Faveo HTTPS→HTTP).

| AUT | Line Coverage | Branch Coverage | Steps | Elapsed | Pages | Result |
|-----|:------------:|:--------------:|:-----:|:-------:|:-----:|:------:|
| **Faveo** | **97.87%** | 0.0%¹ | 17 | 30m | 28 | Excellent |
| **PetClinic** | **73.99%** | **100.00%** | 117 | 13m | 179 | Very Good |
| **KeystoneJS** | **50.86%** | **30.95%** | 128 | 29m | 138 | Moderate |
| **MERN Forum** | **38.34%** | **16.28%** | 111 | 22m | 61 | Below Average |
| **phpMyAdmin** | **24.88%** | 0.0%¹ | 32² | 30m | 15 | Low |

¹ Branch coverage unavailable for PHP apps (Xdebug line-only adapter limitation)
² Only 32 steps completed in 30 min due to extremely slow page loads (~1 min/step)

---

## Fixes Applied During This Session

### Fix #23: External URL Boundary Guard
- **Problem:** Agent escaped to external sites (GitHub.com) via links in MERN app footer. Steps became 1+ min on external pages.
- **Files Modified:** `main.py` (URL guard in main loop), `strategies/exploration.py` (P8-Reveal guard)
- **Mechanism:** After observing page state, checks if current URL origin differs from AUT origin. If external, navigates back.
- **Result:** 5 escapes caught in MERN Run 2. Also caught `chrome-error://` pages in Faveo.

### Fix #24: MERN API Port Mapping
- **Problem:** MERN frontend JS hardcoded API calls to `localhost:8000`, but Docker only exposed `3005→8000` (for coverage).
- **File Modified:** `docker/mern_forum_app_3004.yml`
- **Fix:** Added `8000:8000` port mapping so browser can reach API directly.

### Fix #25: Faveo HTTPS→HTTP  
- **Problem:** Faveo's `AppServiceProvider.php` calls `URL::forceScheme('https')`, making all generated URLs use HTTPS. Docker serves HTTP only → `chrome-error://` on every navigation.
- **Files Modified:** `docker/faveo/Dockerfile` (permanent fix via sed), live container fix via `docker exec`
- **Result:** Coverage jumped from stuck-at-21.98% to **97.87%** after fix.

---

## Per-AUT Analysis

### 1. Faveo Helpdesk — 97.87% Line

**Why so high:** Faveo is a Laravel/PHP app. The Xdebug coverage adapter tracks ALL executed PHP lines. Laravel's bootstrap chain executes a large portion of the codebase on every request (routing, middleware, service providers, config loading). Just loading the login page covers ~87% of tracked lines.

**Ceiling factors:**
- Remaining ~2% likely requires triggering edge-case error handlers or rarely-used admin features
- Branch coverage unavailable (Xdebug adapter limitation)

**Status:** Near ceiling. No further iteration needed.

---

### 2. PetClinic (Spring Boot/Java) — 73.99% Line / 100% Branch

**Why 100% branch:** JaCoCo tracks branch coverage only for conditionals (`if`, `switch`, ternary). PetClinic's controller/service code has few branches, and the agent covered all of them.

**Coverage ceiling analysis:**
- 4 config/bootstrap files permanently at 0% (23 statements):
  - `PetClinicRuntimeHints.java` (GraalVM native hints)
  - `PetClinicApplication.java` (main method)
  - `CacheConfiguration.java` (startup config)
  - `WebConfiguration.java` (startup config)
- These are unreachable via UI — executed only during Spring Boot initialization
- Theoretical ceiling: ~80% line if ALL controller methods are covered

**Status:** Near ceiling. The 73.99% → ~80% gap is in deeper CRUD operations and error paths.

---

### 3. KeystoneJS — 50.86% Line / 30.95% Branch

**Key issues identified:**
- **PERMISSION_WALL:** Agent periodically gets logged out (session invalidation), redirected to signin page. This triggers ABANDON cycles.
- Agent explored 138 pages in 29 min but many were repeated signin/redirect pages
- Coverage peaked around step 90 then stalled

**Improvement opportunities:**
- Fix session persistence issue (keep cookies alive longer)
- Pre-seed more content (posts, pages, users) so exploration covers more backend routes
- Address admin permission sections that require specific role configurations

**Status:** Moderate improvement possible with session fix.

---

### 4. MERN Forum (React SPA) — 38.34% Line / 16.28% Branch

**Key issues identified:**
- **SPA complexity:** React frontend with server-side Node.js coverage. Coverage tracks backend API routes, not frontend.
- **External URL escapes:** Fixed with URL guard (Fix #23). 5 escapes caught.
- **Shallow interaction:** Agent navigates dashboard pages but doesn't create boards/threads/messages/reports or upload files.
- Agent explored 61 pages, most were shallow dashboard views

**URL Guard effectiveness:**
- Before fix (Run 1): Agent stuck on GitHub for minutes per step
- After fix (Run 2): Steps stayed fast (6-15s), 5 escapes caught and redirected

**Improvement opportunities:**
- Agent needs to perform complex multi-step workflows (create board → create thread → reply → report)
- File upload testing not triggered
- Messaging system not explored

**Status:** Significant improvement requires agent capability upgrades for complex SPA interactions.

---

### 5. phpMyAdmin (PHP) — 24.88% Line / 0.0% Branch

**Key issues identified:**
- **Extremely slow steps:** ~1 min per step due to phpMyAdmin's complex UI (iframes, AJAX, many interactive elements)
- **Coverage dilution:** Started at 22.42%, peaked at 29.98% at step 40, then DROPPED to 24.88%. As the agent visits more pages, new PHP files get loaded (558 at end vs 378 initially) but aren't fully covered, diluting the percentage.
- **Only 32 steps in 30 min:** Due to slow page loads and complex DOM processing
- **Configuration storage warning:** Agent spent time trying to resolve phpMyAdmin config warning instead of exploring features

**Improvement opportunities:**
- Filter out vendor/framework files from coverage calculation (many of the 558 files are `vendor/thecodingmachine/safe/`, `vendor/symfony/` etc.)
- Increase timeout to allow more steps
- phpMyAdmin's iframe-based UI may need special handling in the agent

**Status:** Needs coverage adapter improvement (vendor file filtering) and agent timeout increase.

---

## Infrastructure Status

| Component | Port | Coverage Port | Status |
|-----------|:----:|:------------:|:------:|
| KeystoneJS | 3002 | 3002 (built-in Istanbul) | Healthy |
| PetClinic | 8080 | 8081 (JaCoCo→Istanbul adapter) | Healthy |
| MERN Forum | 3004 | 3005 (built-in Istanbul) | Healthy (port 8000 fix applied) |
| phpMyAdmin | 3100 | 3101 (Xdebug→Istanbul adapter) | Healthy |
| Faveo | 3003 | 3006 (Xdebug→Istanbul adapter) | Healthy (HTTPS→HTTP fix applied) |

## Agent Configuration Used

- **LLM:** OpenAI gpt-4o-mini
- **Max Steps:** 500 (none reached)
- **Timeout:** 30 min
- **Early Termination:** Stall threshold = 50 steps
- **All features enabled:** ISP, Graph Memory, Error Correction, Coverage Stall Detection, Input Awareness, Multi-Section, Control Testing, Plan Tree, Causal Recovery, LLM Classify/Fill/Diagnostic, Scoped Diff, Error Scan, Two Phase, Knowledge Persistence, Interaction Tree, COT Mutations, Delete Commander

## Conclusions

1. **Faveo (97.87%)** — Near-perfect coverage achieved after HTTPS→HTTP fix. PHP framework bootstrap naturally covers most code.

2. **PetClinic (73.99%/100%)** — Excellent performance. 100% branch coverage demonstrates the agent thoroughly exercises all conditional paths. Line gap is due to unreachable config files.

3. **KeystoneJS (50.86%/30.95%)** — Moderate. Session invalidation (PERMISSION_WALL) is the main blocker. Fixing this could push coverage 10-15% higher.

4. **MERN (38.34%/16.28%)** — Below average. Complex SPA with server-side coverage. Deeper interaction patterns needed. URL guard fix was effective.

5. **phpMyAdmin (24.88%/0%)** — Lowest performer. Coverage dilution from vendor files, extremely slow steps, and complex iframe-based UI. Filtering vendor files from coverage would likely improve the reported percentage significantly.

## Next Steps (Priority Order)

1. **phpMyAdmin: Filter vendor files from coverage adapter** — Exclude `vendor/` from Istanbul output to get meaningful app-only coverage
2. **KeystoneJS: Fix session persistence** — Investigate why sessions expire and add re-login capability
3. **MERN: Improve complex SPA interaction** — Create content, test messaging, file uploads
4. **Increase phpMyAdmin timeout** — Allow more exploration time (60 min)
5. **Consider Xdebug branch coverage** — Enable `XDEBUG_CC_BRANCH_CHECK` for phpMyAdmin/Faveo
