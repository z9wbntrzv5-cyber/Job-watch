# NERC control-room job watch

Checks the career sites of about 75 grid employers every 4 hours: ISOs/RTOs, reliability coordinators, transmission companies and utilities. It also sweeps three wide-net sources that cover many more employers: USAJobs (BPA, WAPA), GovernmentJobs.com (city utilities and PUDs) and the Get Into Energy job feed (hundreds of utilities and co-ops). Sites that turn away automated requests (Workday, UKG) are read with a headless browser inside GitHub Actions. It keeps system operator, transmission/distribution operator, dispatcher, balancing, reliability coordinator and control-room roles. Each job gets tagged with the nearest ski area and an estimated drive time.

New postings reach you three ways, all free:
- **Email** digest (ski-friendly jobs listed first)
- **Phone push** through the free **ntfy** app
- **Dashboard** web page with filters: ski-friendly only, max drive time, new this week, search

Everything runs on **GitHub Actions**, which is free for public repositories. Nothing runs on your computer.

---

## Setup (about 20 minutes, once)

### 1. Create the repository
1. Sign in at github.com (a free account is fine) and click **New repository**.
2. Name it, for example `job-watch`. Choose **Public**: GitHub Pages (the dashboard) is free only for public repos. See *Privacy* below.
3. Click **uploading an existing file**. Drag in **everything inside** this folder, including the hidden `.github` folder.
   - On a Mac, Finder hides `.github`. Press **Cmd + Shift + .** to show it before dragging.
   - If `.github` didn't upload: click **Add file → Create new file**, type `.github/workflows/watch.yml` as the name, paste in the contents of that file, and commit.
4. Click **Commit changes**.

### 2. Let the workflow save its results
**Settings → Actions → General → Workflow permissions →** select **Read and write permissions** → **Save**.

### 3. Add your alert settings (GitHub Secrets)
**Settings → Secrets and variables → Actions → New repository secret.** Add each one:

| Secret | What to put in it |
|---|---|
| `EMAIL_TO` | The address that should receive alerts (several addresses: separate with commas) |
| `SMTP_USER` | A Gmail address to send from (yours is fine) |
| `SMTP_PASS` | A Gmail **app password**, not your normal password. Turn on 2-Step Verification, then create one at https://myaccount.google.com/apppasswords |
| `NTFY_TOPIC` | A long, hard-to-guess name such as `gridjobs-7f3k9q2x`. Anyone who knows the name can read the alerts, so make it random. |

For phone push: install the **ntfy** app (iPhone or Android), tap **+**, and subscribe to that same topic name.

Optional: federal jobs (BPA, WAPA and the other power marketing administrations) need a free USAJobs key from https://developer.usajobs.gov/APIRequest/Index. Add it as `USAJOBS_API_KEY`, and the email you registered with as `USAJOBS_EMAIL`. Without the key, that one sweep is skipped.

Not using Gmail? Also set `SMTP_HOST` and `SMTP_PORT` (465 for SSL, 587 for STARTTLS).

### 4. Turn on the dashboard
**Settings → Pages → Build and deployment → Source: Deploy from a branch → Branch: `main`, folder `/docs` → Save.**
After the first run, the dashboard appears at `https://YOUR-USERNAME.github.io/job-watch/`.

### 5. Start it
**Actions** tab → enable workflows if asked → **Job watch** → **Run workflow** → **Run workflow**.

The first run takes about 10–25 minutes because it also detects the job system each employer uses. On the first run you get **one** summary email and push listing what's open now. After that you only hear about new postings.

---

## After the first run: check *Source health*

Open the dashboard's **Source health** tab (or the bottom of `JOBS.md`).
- **ok**: the board was read. "Matched 0" is normal when an employer has no control-room openings.
- **error**: the board moved or refused the request. Fix it as described below, or delete the entry.
- **not found**: auto-detect couldn't find this employer's job system. Their jobs may still come through the Get Into Energy or GovernmentJobs sweeps. Add the board by hand if you care about that employer.
- **skipped**: a secret is missing (for example the USAJobs key).

Fixing an entry: open the employer's "View jobs" page in your browser and copy the address it lands on. Then edit `config/employers.yml` on GitHub (pencil icon):

| The job page address looks like | Use |
|---|---|
| `https://NAME.wd5.myworkdayjobs.com/en-US/SITE/...` | `type: workday`, `host: NAME.wd5.myworkdayjobs.com`, `site: SITE` |
| `https://jobs.company.com/job/City-Title-ST-12345/123456/` | `type: successfactors`, `base: https://jobs.company.com` |
| `https://careers.company.com/city-st/title/ABC123.../job` | `type: radancy`, `base: https://careers.company.com` |
| `https://xxxx.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/...` | `type: oracle`, `host: xxxx.fa.us2.oraclecloud.com`, `site: CX_1` |
| `https://recruiting.ultipro.com/TENANT/JobBoard/BOARD-ID/...` | `type: ultipro`, `tenant: TENANT`, `board: BOARD-ID` |
| `https://careers-name.icims.com/jobs/...` | `type: icims`, `host: careers-name.icims.com` |
| `https://jobs.smartrecruiters.com/COMPANY/...` | `type: smartrecruiters`, `company: COMPANY` |
| `https://job-boards.greenhouse.io/BOARD/...` | `type: greenhouse`, `board: BOARD` |
| `https://www.governmentjobs.com/careers/AGENCY` | `type: governmentjobs`, `agency: AGENCY` |
| anything else | `type: generic`, `url: <the listings page>` |

