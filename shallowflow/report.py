"""Self-contained scorecard. The x-axis compresses gaps between cached days."""
from math import ceil


def scorecard(report, ledgers):
    total = report["total"]
    names = {"ohlcv": "OHLCV", "orderflow": "OHLCV + order flow"}
    colors = {"ohlcv": "#dea858", "orderflow": "#5cdeca"}
    curves = {}
    for key, rows in ledgers.items():
        values = [0.0]
        for r in rows:
            values.append(values[-1] + r["net_bp"])
        curves[key] = values
    low = min(min(c) for c in curves.values())
    high = max(max(c) for c in curves.values())
    step = max(1, ceil((high - low) / 4))
    bottom = low // step * step
    top = max(bottom + step, ceil(high / step) * step)

    def y(v):
        return 24 + (top - v) / (top - bottom) * 225

    svg = []
    for v in range(int(bottom), int(top) + 1, step):
        svg.append(f'<path stroke="#334551" d="M62 {y(v)}h835"/>'
                   f'<text x="54" y="{y(v)+4}" text-anchor="end">{v}</text>')
    for key, values in curves.items():
        coords = " ".join(f"{62+835*i/(len(values)-1):.2f},{y(v):.2f}" for i, v in enumerate(values))
        svg.append(f'<polyline fill="none" stroke="{colors[key]}" stroke-width="2.6" points="{coords}"/>')
    for pos in (0, 0.25, 0.5, 0.75, 1):
        svg.append(f'<text x="{62+835*pos}" y="274" text-anchor="middle">{round(pos*(len(values)-1))}</text>')

    cards = []
    for key, title in names.items():
        m = total[key]
        cards.append(f"""<article style="border-top:3px solid {colors[key]}">
        <b style="color:{colors[key]}">{title}</b><h2>{m['net_bp']:+.2f} bp</h2>
        {m['trades']} trades &nbsp; / &nbsp; {m['wins']} wins after costs
        <p>Gross {m['gross_bp']:+.2f} bp &nbsp; · &nbsp; Closed drawdown {m['closed_drawdown_bp']:.2f} bp</p>
        <small>Same trades at twice the cost &nbsp; {m['double_cost_same_trades_bp']:+.2f} bp</small></article>""")
    body = []
    for fold in report["folds"]:
        a, b = fold["ohlcv"], fold["orderflow"]
        dates = fold["test_days"]
        span = dates[0] if len(dates) == 1 else dates[0] + " … " + dates[-1]
        body.append(f"""<tr><td>{span}</td><td>{fold['train_end']}</td><td>{fold['train_count']}</td>
          <td>{a['trades']}</td><td>{a['net_bp']:+.2f}</td>
          <td>{b['trades']}</td><td>{b['net_bp']:+.2f}</td></tr>""")
    delta = total["orderflow"]["net_bp"] - total["ohlcv"]["net_bp"]
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>ShallowFlow • BTCUSDT</title>
<style>
*{{box-sizing:border-box}}body{{background:#0a121b;color:#ecf4ff;font:16px/1.5 system-ui;margin:auto;
max-width:1024px;padding:4vw 3vw;font-variant-numeric:tabular-nums}}header{{letter-spacing:.15em;color:#5cdeca}}
h1,h2{{letter-spacing:-.04em;font-size:clamp(26px,4vw,42px);margin:10px 0}}p,small{{color:#aec2d4}}
main{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(340px,100%),1fr));gap:18px}}
section,article{{padding:21px;background:#121f2c;border-radius:10px;overflow:auto}}section{{margin-top:18px}}
svg{{display:block;width:100%;min-width:480px;fill:#aec2d4;font-size:13px}}
table{{border-collapse:collapse;width:100%;white-space:nowrap;font-size:14px}}
td,th{{padding:10px;text-align:right;border-bottom:1px solid #334551}}th{{color:#aec2d4}}
td:first-child,th:first-child{{text-align:left}}h3{{margin:0 0 9px}}footer{{font-size:14px;color:#aec2d4;margin:20px 0}}
</style><header>SHALLOWFLOW &nbsp; / &nbsp; BTCUSDT &nbsp; / &nbsp; SIMULATION</header>
<h1>Does order flow improve net results?</h1>
<p>Order flow minus OHLCV &nbsp; <strong>{delta:+.2f} bp</strong> &nbsp; · &nbsp;
{total['orderflow']['decisions']:,} out-of-sample decisions &nbsp; · &nbsp; {len(report['days'])} cached days including training</p>
<main>{''.join(cards)}</main>
<section><h3>Cumulative net basis points by decision</h3>
<svg viewBox="0 0 930 289" role="img" aria-label="Cumulative simulated net results. Gold is OHLCV. Teal adds order flow.">{''.join(svg)}</svg>
<small>Equal notional per trade. Calendar gaps are compressed. This sum is not a compounded account return.</small></section>
<section><h3>Walk-forward tests</h3><table><thead><tr><th>Test · UTC</th><th>Trained through</th>
<th>Examples</th><th>OHLCV trades</th><th>Net bp</th><th>Flow trades</th><th>Net bp</th>
</tr></thead><tbody>{''.join(body)}</tbody></table></section>
<footer>Every {report['step_s']} s the model forecasts a {report['hold_s']} s price move.
The first recorded trade from {report['latency_s']} s after the decision approximates entry.
Round trip assumption of {report['round_trip_bp']:g} bp including fees, spread and slippage.
No book replay, fill guarantee, funding or leverage. Missing dates are skipped.
Small samples are useful for debugging. They cannot establish profitability.</footer></html>"""
