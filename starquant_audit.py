"""StarQuant Audit: small, dependency-free research audit example (not a backtester)."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
import argparse
import csv
import json
import math
import random
import statistics

D = Decimal

def money(value):
    x = D(str(value))
    if not x.is_finite():
        raise ValueError("non-finite number")
    return x

@dataclass(frozen=True)
class Fill:
    event_id: str
    symbol: str
    side: str
    quantity: int
    price: Decimal
    fee: Decimal
    input_at: datetime
    signal_at: datetime
    fill_at: datetime
    cash_after: Decimal

    @classmethod
    def from_row(cls, row):
        def ts(key):
            t = datetime.fromisoformat(row[key])
            if t.tzinfo is not None:
                raise ValueError("use consistently exchange-local, offset-free timestamps")
            return t
        return cls(row['event_id'], row['symbol'], row['side'].upper(),
                   int(row['quantity']), money(row['price']), money(row['fee']),
                   ts('input_at'), ts('signal_at'), ts('fill_at'), money(row['cash_after']))

def read_fills(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return [Fill.from_row(row) for row in csv.DictReader(f)]

def audit(fills, initial_cash, *, lot_size=100, max_positions=3, t_plus_one=True,
          final_marks=None, expected_nav=None):
    """Reconstruct long-only cash and positions; errors invalidate the audit.
    Input order matters for equal timestamps. All amounts in one currency.
    No corporate actions, deposits, borrowing or pending orders are modeled.
    """
    cash = money(initial_cash)
    if cash < 0 or lot_size <= 0 or max_positions <= 0:
        raise ValueError("invalid initial cash, lot size or position limit")
    issues, seen = [], set()
    lots = defaultdict(list)  # [acquisition date, remaining units]
    previous = None
    fees = D(0)
    count = 0
    def issue(code, event, detail):
        issues.append({'code': code, 'event': event, 'detail': detail})
    for f in fills:
        ev = f.event_id
        if not ev or not f.symbol or ev in seen:
            issue('ID', ev, 'duplicate or empty event/symbol')
            continue
        seen.add(ev)
        if previous is not None and f.fill_at < previous:
            issue('ORDER', ev, 'fill times decreased; input order not chronological')
            continue
        previous = f.fill_at
        if not f.input_at <= f.signal_at < f.fill_at:
            issue('TIME', ev, 'must have input_at <= signal_at < fill_at')
        if f.side not in ('BUY','SELL') or not isinstance(f.quantity,int) or f.quantity <= 0 or f.price <= 0 or f.fee < 0:
            issue('FIELDS', ev, 'invalid side, price, quantity or fee')
            continue
        if f.quantity % lot_size:
            issue('LOT', ev, 'quantity violates simplified lot-size rule')
        vol = f.price * f.quantity
        pos = lots[f.symbol]
        if f.side == 'BUY':
            cash -= vol + f.fee
            pos.append([f.fill_at.date(), f.quantity])
        else:
            held = sum(q for _,q in pos)
            if held < f.quantity:
                issue('HOLDING', ev, 'sell exceeds reconstructed holdings')
                continue
            sellable = sum(q for dt,q in pos if dt < f.fill_at.date() or not t_plus_one)
            if sellable < f.quantity:
                issue('T+1', ev, 'sell exceeds eligible pre-existing inventory')
            remaining = f.quantity
            for entry in pos:
                qty = min(remaining, entry[1])
                entry[1] -= qty
                remaining -= qty
                if remaining == 0:
                    break
            pos[:] = [entry for entry in pos if entry[1]]
            cash += vol - f.fee
        count += 1
        fees += f.fee
        if cash < 0:
            issue('CASH', ev, 'negative reconstructed cash')
        if cash != f.cash_after:
            issue('CASH_RECON', ev, f'expected {cash}, reported {f.cash_after}')
        if sum(bool(v) for v in lots.values()) > max_positions:
            issue('POSITION_LIMIT', ev, 'too many open symbols')
    positions = {k: sum(q for _,q in v) for k,v in sorted(lots.items()) if v}
    nav = None
    if final_marks is not None:
        missing = sorted(set(positions)-set(final_marks))
        if missing:
            issue('MARK', 'END', 'missing marks: '+','.join(missing))
        else:
            marks = {s: money(final_marks[s]) for s in positions}
            if any(x <= 0 for x in marks.values()):
                issue('MARK','END','all ending marks must be positive')
            else:
                nav = cash + sum((marks[s]*q for s,q in positions.items()), D(0))
    elif not positions:
        nav = cash
    if expected_nav is not None and (nav is None or money(expected_nav) != nav):
        issue('NAV_RECON', 'END', f'expected reconstructed NAV {nav}; reported {expected_nav}')
    return {'pass': not issues, 'checked_fills': count, 'issues': issues,
            'cash': str(cash), 'positions': positions, 'fees': str(fees),
            'ending_nav': None if nav is None else str(nav)}

def paired_block_bootstrap(base, test, *, block=5, reps=2000, seed=2026):
    """Circular block bootstrap of aligned daily *return* differences (fractions).
    Descriptive research interval, not a proof of out-of-sample alpha.
    """
    if len(base) != len(test) or not base or not 1 <= block <= len(base) or reps < 100:
        raise ValueError("need equal nonempty aligned series, valid block and >=100 draws")
    diff = [float(b)-float(a) for a,b in zip(base,test)]
    if any(not math.isfinite(x) for x in diff):
        raise ValueError("non-finite return")
    n, rng = len(diff), random.Random(seed)
    draws = []
    for _ in range(reps):
        sampled = []
        while len(sampled) < n:
            start = rng.randrange(n)
            sampled.extend(diff[(start+j)%n] for j in range(block))
        draws.append(statistics.fmean(sampled[:n]))
    draws.sort()
    def q(p):
        rank = (len(draws)-1)*p
        i = int(rank)
        return draws[i] + (draws[min(i+1,len(draws)-1)]-draws[i])*(rank-i)
    return {'n':n,'block':block,'reps':reps,'seed':seed,
            'mean_delta_bp':statistics.fmean(diff)*10000,
            'lower95_bp':q(.025)*10000,'upper95_bp':q(.975)*10000}

def fixed_path_stress(fills, extra_cost_per_unit_per_side):
    """Linear extra cost on the SAME fills, NOT a full counterfactual replay."""
    rate = money(extra_cost_per_unit_per_side)
    if rate < 0:
        raise ValueError('extra cost must be nonnegative')
    return sum((D(f.quantity)*rate for f in fills),D(0))

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('csv', help='fill CSV; see README')
    ap.add_argument('--initial-cash', required=True)
    ap.add_argument('--lot-size', type=int, default=100)
    ap.add_argument('--max-positions', type=int, default=3)
    ap.add_argument('--allow-same-day-sale', action='store_true')
    ap.add_argument('--marks-json', help='path to JSON object mapping symbol to terminal mark')
    ap.add_argument('--expected-nav')
    ap.add_argument('--stress-cost', default='0.01', help='extra cost per traded unit per side')
    args = ap.parse_args()
    try:
        fills = read_fills(args.csv)
        marks = None if args.marks_json is None else json.loads(Path(args.marks_json).read_text(encoding='utf-8'))
        result = audit(fills,args.initial_cash,lot_size=args.lot_size,max_positions=args.max_positions,
                       t_plus_one=not args.allow_same_day_sale,final_marks=marks,expected_nav=args.expected_nav)
        if result['pass']:
            result['fixed_path_extra_cost'] = str(fixed_path_stress(fills,args.stress_cost))
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0 if result['pass'] else 1
    except (ValueError, InvalidOperation, KeyError, OSError, TypeError) as exc:
        print(json.dumps({'pass':False,'error':str(exc)},ensure_ascii=False))
        return 2

if __name__ == '__main__':
    raise SystemExit(main())
