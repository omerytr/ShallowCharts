# ShallowCharts

<img src="frontend/public/shallow-mark.svg" width="56" align="right" alt="ShallowCharts">


Free order flow charts for Binance USDT-M futures (BTCUSDT, ETHUSDT and SOLUSDT): footprint candles, big trades,
volume / delta / CVD, VWAP, volume profiles, moving averages, drawing tools, a bar-by-bar replay, live charts, an
order book ladder (DOM) and a liquidity heatmap (beta). It runs on your own computer and shows in your web browser.
No account, no subscription, nothing to install system-wide.

The **Help** link at the bottom of the app opens this guide.

Free to use, change and share (MIT licence, see [Licence](#licence)).

ShallowCharts is free.

## What you need

- A Windows 10 or 11 computer with an internet connection and a web browser (Edge, Chrome or Firefox).
- About 400 MB free disk space to start, plus roughly 5-12 MB for every day of BTC data you look at.
- Access to Binance from your country (see [Limits](#limits)).

You do not need Python, Node.js or any programming knowledge. You never have to type anything in a terminal.

## Start it

1. Download the app as a zip, then unzip it into a folder of your own, for example `Documents\ShallowCharts`. Do not run it from inside the zip.
2. Open that folder and double-click **`Start.bat`**.
   - Windows may warn you the first time, because the file came from the internet and is not signed: on a blue
     "Windows protected your PC" box click **More info**, then **Run anyway**; on a "Security Warning" box click **Run**.
3. A black window opens. The first start takes a minute or two: it downloads a private copy of Python into this
   folder (the `.tools` and `.venv` folders, about 300 MB). Later starts take a few seconds.
4. Your browser opens at **http://localhost:8765** with the app. (If it does not, open that address yourself. If
   another program already uses that address, the app takes the next free one, 8766 and so on, and the black window
   shows which.)
5. Keep the black window open while you use the app. To stop the app, close the black window.

If something goes wrong, the black window says what failed in plain words and waits for a key. The usual cause is
no internet connection during the first start: connect and double-click `Start.bat` again. If it keeps failing,
delete the `.venv` and `.tools` folders next to `Start.bat` and try again.

To remove the app, close the black window and delete the folder. Nothing else was changed on your computer.

## From source (developers)

The app is shipped with the built frontend in `web/`, so `Start.bat` never needs Node. To change the frontend:

```
cd frontend
npm install
npm run build      # writes the whole app into ../web
npm run typecheck
npm test           # engine tests: needs the server running and a few prepared days
```

The server on its own: `.venv\Scripts\python.exe -m server --no-browser`.

## First steps

1. Pick a symbol (BTCUSDT), a day, for example **10 Oct 2025** in both From and To (the buttons open a calendar), and press **Load**.
   The first time a day is downloaded from Binance's free archive (a few seconds to a minute); after that it is instant.
2. Scroll on the chart to zoom, drag to move through time, and click the timeframe buttons (5s to 1d).
3. The app starts with the candles only. Switch on what you want: **Volume**, **Delta** and **CVD** panes,
   **Footprint** (what traded at every price inside each candle), **Big trades**, **VWAP**, **Profiles**, **MA**.
4. In the **History | Replay | Live** switch, press **Replay**, click a candle, and press **Play** to watch the day
   happen again. **History** takes you back.
5. Press **Live** to follow the market right now, then **DOM** for the order book (DOM and Heatmap only appear in live).

Everything you set is in the address bar of the browser, so a bookmark brings back exactly the same view, with the
same features switched on.

## Features

- **History**: any day since the symbol was listed (up to 31 days at once), downloaded once from Binance's free
  archive and kept on your disk. Timeframes from 5 seconds to 1 day.
- **Volume, Delta and CVD** panes under the chart: buy and sell volume, buy minus sell per candle, and the running
  total of that (cumulative volume delta) drawn as candles.
- **Footprint**: every candle split into price rows showing what was sold and bought at market at each price, with
  imbalances and the busiest price (point of control) marked.
- **Big trades**: big aggressive orders as bubbles (green = buyers, red = sellers, bigger = larger order). Hover one
  for its details.
- **VWAP**: the volume-weighted average price per day or over a rolling window, with up to three bands.
- **Profiles**: volume at each price per day, for the visible part of the chart, or for a range you draw, with value
  area and point of control; untested points of control can be extended until price returns.
- **Moving averages**: up to 4, simple or exponential, any period and colour (EMA 20 and EMA 50 to begin with).
- **Drawing tools**: trend line, horizontal line, horizontal ray, rectangle and text note, each with its own style
  (colour, thickness, solid / dashed / dotted, fill, font size), snapping to the candles. Saved per symbol.
- **Replay**: pick a moment and watch the market play back as it happened, at 1x to 300x, with nothing from the
  future on the chart. Works for today too.
- **Live**: the chart moves with every trade, on every timeframe, and fills in the earlier part of today by itself.
- **DOM** (order book ladder, live only): resting bids and asks per price next to the chart, with recent buying and
  selling and today's volume per price.
- **Heatmap (beta)** (live only, off until you switch it on): the resting orders of the order book over time, behind
  the candles. Brighter = more size waiting at that price.
- **Text size**: Small to Extra large for everything at once.
- **Saved views**: the address bar always holds what you are looking at; bookmark it to come back to the same view.

The [feature guide](#feature-guide) further down explains each one in detail.

## Limits

- **Binance USDT-M futures only**, and only BTCUSDT, ETHUSDT and SOLUSDT. No spot, no other exchanges.
- **Binance is blocked in some countries** (for example the USA). If Binance does not
  answer from where you are, the app says so. Days already downloaded keep working; a VPN is your own decision
  and responsibility.
- **History and replay move in one-second steps.** The free daily archive is stored per second, so a replay
  shows each second at once. Live mode moves with every single trade.
- **No order book history.** Binance does not give out past order books for free, so the DOM ladder and the
  liquidity heatmap work in live mode only.
- **The heatmap only covers the live session**: from the moment you pressed Live (or switched symbol) until now.
  Closing the browser tab, restarting the app or changing symbol starts it empty again.
- New days appear in Binance's archive the next morning (usually 07:00-08:30 UTC). Until then live mode fetches
  that time trade by trade, which takes a while for a busy day (the live bar shows the progress).
- All times are UTC.
- The app is for looking at the market. It cannot place orders and it never asks for a Binance account or keys.

## Where your data goes

Everything stays in the app's folder on your computer. Nothing is sent anywhere except the requests for market
data to Binance (data.binance.vision for the archive, fapi / fstream.binance.com for live).

| Folder | What it is |
|---|---|
| `data/days/` | The downloaded days, converted (about 4-12 MB per BTC day). Safe to delete: they are downloaded again when needed. |
| `data/live/` | Trades fetched live for days the archive does not have yet. Deleted by itself once the archive is in. |
| `data/drawings/` | Your drawings, one file per symbol. Keep this one. |
| `data/client_errors.log` | Technical details if something failed in the page (helps fixing it). Safe to delete. |
| `.venv/`, `.tools/` | The private copy of Python made by the first start. Deleted = set up again at the next start. |
| `web/` | The app the browser loads (ready made). |
| `server/` | The part that downloads and prepares the data. |

To free disk space, close the app and delete folders inside `data/days`, or the whole `data` folder except
`data/drawings`.

## Feature guide

- Pick a symbol and a date range (UTC days, up to 31), then press **Load**. Each day is downloaded once
  from Binance's free archive (data.binance.vision) and kept in the `data` folder, so the next load is instant.
- Switch timeframes with the buttons (5s to 1d). The visible time window is kept.
- Panes under the chart: **Volume** (buy volume green, sell volume red, stacked), **Delta** (buy minus sell
  per candle) and **CVD** (cumulative volume delta, drawn as candles with the real intrabar high/low).
  Click the pane buttons to show or hide them; drag the line between panes to resize.
  **CVD** can run from the start of the loaded range or reset at 00:00 UTC every day (the small ▾ next to **CVD**).
- **Footprint** (button in the toolbar) turns every candle into bid x ask volume per price row:
  - left number = volume sold at market (hitting the bid), right number = volume bought at market (lifting the ask),
  - bold coloured numbers with a bar on the cell edge = imbalance: one side is at least the chosen
    percentage (300% by default) of the other side, diagonally (ask vs the bid one row lower, bid vs the ask one row higher),
  - amber box = point of control (the row with the most volume in that candle),
  - zoomed out it becomes bid/ask bars per row, and plain candles when candles are very narrow,
  - **Row** sets the price height of each row; **Auto** picks a size that fits the zoom level.
- **Big trades** (the small arrow next to the button opens the settings) shows big aggressive orders as bubbles:
  - an order = all fills on one side in the same millisecond, drawn at its average price and exact time,
  - green = aggressive buyer, red = aggressive seller; bigger and more opaque = bigger order,
  - filled circle = filled in one print at one price; hollow circle = built from several fills (it swept price levels),
  - Automatic filter: Low / Medium / Strong = the biggest 0.05% / 0.01% / 0.005% of each UTC day's orders (in a replay: of the day so far),
  - Manual filter: a minimum and optional maximum size (orders under the stored minimum are not kept),
  - hover a bubble to see its size, price range, number of fills and time to the millisecond.
- **VWAP**: Session (resets 00:00 UTC) or Rolling (last N minutes / hours / days), with switchable
  ±1σ, ±2σ, ±3σ bands (volume-weighted standard deviation). Computed exactly from every traded price.
- **Profiles** (▾ opens the settings, ✎ draws a custom one):
  - types: Volume, Bid/Ask (sell then buy volume in one bar), Delta, and Delta+Vol (volume to the right and delta
    to the left of one shared spine, green = more buying, red = more selling, delta on its own scale),
  - periods: each UTC day, the visible range (right edge, follows scrolling), and custom profiles:
    press ✎ and drag across the chart (Esc cancels),
  - bright blue = value area (70% by default), dark blue = outside, amber = POC, dotted lines = VAH / VAL,
  - "Extend untested POCs" (off by default): a POC line runs on until price trades there again; untested ones reach
    the right edge with an "nPOC" label. "Again" means up to now, today included: in history the app checks Binance's
    candles after the loaded range too, so history and live agree,
  - Row size Auto: bars are always about 2 pixels high, at any zoom. POC / VAH / VAL of days and custom profiles
    use a fixed price resolution and do not move when you zoom. With a fixed row size, both use that size.
- **MA** (moving averages; ▾ opens the settings): up to 4 at once, each simple (SMA) or exponential (EMA), with
  its own period and colour, on the close of the candles of the timeframe you are on. EMA 20 and EMA 50 are set up
  to begin with (press **MA** to show them). They work in history, replay (only from what has happened so far) and live, and their values are in the
  legend. They do not take part in auto scale, so a slow average far from the price never squashes the candles.
- **Drawing tools** (the pencil at the top left of the chart opens them; it folds them away again): trend line, horizontal line, horizontal ray
  (runs to the right), rectangle and text note.
  - pick a tool and click on the chart: lines and rectangles take two clicks (or one drag), the others one click.
    For a note, type the text and press Enter. After placing, the pointer is back,
  - click a drawing to select it, drag it to move it, drag an end or corner to reshape it, **Delete** removes it,
    double-click a note to change its text, Esc lets go,
  - a selected drawing shows a small style bar at the top left of the chart:
    lines (trend line, horizontal line, ray): colour, thickness 1 to 4 px, solid, dashed or dotted;
    rectangles: border colour, thickness, solid, dashed, dotted or no border, fill colour and fill opacity
    (lines and borders are always fully opaque);
    notes: colour, font size and bold. A new drawing starts with the style you last used for that tool
    (remembered in this browser); each drawing keeps its own style,
  - the magnet (on by default) puts a point in the middle of the candle under the mouse, where its wick is, and on
    that candle's open, high, low or close when you are within a few pixels of it. It works the same on every
    timeframe and with the footprint on (where it is the middle of the candle's column). Click it to turn snapping off,
  - line thickness is in screen pixels; notes, price tags and handles grow with the **Text** size,
  - the bin clears all drawings of the symbol; **Undo** brings them back for 10 seconds,
  - drawings belong to the symbol and sit at a price and a time, so they stay in place on every timeframe, in
    history, replay and live. They are saved in `data/drawings`, with their styles, and are still there after a
    restart.
- **Replay** plays a day back as it happened:
  - press **Replay** in the **History | Replay | Live** switch and click a candle (it starts at its open; Esc
    cancels), or type a date and time (UTC, for example `10 Oct 2025 21:00:00`) and press **Start here**. Nothing on the chart changes until you pick a start; **Exit replay** brings back exactly what you
    had before: the same range, timeframe and view, or live mode if you came from live,
  - Play / Pause (Space), one candle forward (Right arrow), reset, 1x to 300x, changeable while it plays,
  - everything builds up second by second: candles, footprint, big trades, volume, delta, CVD, VWAP, profiles,
  - nothing on the chart uses data from after the replay moment,
  - the start point, speed and starting view are in the URL: the same link plays the same replay again,
  - today works too (for example this morning's session): it uses the trades live mode saved and first fetches
    whatever is missing from Binance (progress bar, Cancel). When the replay reaches the present it keeps up with it,
    and **Go live** switches straight to live mode.
- **Live** connects to Binance and moves with every trade (not in one-second steps): candles, footprint, big trades,
  volume, delta, CVD, VWAP and profiles, on every timeframe. It uses the same calculations as the replay.
  - the bar under the toolbar: green dot = connected (amber = reconnecting, red = not connected), the real delay
    to Binance, Binance's clock, and a countdown to the candle close next to the last price on the price axis,
  - the chart follows the newest candle. Scroll away and it stays where you are; **Latest** jumps back,
  - **Days back** = how many finished days before today to show. Finished days come from the archive as usual;
    only the time since the newest archive comes from Binance trade by trade,
  - pressing Live shows the chart within seconds: new trades in full detail, the rest of today from Binance's
    1-minute candles (exact candles, volume, delta, CVD and VWAP; only the CVD wicks inside a minute are unknown). Footprints, big trades and profiles of that
    time are then filled in the background, newest first. The live bar shows one short line (bar, hours done of
    how many, speed); hover over it or click it for a panel with the hour being fetched, time left, when the last
    hour's footprints are ready, and Binance's request count, updated every second. **Fill last** sets how far back
    (4 hours by default, or the whole gap). Once nothing is missing, the menu and progress bar make way for a check mark
    (hover it for what it means). Until then that time is striped on the chart (the live bar shows the key) and the note in the stripes says what is incomplete,
  - filling stays within 90% of what Binance allows per minute, counted the way Binance counts it (it reports the
    weight used with every answer, other programs on your connection included, so they slow the filling down). The
    last 5% stays free for what the chart is waiting for (another symbol, the clock, 1-minute candles), so switching
    never waits behind the filling.
    If Binance ever answers "too many requests", all requests stop for as long as it asks. If Binance fails for a
    while, what already arrived is kept and filling carries on. Everything filled is saved in `data/live`,
    so a restart only fetches what is missing. Binance hands out single trades for the last 2 days only,
  - if the connection drops it says so, reconnects by itself and fetches exactly the missed trades,
  - when a new day's archive comes out (usually 07:00-08:30 UTC), that day switches over to it by itself,
  - if anything fails, the page says what failed in plain words and starts live over by itself, keeping your view
    (details for fixing it go to `data/client_errors.log`). If the same keeps failing it stops and says so,
  - Live is in the URL (`live=1`, days back, fill setting). If Binance does not allow your country, Live says so;
    history and replay keep working.
- **DOM** (order book ladder, live mode only; Binance does not provide order book history for free): a panel next
  to the chart, one row per price: **Sells** and **Buys** at market over a recent window (1, 5, 15 or 60 minutes),
  resting **Bids** and **Asks** now, and the **Volume** traded at that price today.
  - size bars behind the bids and asks, cells shaded by size, walls (a level at least 4 times the typical one and
    among the biggest on screen) in a stronger colour,
  - the last trade price highlighted; trades that just hit a price flash for a moment,
  - it keeps itself centred on the price; scroll it with the mouse wheel and it stays there until you press
    **Centre** or the C key,
  - price grouping per symbol (BTC 0.1 to 50, default 1; ETH 0.01 to 5, default 0.1; SOL 0.01 to 0.5, default 0.01),
  - the book comes from Binance's REST snapshot plus its 100 ms depth stream. If an update goes missing, the book is
    rebuilt from a new snapshot (the ladder says so meanwhile) instead of showing a wrong book.
- **Heatmap (beta)** (liquidity heatmap, live mode only, off by default; ▾ opens the settings). It is an early
  version: it works, but is not very usable yet. It shows the resting orders of the order book over time, drawn
  behind the candles. Brighter = more size waiting at that price; walls show as bright amber lines.
  Big trade bubbles, averages and drawings stay on top.
  - **Liquidity contrast** sets how bright the smaller resting orders are (higher shows more of the book),
    **Top contrast** how soon the biggest ones reach full brightness (higher makes more levels stand out),
  - it only covers the time since live started: Binance has no free order book history. A dashed line and a note at
    the bottom of the chart mark where it starts. A new symbol, leaving live mode or reloading the page starts it again,
  - it is kept in memory with a fixed limit (about 10 MB): one column per second at first; when the limit is reached,
    neighbouring columns are merged, so it can run all day and older time just gets coarser,
  - the newest column is the book right now and reaches to the right edge of the chart.
- **Mode switch** (**History | Replay | Live**): History is the days you loaded; Replay plays them (or today) back;
  Live follows the market. From a replay, **History** goes to history (also when the replay started from live);
  **Exit replay** in the replay bar goes back to exactly where you came from. When a replay of today catches up with
  the present, **Live** (or **Go live**) carries on live.
- **Settings** (the gear at the right of the toolbar): **Text** size: Small, Normal, Large or Extra large. It changes all text together, buttons and bars,
  chart axes, legends, footprint numbers and labels, and is remembered in this browser.
- Scroll to zoom, drag to pan. **Auto scale** (on by default): the price axis fits the candles in view as you scroll.
  Dragging the price axis stretches prices and turns auto scale off; double-click the price axis or press the small
  **Auto** button in its bottom corner to turn it back on. A new symbol or date range always starts with auto scale on.
- The page URL always holds the current view (symbol, dates, timeframe, visible window).
  Bookmark it or paste it later to get exactly the same view back.

Example: http://localhost:8765/?symbol=BTCUSDT&start=2025-10-10&end=2025-10-10&tf=1m

## Disk space

Each day is downloaded as a zip, converted, checked, and then the zip is deleted. What is kept per day:

- a 1-second footprint grid: buy and sell volume at every price for every second (all footprints and candles come from this),
- per-second bars (open/high/low/close, volume, delta),
- big orders with their exact time, size and price range: every order that is in the day's biggest 0.1% at the
  end of the day or at any earlier moment (a replay at 09:00 needs what was big by 09:00).

That is roughly 4-9 MB per BTCUSDT day (12 MB on a wild day like 2025-10-10).

## For developers

```
cd frontend
npm install
npm run build      # writes the built app to ../web
npm test          # engine tests, needs the app running with the test days loaded (see tests/engine.test.mjs)
npm run dev        # live-reload dev server on :5173 (run the Python server too)
```

The browser tests drive Microsoft Edge (headless) from its standard install folder.

Live tests: `python -m tests.live_hour_test BTCUSDT <day within the last 2 days> <hour>` fetches one hour the live
way and checks it against the archive. `tests/standin/suite.sh <BTCUSDT-aggTrades-2026-11-22.zip>` runs live mode
against a stand-in for Binance (needs numpy): mixed price decimals, a minute without connection, midnight, a new
archive while live, a replay of today that catches up and goes live, the request limit (95%, other programs,
"too many requests", failures) and a replay fetch that is cancelled or fails halfway. `node tests/book_check.mjs`
(app started with `ORDERFLOW_TEST=1`) checks the order book against Binance's own (REST snapshot rolled forward with
its depth stream), a missed update, a lost change and a symbol switch.

## Licence

ShallowCharts is free software under the MIT licence: you may use, copy, change and share it. The full text is in
the `LICENSE` file next to `Start.bat`.

Charts by [TradingView Lightweight Charts](https://www.tradingview.com/lightweight-charts/) (Apache License 2.0,
© TradingView, Inc.).