To test one board without waiting: **Actions → Job watch → Run workflow**, set mode to `test` and name to part of the employer's name, for example `Idaho`. Then read the log.

## Adding an employer
Append to `config/employers.yml`:
```yaml
  - name: Holy Cross Energy
    type: auto
    domain: holycross.com
```
`auto` works for most sites. Add `grid_only: true` for ISOs, RCs and transmission-only companies: there, any job titled "Operator" or "Dispatcher" counts.

## Changing what counts
All of this lives in `config/settings.yml`:
- **Ski range:** `ski.max_drive_hours` (default 3). The dashboard slider changes the view without editing anything.
- **Only ski-friendly alerts:** set `alerts.push.only_ski_friendly: true` and/or `alerts.email.only_ski_friendly: true`.
- **Titles:** `roles.strong` (always kept), `roles.exclude` (always dropped). To drop power-plant control-room jobs, set `include_power_plant_control_rooms: false`.
- **How often:** edit the `cron` line in `.github/workflows/watch.yml`. For example `17 */2 * * *` checks every 2 hours.

## How pay is found
Pay is usually only inside the job description. The first time a matching job is seen, the watcher opens its posting once and looks for:
- the pay range published by the board itself (Greenhouse, USAJobs, or the posting's structured job data), or
- pay wording in the description, such as "$45.52/hr", "Salary: $71,100 to $156,250" or "Hourly range $65.61 - $66.61".

Hourly, biweekly and monthly pay is converted to a yearly figure (2,080 hours a year) so jobs can be compared. Use the dashboard's **Min pay** filter or sort by **Highest pay**.

Blank pay means the posting didn't list one. Postings without pay are checked again after a week. Sign-on bonuses, relocation amounts and benefit costs are ignored.

## NERC certification tag
The watcher reads each posting and tags what it says about NERC System Operator certification:

| Tag | Meaning |
|---|---|
| **Trainee role** | Title says trainee, apprentice, associate or development program |
| **Get NERC cert within N mo** / **after hire** | You can apply without certification and get it on the job |
| **NERC cert preferred** | Nice to have, not required |
| **NERC cert required (RC/BT/BI/TO)** | You must already hold it; the credential is shown when the posting names it |
| *(blank)* | The posting doesn't mention NERC certification |

Credentials: RC = Reliability Coordinator, BT = Balancing, Interchange & Transmission, BI = Balancing & Interchange, TO = Transmission Operator.

On the dashboard, use **NERC cert → No cert needed to apply** to see trainee, get-certified-after-hire and preferred jobs together. Postings are worded in many ways, so treat the tag as a strong hint and read the posting before applying.

## Mountain sizes
Every ski area in `data/ski_areas.csv` has a size:
- **S (Small):** local hills
- **M (Medium):** regional mountains, e.g. Bolton Valley, Loon, Monarch, Boyne
- **L (Large):** big mountains, e.g. Stowe, Killington, Taos, Bridger Bowl, Mt. Baker
- **XL:** major destination resorts with roughly 2,000+ acres, e.g. Vail, Park City, Big Sky, Jackson Hole, Mammoth, Palisades Tahoe

Each job shows the drive to the nearest mountain of each size. Hover the ski badge to see all four.

On the dashboard, **Mountain size** switches between them (Medium+ means medium or bigger). For alerts and the "ski-friendly" tag, set `ski.min_size` in `config/settings.yml`.

The tiers are national, so the East tops out at Large; there are no XL resorts east of the Rockies. Edit any size in the CSV that you disagree with.

## How the ski check works
The ski list has 287 US ski areas, from big resorts to local hills (`data/ski_areas.csv`; add any that are missing). Each job's city is converted to coordinates using the free Open-Meteo geocoder, with OpenStreetMap as backup, and cached in `data/geocache.json`. Drive time is estimated as straight-line miles × 1.3 ÷ 55 mph. That's good enough to tell "45 minutes" from "6 hours", but mountain passes in winter can be slower. Hover a ski badge on the dashboard to see every ski area in range.

## Files it writes
- `docs/index.html`: the dashboard
- `JOBS.md`: the same list, readable right on GitHub (works even in a private repo)
- `data/jobs.csv`: every job seen, to open in a spreadsheet
- `data/jobs.json`, `data/health.json`, `data/resolved_sources.json`, `data/geocache.json`: its memory between runs

## Privacy
With a public repo, anyone with the link can see the job list and dashboard. They contain only public job postings and no personal information. Your email password, ntfy topic and API key are stored as GitHub Secrets and are never visible. If you'd rather keep it private, make the repo **Private**. Email, push and `JOBS.md` all still work, but the Pages dashboard needs a paid GitHub plan, and private repos get 2,000 free Actions minutes a month (enough for checks every 4 hours).

## Limits
- Employer sites change. When one breaks, it shows up as **error** in Source health and the rest keep working.
- LinkedIn and Indeed are not scraped; their terms forbid it. This covers the direct employer boards they copy from.
- The NRECA co-op board (careers.electric.coop) isn't included because it shows an "I'm not a robot" check to every visitor. Check it by hand now and then.
- GitHub may start scheduled runs a few minutes late. GitHub disables schedules after 60 days with no repo activity, but this workflow commits after every run, so that doesn't happen.

## Running it on your own computer (optional)
```
pip install -r requirements.txt
python -m playwright install chromium
python -m jobwatch run --dry-run      # full check, no alerts
python -m jobwatch test "ERCOT"       # one board
python -m pytest                      # offline tests
```
