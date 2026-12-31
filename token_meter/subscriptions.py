"""Reference estimates from local activity and observed quota windows only."""
from bisect import bisect_right, bisect_left
from collections import Counter, defaultdict, deque
from datetime import datetime, UTC
from statistics import median, quantiles

from . import pricing


def confidence(support, coverage, spread):
    """Support counts percentage points for integer windows and stretches otherwise."""
    if support >= 10 and coverage >= .8 and spread <= .25:
        return 'high'
    if support >= 5 and coverage >= .5 and spread <= .5:
        return 'medium'
    return 'low'


def month(ts):
    return datetime.fromtimestamp(ts, UTC).strftime('%Y-%m')


def ratios(local, used, capacity):
    if local is None:
        return dict(status='unknown')
    if used is not None and local > used + 1e-8:
        return dict(status='conflict', raw=local, official=used)
    return dict(status='estimate', total=100 * local / capacity if capacity else None,
                consumed=100 * local / used if used else None)


def cycles(samples):
    """Samples are chronological (time, used, reset, plan).
    A new reset target needs a later boundary plus expiry or a usage drop.
    Ignore delayed reports from the old cycle. Never synthesize elapsed windows.
    """
    groups = []
    for ts, used, reset, plan in samples:
        if not reset or reset <= ts:
            continue
        if not groups:
            groups.append([])
        elif groups[-1]:
            _, prev, end, _ = groups[-1][-1]
            if reset < end - 90:
                continue
            if reset > end + 90:
                if ts >= end or used < prev:
                    groups.append([])
                else:
                    continue
            elif used < prev:
                continue
        groups[-1].append((ts, used, reset, plan))
    return groups


def _merge(run):
    """Merge (rise, first event index, end index) within one continuous run."""
    i = 0
    while i < len(run):
        j, change = i, 0
        while j < len(run) and change + run[j][0] <= 4:
            change += run[j][0]
            j += 1
        # Prefer 3 + 2 over 4 + 1, for example.
        if j == len(run)-1 and run[j][0] == 1 and change-run[j-1][0] >= 2:
            j -= 1
            change -= run[j][0]
        yield change, run[i][1], run[j-1][2]
        i = j


def rate(points, times, sums):
    """Fit this window only. Keep at least three distinct observations."""
    if len({p[3] for p in points if p[3]}) > 1:
        return None, 0, 0, None, {}, []
    integer = all(float(p[1]).is_integer() for p in points)
    duration, gap = (1800, 180) if integer else (900, 120)
    runs = [[]]
    anchor = None
    for prev, p in zip(points, points[1:]):
        ts, used = p[:2]
        if used <= prev[1]:
            continue
        if anchor:
            change = used-anchor[1]
            if 0 < change <= 2 and ts-anchor[0] <= duration:
                left, right = bisect_right(times, anchor[0]), bisect_right(times, ts)
                stamps = [anchor[0], *times[left:right], ts]
                tokens = sums[right]-sums[left]
                if (tokens > 0 and ts-stamps[-2] <= 12
                        and max(b-a for a, b in zip(stamps, stamps[1:])) <= gap):
                    runs[-1].append((change, left, right))
                    anchor = p
                    continue
            if runs[-1]:
                runs.append([])
        anchor = p

    raw = [span for run in runs for span in run]
    sampled = sum(sums[b]-sums[a] for _, a, b in raw)
    count = len(raw)
    if count < 3:
        return None, count, sampled, None, {}, []
    details = {}
    if integer:
        groups = [span for run in runs for span in _merge(run)]
        if len(groups) < 3:
            groups = raw
        # One vote per percentage point, at most four per group.
        rates = [change/(sums[b]-sums[a]) for change, a, b in groups for _ in range(int(change))]
        details = dict(samplePoints=len(rates), sampleGroups=len(groups))
    else:
        groups = raw
        rates = [change/(sums[b]-sums[a]) for change, a, b in groups]
    lower, median, upper = quantiles(rates, n=4, method='inclusive')
    return lower, count, sampled, (upper-lower)/median, details, groups


