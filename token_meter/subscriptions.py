"""Reference estimates from local activity and observed quota windows only."""
from bisect import bisect_right, bisect_left
from collections import Counter, defaultdict
from datetime import datetime, UTC
from statistics import quantiles


def confidence(intervals, coverage, spread):
    """Grade the evidence for the conversion rate, not the probability of accuracy."""
    if intervals >= 10 and coverage >= .8 and spread <= .25:
        return 'high'
    if intervals >= 5 and coverage >= .5 and spread <= .5:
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


def rate(points, times, sums):
    """Use only short uninterrupted activity between consecutive observed rises.
    The lower quartile limits contamination by concurrent use on another machine.
    A scale learned in one window is never reused for another.
    """
    if len({p[3] for p in points if p[3]}) > 1:
        return None, 0, 0, None
    rates = []
    sampled = 0
    anchor = None
    prev = points[0]
    for p in points[1:]:
        ts, used = p[:2]
        if used > prev[1]:
            if anchor and 0 < used-anchor[1] <= 2 and ts-anchor[0] <= 900:
                left, right = bisect_right(times, anchor[0]), bisect_right(times, ts)
                stamps = [anchor[0], *times[left:right], ts]
                tokens = sums[right]-sums[left]
                if (tokens > 0 and max(b-a for a, b in zip(stamps, stamps[1:])) <= 120
                        and ts - stamps[-2] <= 12):
                    rates.append((used-anchor[1])/tokens)
                    sampled += tokens
            anchor = p
        prev = p
    if len(rates) < 3:
        return None, len(rates), sampled, None
    lower, median, upper = quantiles(rates, n=4, method='inclusive')
    return lower, len(rates), sampled, (upper-lower)/median


def _bucket():
    return dict(resets=0, local=0., used=0., missing=False, incomplete=False, covered=0)


def summarize(samples, local_events, now, period="", *, archived=None, historical=None,
              freeze_before=None):
    """Resume after the last closed window. Never refit a frozen cycle.

    During maintenance, return just the completed prefix and its additive
    contributions. A crossing window is calculated with both sides present.
    """
    saved = archived or {}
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
    events = sorted(local_events)
    times = [x for x, _ in events]
    sums = [0]
    for _, value in events:
        sums.append(sums[-1]+value)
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
        scale, intervals, sampled, spread = rate(points, times, sums)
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
            latest.update(confidence=confidence(intervals, coverage, spread),
                          sampleCoverage=coverage, rateSpread=spread)
        history.append(latest)
        buckets = defaultdict(int)
        for ts, tokens in events[left:right]:
            buckets[month(ts)] += tokens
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
            # Keep the weakest contributing window. An old archive with
            # ungraded usage cannot acquire a grade from a later window.
            if tokens:
                grade = latest.get('confidence')
                if row['covered']:
                    grade = min(row.get('confidence'), grade, key=(None, 'low', 'medium', 'high').index)
                row['confidence'] = grade
            row['covered'] += tokens
            if scale is None:
                row['missing'] = True
            else:
                row['local'] += tokens*scale
        prev_end = reset
    if freeze_before is not None:
        return dict(history=history, months=dict(months))

    # Compare coverage once, after combining old daily aggregates with the
    # recent raw events. Gaps must never turn into zero-usage assumptions.
    for ts, tokens in events:
        month_tokens[month(ts)] += tokens
    for key, tokens in month_tokens.items():
        if months[key]['covered'] != tokens:
            months[key]['missing'] = True
    monthly = {}
    for key, row in months.items():
        local = row['local'] if row['local'] and not row['missing'] else None
        measured = None if row['incomplete'] else row['used']
        val = ratios(local, measured, row['resets']*100)
        if row.get('confidence') and (val.get('total') is not None or val.get('consumed') is not None):
            val['confidence'] = row['confidence']
        val.update(resets=row['resets'], tokens=month_tokens[key] or None)
        monthly[key] = val
    if not history or (samples and (latest['observed'], latest['used'], latest['reset']) != tuple(samples[-1][:3])):
        latest = ratios(None, None, None)
    return dict(current=latest, monthly=monthly, history=history)
