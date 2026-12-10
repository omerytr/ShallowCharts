<div align="center">

<img src="frontend/public/shallow-mark.svg" width="64" alt="ShallowCharts">

# ShallowCharts

**Free order flow charts. On your computer. No account, no subscription, no install.**

[![License: MIT](https://img.shields.io/badge/license-MIT-48da7d?style=flat-square)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%20%2F%2011-1f1f1f?style=flat-square)](#what-you-need)
[![Account](https://img.shields.io/badge/account-not%20needed-48da7d?style=flat-square)](#where-your-data-goes)
[![Data](https://img.shields.io/badge/data-Binance%20USDT--M-a855f7?style=flat-square)](#limits)
[![Built with](https://img.shields.io/badge/built%20with-TypeScript%20%C2%B7%20Python-1f1f1f?style=flat-square)](#from-source-developers)
[![build](https://github.com/omerytr/ShallowCharts/actions/workflows/ci.yml/badge.svg)](https://github.com/omerytr/ShallowCharts/actions/workflows/ci.yml)

Footprint candles · stacked imbalances · absorption · delta divergence · big trades · volume & delta profiles ·
VWAP with bands · order book ladder · liquidity heatmap · bar-by-bar replay · live

</div>

<img src="docs/footprint-signals.png" alt="Footprint chart with imbalances, signals and big trades">

ShallowCharts shows you what happened *inside* every candle: who bought, who sold, at which price, and how it
ended. It runs on your own machine and opens in your browser. Nothing is uploaded, nobody has to sign in, and
every day you load stays on your disk.

## Why people use it

- **You can actually read the tape.** Footprint rows, diagonal imbalances, absorption and unfinished auctions are
  drawn where they happened, so the story of a candle is visible instead of guessed.
- **It costs nothing and asks for nothing.** No trial, no account, no API keys, no broker.
- **It is fast.** Days are downloaded once from Binance's free archive and kept; scrolling, zooming and replaying
  afterwards run from your disk.
- **It is honest.** Live is live, replay hides the future, and the app tells you plainly when data is incomplete
  instead of drawing a pretty lie.
- **It opens in a browser tab.** Windows 10/11, Edge, Chrome or Firefox. A double-click, no terminal.

## Screenshots

| Footprint, signals and big trades | Live order book (DOM) |
|---|---|
| <img src="docs/footprint-signals.png" alt="Footprint with imbalance strips, absorption tags and big trade bubbles"> | <img src="docs/live-dom.png" alt="Live DOM ladder with bids, asks and traded volume per price"> |

<img src="docs/replay.png" alt="Replay bar with speed, clock and pick-a-candle">

## Features

| | |
|---|---|
| **History** | Any day since the symbol was listed, up to 31 days at once, 5 s to 1 d timeframes, downloaded once and kept. |
| **Footprint** | Every candle split into price rows with bid and ask volume, diagonal imbalance highlighting, point of control, absolute and relative row size. |
| **Signals** | Stacked imbalances, absorption (A), delta divergence (D) and unfinished auctions, with optional extension to the right until price returns. |
| **Big trades** | Aggressive orders as bubbles, filters in coin or USDT, size as text, per-candle totals in the legend, optional sound for new ones. |
| **Volume · Delta · CVD** | Buy and sell volume, delta per candle and cumulative delta, in their own panes. |
| **Profiles** | Volume, bid/ask, delta and delta+volume profiles per day, per session or over a range you drag, with value area, POC and untested-POC extension. |
| **VWAP** | Session, Asia/London/New York or rolling VWAP with up to three standard-deviation bands. |
| **Drawing tools** | Trend lines, rays, rectangles, text, arrows, brushes and more, with snapping, styles and per-symbol saving. |
| **Replay** | Pick a moment, watch it play at 1× to 300×, step candle by candle, nothing from the future on screen. |
| **Live** | Trade-by-trade chart, DOM ladder and liquidity heatmap, and it fills the earlier part of today in by itself. |
| **Sessions** | Asia, London and New York shading, session profiles and session VWAP that follow daylight saving time. |

## What you need

- Windows 10 or 11, an internet connection and a browser (Edge, Chrome or Firefox).
- About 400 MB free disk space to start, plus roughly 5–12 MB per BTC day you look at.
- Access to Binance from your country (see [Limits](#limits)).

You do not need Python, Node.js or any programming knowledge. You never have to type in a terminal.

## Start it

1. Click **Code → Download ZIP** on this page and unzip it into a folder of your own, for example
   `Documents\ShallowCharts`. Do not run it from inside the zip.
2. Double-click **`Start.bat`** in that folder.
   - Windows may warn the first time, because the file came from the internet and is not signed: on a blue
     "Windows protected your PC" box click **More info → Run anyway**, on a "Security Warning" box click **Run**.
3. A black window opens. The first start takes a minute or two: it downloads a private copy of Python into the
   folder (`.tools` and `.venv`, about 300 MB). Later starts take a few seconds.

Your browser opens at **http://localhost:8765**. If it does not, open that address yourself; if it is taken, the app
moves to 8766, 8767 and so on and the black window says which. Keep the black window open while you use the app;
close it to stop. To remove the app, close it and delete the folder.

## First steps

1. Pick `BTCUSDT`, pick a day (for example 10 Oct 2025) in **From** and **To**, press **Load**. The first time the
   day is downloaded from Binance's archive: a few seconds to a minute, then it is instant.
2. Scroll to zoom, drag to move, switch timeframes on the bar.
3. Turn on **Footprint**, **Signals**, **Big trades**, **Profiles** and the volume/delta panes as you like.
4. In **History | Replay | Live**, press **Replay**, click a candle and press **Play** to watch the day happen
   again, or **Live** to follow the market right now with the **DOM** and the heatmap.

Everything you set lives in the address bar, so a bookmark brings back exactly the same view.

## Limits

- **Binance USDT-M futures only**, and only BTCUSDT, ETHUSDT and SOLUSDT. No spot, no other exchange.
- **Binance is blocked in some countries** (for example the USA). If Binance does not answer from where you are,
  the app says so. Days already downloaded keep working. A VPN is your own decision.
- **History and replay move in one-second steps**, because the free archive is stored per second. Live moves with
  every single trade.
- **No order book history for free**, so the DOM and heatmap work in live mode only. The heatmap covers the current
  live session: closing the tab or changing symbol starts it empty.
- New days appear in the archive the next morning (usually 07:00–08:30 UTC). Until then live mode fetches that time
  trade by trade, and the live bar shows the progress.
- All times are UTC. The app cannot place orders and never asks for a Binance account.
- Not financial advice: futures and leverage can lose you more than you put in.

## Where your data goes

Nowhere except Binance. Days, drawings, logs and the private Python all stay in the app folder.

| Folder | What it is |
|---|---|
| `data/days/` | Downloaded, converted days (about 4–12 MB per BTC day). Safe to delete, they come back when needed. |
| `data/live/` | Trades fetched live for days the archive does not have yet. Removed once the archive has them. |
| `data/drawings/` | Your drawings, one file per symbol. Keep this one. |
| `data/client_errors.log` | Technical details if the page failed. Safe to delete. |
| `.venv/`, `.tools/` | The private Python. Deleting sets it up again on the next start. |

## Troubleshooting

- **The black window says something failed.** Usually no internet during the first start: connect and start again.
  If it keeps failing, delete `.venv` and `.tools` next to `Start.bat` and retry.
- **Nothing loads.** Check that Binance answers from your country; try another symbol or an older day.
- **The tab stays empty.** Open `http://localhost:8765` yourself; another program may have taken the port, and the
  black window shows the one in use.
- **Live shows nothing.** The market may be quiet or today may not be in the archive yet; live fills it in by itself.

## From source (developers)

The app ships with the built frontend in `web/`, so `Start.bat` never needs Node. To change the frontend:

```
cd frontend
npm install
npm run build      # writes the whole app into ../web
npm run typecheck
npm test           # engine tests: needs the server running and a few prepared days
```

The server on its own: `.venv\Scripts\python.exe -m server --no-browser`.

`server/` is FastAPI + Polars, `frontend/` is TypeScript + Vite + Lightweight Charts, `web/` is the build output.
Pull requests are welcome; keep the existing style and run `typecheck`, the tests and a build before opening one.

## Licence

MIT — see [`LICENSE`](LICENSE). Use it, change it, share it, ship it.

Built with [Lightweight Charts](https://tradingview.github.io/lightweight-charts/), FastAPI, Polars and a lot of
coffee. Data from Binance's public archive.