def _model_samples(spans, events):
    """Only a single-model group can identify that model's quota cost."""
    costs = Counter()
    training = defaultdict(lambda: [0., 0., 0])
    for change, left, right in spans:
        group = Counter()
        for event in events[left:right]:
            if len(event) < 4:
                return {}, {}
            _, tokens, model, cost = event
            if not tokens:
                continue
            if not model or cost is None or cost <= 0:
                return {}, {}
            group[model] += cost
        costs.update(group)
        if len(group) == 1:
            model, cost = next(iter(group.items()))
            row = training[model]
            row[0] += change
            row[1] += cost
            row[2] += 1
    return costs, dict(training)


def _check_history(previous, costs, observed):
    """Predict this window's sampled rises with earlier windows only."""
    predicted = 0.
    windows = set()
    for model, cost in costs.items():
        rows = [window[model] for window in previous if model in window]
        if len(rows) < 3 or sum(n for _, _, n in rows) < 5:
            return {}
        # Fit points = rate * dollars with no intercept. Weighting each
        # per-dollar rate by cost gives sum(points) / sum(dollars).
        points = sum(y for y, _, _ in rows)
        dollars = sum(x for _, x, _ in rows)
        # Hold out each historical window in turn. Unstable conversions must
        # not penalize a new window, even when its own samples look unusual.
        errors = [abs((points-y)*x/(dollars-x) - y)/y for y, x, _ in rows]
        if round(median(errors), 12) > .25:
            return {}
        predicted += cost * points / dollars
        windows.update(i for i, window in enumerate(previous) if model in window)
    if not windows:
        return {}
    return dict(historyWindows=len(windows), historyError=round(abs(predicted-observed)/observed, 12),
                predictedPoints=predicted, observedPoints=observed)


def _monthly_grade(weights):
    """Weighted median by estimated local quota, breaking ties conservatively."""
    half = sum(weights.values()) / 2
    if weights.get('low', 0) >= half:
        return 'low'
    if weights.get('high', 0) > half:
        return 'high'
    return 'medium'


def _bucket():
    return dict(resets=0, local=0., used=0., missing=False, incomplete=False, covered=0)


