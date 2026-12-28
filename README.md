<div align="center">

<img src="coach_mike/static/logo.png" width="130" alt="Coach Mike, a coral monster with striped horns and a sweatband">

# Coach Mike

**Pick a goal, see what it takes, and follow your training towards it.**

A free, open-source training dashboard for cycling, running, swimming and triathlon. It runs on your own computer.

[Try it](#try-it) · [Discord](#coach-mike-on-discord) · [Run it on a server](#run-it-on-a-server) · [What's next](#whats-next) · [Tell me what I missed](https://github.com/SeppeBudenaers/coach-mike/issues/new/choose)

</div>

![The overview page: hours per sport, fitness, fatigue, form and goals](docs/images/overview.png)

> [!NOTE]
> This is an early version. The dashboard, goals and [Coach Mike on Discord](#coach-mike-on-discord) work today. The AI coach
> that plans your training is [still being built](#whats-next).

## I'd love your feedback

I build this around my own training, so there are things I miss because I don't use them or never thought of them.
Please [open an issue](https://github.com/SeppeBudenaers/coach-mike/issues/new/choose). One sentence is enough:

- 💡 **Something you missed:** a sport, a goal, a chart, the way you train
- 🔌 **Connect my app or device:** a watch, bike computer, trainer, scale or app you want it to work with
- 🐛 **Something's broken:** it crashes, or a number looks wrong

You need a free GitHub account for this. Want to change the code yourself? See [CONTRIBUTING.md](CONTRIBUTING.md).

## What it does

- **Goals:** pick one from the menus (Zwift, cycling, running, swimming, triathlon, health) and see what it takes, such as
  the watts a sub-60 Alpe du Zwift needs at your weight
- **Overview:** hours per sport, fitness, fatigue, form and acute to chronic workload ratio (ACWR)
- **Swim, Bike, Run:** volume, pace, power curves for any period, FTP history, rider profile, records, heart rate at the
  same power, time in zones, aerobic drift
- **Triathlon:** how your training compares with a sprint, Olympic, 70.3 or full distance
- **Activities:** every session in detail, with power, heart rate, cadence and altitude
- **Coach Mike on Discord:** a review after every session, a coach to talk to, and goals you set by texting them
- **Your own layout:** move, resize, add and remove widgets with **Edit layout**

| Goals | Bike |
| --- | --- |
| ![Goals with what each one takes and where you are now](docs/images/goals.png) | ![Bike page with a power curve](docs/images/bike.png) |

The screenshots show made-up demo data.

## Try it

You don't need an account or a key: it starts with a made-up year of training.

1. Install [Python 3.10 or newer](https://www.python.org/downloads/). On Windows, tick **Add python.exe to PATH**.
2. [Download Coach Mike](https://github.com/SeppeBudenaers/coach-mike/archive/refs/heads/main.zip) and unzip it.
3. Start it. The first start takes about a minute to set things up, then it opens in your browser.
   - **Windows:** double-click **Start Coach Mike.bat**. If Windows warns about an unknown app, choose **More info** >
     **Run anyway**.
   - **Mac:** double-click **start-coach-mike.command**. If macOS blocks it, allow it under **System Settings** >
     **Privacy & Security**.
   - **Linux:** run `./start-coach-mike.command` in a terminal.

Close the window it opened to stop Coach Mike.

### Use your own training

The demo data disappears as soon as you do one of these under **Settings**:

- **Connections:** paste your [Intervals.icu](https://intervals.icu) API key (on Intervals.icu: Settings > Developer
  Settings). Intervals.icu is free and connects to Garmin, Wahoo, Zwift and others.
- **Activity files:** import FIT files, a folder or an export zip from Garmin, Zwift or Intervals.icu.

Activities that reach Intervals.icu through Strava can't be read, because Strava doesn't allow it. Link your watch and
Zwift to Intervals.icu directly, or import the files.

### Your data stays with you

Coach Mike runs at `http://127.0.0.1:8765`, which only your own computer can open. Your activities (`data/`), profile
(`profiles/me.json`) and keys (`.env`) stay in the Coach Mike folder and Git ignores them. The dashboard only reads from
Intervals.icu. If you use Discord, the messages between you and Coach Mike go through Discord, and with the shared bot also through the
server that runs it, which doesn't keep them. If you pick Claude to write his answers, or switch
on the experimental coach, your training summary, goals and messages are sent to Claude.

## Coach Mike on Discord

- **A review after every session:** what stood out compared with your usual training, new bests, goals that moved and what it means
  for tomorrow. Press a button to say how it felt, or just reply to talk about it.
- **Goals by text:** send "sub 50 10K by June" and you get a card with the matching menu goal, what it takes and where you are now.
  Change it with the menus and press **Save goal**. Nothing is saved before that, and it shows up on your dashboard right away.
- **By himself:** a recap on Sunday evening, and a check-in after 5 days without training or when your load jumps. You can switch each
  one off.
- **Commands:** `/goal`, `/goals`, `/review`, `/week`, `/status` and `/forget`

To set it up, open **Settings > Connections**. There are two ways:

- **The shared Coach Mike bot:** press **Connect Discord**, add him to a server you're in and send him the code you see. Your training stays
  in your own Coach Mike. Your messages, reviews and answers go through the server of whoever hosts the bot, which passes them on and
  doesn't keep them. Send `/disconnect` to stop. This button only shows when a shared bot is set up (`COACH_MIKE_SHARED_BOT`).
- **A bot of your own:** follow the four steps there, in about five minutes. Nobody else's server is involved.

Either way he only talks in private messages, and only with the account that sent him your code.

He starts with fixed answers, without AI: reviews, goals, recaps and common questions. To really talk with him, pick Claude Code (your Claude subscription) or a Claude API key
under **Who writes his answers**. He answers while Coach Mike is running, so for a coach that's always there,
[run it on a server](#run-it-on-a-server).

## Run it on a server

You need a server with [Docker](https://docs.docker.com/engine/install/). The dashboard and the Discord coach run together in one container.

```sh
git clone https://github.com/SeppeBudenaers/coach-mike.git
cd coach-mike
mkdir coach-mike-data
docker compose up -d
```

Check two things in `docker-compose.yml` first: your time zone, and `user`, which should match what `id -u` and `id -g` say.

**Bring your data.** Everything personal lives in `coach-mike-data`. To move from your computer, stop Coach Mike there and copy the
`data` folder, `profiles/me.json` (keep it in a `profiles` folder) and `.env` into it, then run `docker compose restart`. Don't keep both
running with the same bot token of your own, or you'll get every answer twice.

**Open the dashboard.** There is no password, so only the server itself can open it. Two safe ways to reach it:

- With SSH: run `ssh -L 8765:127.0.0.1:8765 you@your-server` on your computer and open `http://localhost:8765`.
- With [Tailscale](https://tailscale.com): run `tailscale serve --bg 8765` on the server, put its address (like
  `my-server.my-tailnet.ts.net`) in `COACH_MIKE_ALLOWED_HOSTS` and run `docker compose up -d`. Then it opens on your phone too.

Discord needs neither: the bot connects out by itself, so no ports have to be open to the internet.

**Use your Claude subscription.** The ready-made image doesn't include Claude Code, so build it yourself with
`docker compose up -d --build`. Sign in once with `docker compose exec coach-mike claude`, then pick Claude Code under
**Settings > Connections**. The sign-in is kept in `coach-mike-data`.

**Import files:** put them in `coach-mike-data/import` and import the path `/coach/import`.
**Update:** `git pull`, then `docker compose pull` and `docker compose up -d` (or `docker compose up -d --build` if you build it yourself). **See what's happening:** `docker compose logs -f`.

## Host the shared bot

Only for whoever runs one Coach Mike bot for other people. It holds the bot token and passes messages between Discord and everyone's own Coach
Mike. It never gets their activities, goals or keys, and it doesn't save or log messages. All it keeps is which Discord account belongs to which
Coach Mike. You need a server with Docker, a domain name that points to it, and ports 80 and 443 open.

1. In the Discord Developer Portal, keep **Public Bot** on, so others can add him.
2. Copy `bot.env.example` to `bot.env` and fill in the token, your domain and how people can contact you.
3. Run `docker compose -f docker-compose.bot.yml --env-file bot.env up -d`. It gets its https certificate by itself.
4. Open `https://your-domain`. You should see the page that explains what happens with people's data. Read it: it's a promise you make to them.
5. Set `COACH_MIKE_SHARED_BOT=https://your-domain` in the `.env` of a Coach Mike to use it, or fill in `SHARED_BOT` in
   `coach_mike/settings.py` so everyone who installs your version gets the **Connect Discord** button.

Don't use the shared bot's token in a Coach Mike as well, or people get answers from both. Discord asks you to verify a bot before it can join
more than 100 servers.

## What's next

- [x] Training dashboard for swim, bike, run and triathlon
- [x] Goals that show what they take
- [x] Text your coach on Discord: session reviews, goals and check-ins
- [ ] AI coach in the app: plans your sessions towards your goals and adapts when life gets in the way
- [ ] More connections: [ask for yours](https://github.com/SeppeBudenaers/coach-mike/issues/new?template=2-connection.yml)

<details>
<summary><b>The experimental AI coach</b> (switched off by default)</summary>

An early version of the coach is in the code and tested, but the app doesn't show it. The command line (`coach-mike plan`)
works, and `"coaching": true` in `data/settings.json` brings back the background planner. Its settings are on
`http://127.0.0.1:8765/manage.html`. It can change your Intervals.icu calendar, so read this first.

### Coach engine

- **Rules:** free, no AI. Plans from your training time, goals and fitness with fixed rules.
- **Claude Code:** uses your Claude Pro or Max subscription at no extra cost. Install it once (Windows PowerShell:
  `irm https://claude.ai/install.ps1 | iex`, Mac: `curl -fsSL https://claude.ai/install.sh | bash`), run `claude`
  once to sign in, then restart Coach Mike.
- **Claude API key:** pay per use, about $3–5 a month. A Pro or Max subscription doesn't include API use.

### Let Coach Mike manage your calendar

Turn this on under **Settings → Coach** and Coach Mike runs your calendar while the app is running:

- it keeps the coming week planned and puts every session straight on your Intervals.icu calendar (no send button)
- it removes other planned workouts from tomorrow on, after saving a copy; notes, races and finished activities stay
- it re-plans a couple of minutes after you change your goals, training time or numbers
- every 15 minutes it looks for training that wasn't planned (a race, an extra ride). It drops the planned session
  the activity covered, or counts it as extra load, and updates the days from tomorrow on
- on the **Plan** page you can tell it what you don't like about the week ("Thursday is too hard"); it revises that week's plan and keeps the rest (feedback isn't carried over to later weeks)
- **Turn off and bring back my own workouts** removes Coach Mike's future sessions and restores everything it removed

Demo mode has its own separate state, so trying things in demo never touches your real calendar.

### How it keeps you safe

Claude proposes a plan; code decides whether it's acceptable (`coach_mike/rules.py`). A plan is rejected when it:

- puts training on a rest day or over the minutes you have that day, or over your weekly hours
- has more than 3 hard days, or two hard days in a row
- spends more than 20% of the time at threshold or above
- raises weekly training load more than 10% above your recent 4-week average
- uses a sport you didn't enable or a goal that doesn't exist

If the first plan breaks a rule, Claude gets the exact problems and one chance to fix them. If it still fails, nothing
is pushed. Weight goals are planned at 0.3-0.5 kg a week at most, and a target below a BMI of 18.5 gets a warning.

Coach Mike is not a doctor. For pain, illness or injury, see a professional.

### Cost

`status` is free. `plan` and `today` call Claude. With the default model (Claude Opus 5.5), expect roughly
$0.10-0.40 per weekly plan and about $0.05 per daily message, so about $3-5 a month with daily use. These are
estimates; the Claude Console shows your real usage. Change the models per task in your
profile (`models.plan`, `models.daily`), for example to `claude-sonnet-5-5` to lower that further.

The requests use Anthropic's server-side refusal fallback (`fallbacks: "default"`), which lets another model finish
the request if the first one declines it.

### Notes and limits

- Workout text for rides (`- 10m 60%`, `3x` repeats) follows the format Intervals.icu documents. The heart-rate
  (`% LTHR`) and pace (`% Pace`) suffixes for runs and swims follow the same pattern; check the first ones on your
  calendar after pushing.
- Training load per workout is an estimate (hours x intensity² x 100).
- Intervals.icu allows 5,000 API calls a day per key; Coach Mike uses a handful per command.

</details>

## For developers

```powershell
python -m venv .venv
.\.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
coach-mike serve                   # the app (add --demo to force demo data)
pytest
```

Profiles are JSON; [profiles/profile.schema.json](profiles/profile.schema.json), generated from
`coach_mike/config.py`, gives autocomplete in VS Code.

### The command line

```powershell
coach-mike import export.zip   # add FIT files (files, folders or zips) to your library
coach-mike sync               # fetch new activities from Intervals.icu
coach-mike status             # fitness, fatigue, last 7 days, goals, what's planned (free, no AI)
coach-mike plan               # plan next Monday to Sunday; shows it, sends nothing
coach-mike plan --push        # same, and puts the workouts on your Intervals.icu calendar
coach-mike plan --start 2027-01-06 --days 5
coach-mike push data\plan-2027-01-04.json   # push a saved plan without asking Claude again
coach-mike today              # today's message from Coach Mike
```

Pushing a plan first removes workouts Coach Mike created earlier in that window. Anything you added yourself, and
anything other apps created, is left alone.

### Testing a change

1. **Make a branch.** `main` is what everyone downloads, so nothing goes there untested.
2. **Test it on your computer:** `pytest`, and `python tests/whole_workflow.py` for the whole Discord workflow: connect, chat, set a goal,
   restart and disconnect. They use fake Intervals.icu and Claude clients and a small fake Discord, so they need no keys and cost nothing.
3. **Open a pull request.** GitHub then runs the tests on Windows, Mac and Linux, builds the Docker image and goes through the whole Discord
   workflow inside it.
4. **Merge when it's green.** GitHub tests once more and then publishes that same image.

Try changes to Discord on the real one too, before you merge.

## License

[MIT](LICENSE). Coach Mike isn't affiliated with Intervals.icu, Zwift, Strava, Garmin or Discord, and it isn't a doctor: for pain,
illness or injury, see a professional.