def summarize(samples, local_events, now, period="", *, archived=None, historical=None,
              freeze_before=None):
    """Resume after the last closed window. Never refit a frozen cycle.

    Local events contain time, tokens and optionally model and API cost.
    Maintenance keeps the completed prefix, monthly contributions and recent
    calibration totals. A crossing window is calculated with both sides present.
    """
    saved = archived or {}
    calibration = saved.get('calibration', {})
    previous = deque(calibration.get('windows', []), maxlen=12)
    plan = calibration.get('plan')
    if calibration.get('prices') != pricing.AS_OF:
        previous.clear()
    samples = [p for p in samples if p[0] <= now]
    history = [dict(v) for v in saved.get('history', [])]
    months = defaultdict(_bucket, {k:dict(v) for k,v in saved.get('months', {}).items()})
    latest = history[-1] if history else ratios(None, None, None)
    prev_end = latest.get('reset')
    if history:
        # A synthetic boundary is only used to reject stale polls and to
        # recognize the first subsequent reset. It never becomes a sample.
        boundary_point = (latest['observed'], latest['used'], prev_end, '')
        tail = [p for p in samples if p[0] > latest['observed']]
        groups = cycles([boundary_point, *tail])[1:]
    else:
        groups = cycles(samples)
    # A new window can begin days after the preceding one expired. Bound its
    # start by the advertised duration, but never infer extra reset counts.
    duration = {'5 小时': 18000, '每周': 604800, 'gemini-5h': 18000,
                'gemini-weekly': 604800}.get(period)
    if period.startswith('每周 '):
        duration = 604800
    events = sorted(local_events, key=lambda event: event[0])
    times = [event[0] for event in events]
    sums = [0]
    for event in events:
        sums.append(sums[-1]+event[1])
    month_tokens = Counter(historical or {})
    for points in groups:
        first, start_used, _, _ = points[0]
        last, used, reset, _ = points[-1]
        reset_at = min(prev_end, first) if prev_end else None
        boundary = reset_at if prev_end else first
        if duration:
            start = min(first, reset-duration)
            boundary = max(boundary, start) if prev_end else start
        if freeze_before is not None and boundary >= freeze_before:
            break
        if prev_end:
            months[month(reset_at)]['resets'] += 1
            if first < prev_end:
                history[-1]['early'] = first
        scale, intervals, sampled, spread, details, spans = rate(points, times, sums)
        current_plan = points[-1][3] if all(p[3] == points[-1][3] for p in points) else None
        if current_plan != plan:
            previous.clear()
        plan = current_plan
        training = {}
        left = bisect_left(times, boundary)
        right = bisect_right(times, last)
        tokens = sums[right]-sums[left] if right>left else None
        amount = tokens*scale if scale is not None and tokens else None
        latest = ratios(amount, used, 100)
        latest.update(observed=last, reset=reset, since=boundary, used=used,
                      inferred=bool(duration), intervals=intervals, readings=len(points),
                      tokens=tokens)
        if latest['status'] == 'estimate':
            coverage = sampled/tokens
            support = details.get('samplePoints', intervals)
            grade = confidence(support, coverage, spread)
            if plan:
                costs, training = _model_samples(spans, events)
                check = _check_history(previous, costs, sum(d for d, _, _ in spans))
                if check:
                    latest.update(**check, sampleConfidence=grade)
                    grade = confidence(support, coverage, max(spread, check['historyError']))
            latest.update(**details, confidence=grade,
                          sampleCoverage=coverage, rateSpread=spread)
        previous.append(training)
        history.append(latest)
        buckets = defaultdict(int)
        for event in events[left:right]:
            buckets[month(event[0])] += event[1]
        # Keep official usage on the same side of a UTC month boundary as its
        # observation. If usage rose across a gap spanning midnight we cannot
        # split that increment reliably between the two months.
        first_month = month(first)
        months[first_month]['used'] += start_used
        if start_used and (month(boundary)!=first_month or (not prev_end and not duration)):
            months[first_month]['incomplete'] = True
        prior = first_month
        prior_used = start_used
        for ts, percent, *_ in points[1:]:
            if percent == prior_used:
                prior = month(ts)
                continue
            key = month(ts)
            if key != prior:
                months[key]['incomplete'] = months[prior]['incomplete'] = True
            months[key]['used'] += percent-prior_used
            prior, prior_used = key, percent
        if not prev_end and left < right and times[left] < first:
            months[month(times[left])]['missing'] = True
        for key, tokens in buckets.items():
            row = months[key]
            if tokens:
                # A legacy monthly grade can only describe its original frozen month.
                row.pop('confidence', None)
            row['covered'] += tokens
            if scale is None:
                row['missing'] = True
            else:
                contribution = tokens*scale
                row['local'] += contribution
                if tokens and latest.get('confidence'):
                    weights = row['weights'] = dict(row.get('weights', {}))
                    grade = latest['confidence']
                    weights[grade] = weights.get(grade, 0.) + contribution
                    row['rated'] = row.get('rated', 0) + tokens
        prev_end = reset
    if freeze_before is not None:
        return dict(history=history, months=dict(months),
                    calibration=dict(plan=plan, prices=pricing.AS_OF, windows=list(previous)))

    # Compare coverage once, after combining old daily aggregates with the
    # recent raw events. Gaps must never turn into zero-usage assumptions.
    for event in events:
        month_tokens[month(event[0])] += event[1]
    for key, tokens in month_tokens.items():
        if months[key]['covered'] != tokens:
            months[key]['missing'] = True
    monthly = {}
    for key, row in months.items():
        local = row['local'] if row['local'] and not row['missing'] else None
        measured = None if row['incomplete'] else row['used']
        val = ratios(local, measured, row['resets']*100)
        # Frozen months from earlier versions lack per-grade weights.
        rated = row.get('rated', 0)
        if month_tokens[key]:
            val['unratedShare'] = max(0, month_tokens[key]-rated)/month_tokens[key]
        if val.get('total') is not None or val.get('consumed') is not None:
            if rated and rated == month_tokens[key]:
                val['confidence'] = _monthly_grade(row['weights'])
            elif row.get('confidence') and not rated:
                val['confidence'] = row['confidence']
                val.pop('unratedShare', None)
        val.update(resets=row['resets'], tokens=month_tokens[key] or None)
        monthly[key] = val
    if not history or (samples and (latest['observed'], latest['used'], latest['reset']) != tuple(samples[-1][:3])):
        latest = ratios(None, None, None)
    return dict(current=latest, monthly=monthly, history=history)
