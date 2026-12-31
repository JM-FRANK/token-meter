import json
import sqlite3
import unittest
import zlib

from token_meter import ROOT, ledger, meter, migrate, pricing
from token_meter import subscriptions as sub
from token_meter.timestamps import epoch


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript((ROOT/'collector/src/schema.sql').read_text())

    def generate(self, settings=None):
        return ledger.report(self.db, settings or {}, {}, [], 2000000000)

    def test_migrate_missing_and_present(self):
        old = meter.cache(':memory:')
        self.addCleanup(old.close)
        stamp = epoch('2026-12-01T08:59:59+09:00')
        def store(tool, rows):
            old.execute("INSERT INTO files VALUES(?, 'root','sid','s',?)",
                        (tool, zlib.compress(json.dumps(rows).encode())))
        store('Codex', ['', '', [[stamp, '', '', 10, 5, 1, 2], [stamp+1, '', '', 10, 5, 1, 2]], []])
        store('Claude', [[['sid','alice@example.org']], [['a',None,stamp,'sid','',1,1,1,1]]])
        store('agy', [['key', stamp, 1, 2, 3, 4]])
        self.db.execute("INSERT INTO events VALUES('Codex','abc','root','sid','','gpt-6.2-sol',?,10,5,1,2,0)", (stamp,))
        self.assertEqual(migrate.merge(self.db, old), 3)
        self.assertEqual(migrate.merge(self.db, old), 0)
        data = self.generate()
        self.assertNotIn('alice@example.org', json.dumps(data))
        self.assertEqual(sum(meter.monthly_totals(data, '2026-11').values()), 32)
        self.assertEqual(sum(meter.monthly_totals(data, '2026-12').values()), 18)
        self.assertEqual(sum(r[-1] for r in data['models']), 32)
        self.assertEqual(sum(sum(r[3:7]) for r in data['models']), 50)

    def test_owners_missing_multiple_and_override(self):
        self.db.executemany("INSERT INTO identities VALUES('Claude','s',?)",[('a',),('b',)])
        self.db.execute("INSERT INTO events VALUES('Claude','a','dir','s','','claude-opus-5-6',100,4,3,2,1,1)")
        self.assertTrue(self.generate()['accounts'][0]['unknown'])
        self.assertEqual(self.generate({'sessions':{'s':'pinned'}})['accounts'][0]['name'],'pinned')
        self.assertEqual(self.generate()['rows'][0][2:], [4,3,2,1])

    def test_cost(self):
        self.assertIsNone(pricing.equivalent('unknown', [100,0,0,0]))
        self.assertAlmostEqual(pricing.equivalent('claude-opus-5-6',[1,2,3,4],1),102.4e-6)
        self.assertAlmostEqual(pricing.equivalent('gpt-6.3-astra',[0,272000,0,5]),.109)
        self.assertAlmostEqual(pricing.equivalent('gpt-6.3-astra',[1,272000,0,5]),.217916)
        self.assertAlmostEqual(pricing.equivalent('claude-haiku-5-5',[100001,0,0,0]),.0500005)

    def test_independent_claude_reads(self):
        self.db.executemany("INSERT INTO samples VALUES('Claude','a',?,?,?,?,'max_5x')",
            [('每周',1000,11,604900),('5 小时',1234,9,18100)])
        account=self.generate()['accounts'][0]
        self.assertEqual(account['windowTimes'],{'每周':1000,'5 小时':1234})
        self.assertEqual(account['windows']['每周'][0],11)
        self.assertEqual(account['refs']['5 小时']['history'][0]['since'],100)

    def test_only_weekly(self):
        self.db.execute("INSERT INTO samples VALUES('Codex','a','每周',10,20,100,'prolite')")
        data=self.generate()
        self.assertEqual(list(data['accounts'][0]['windows']), ['每周'])
        self.assertEqual(data['accounts'][0]['refs']['每周']['current']['status'],'unknown')

    def test_model_history_checks_only_confidence(self):
        # Equal token counts. A dollar of API-equivalent activity corresponds
        # to different quota increases for the two models.
        def add(window, model, counts):
            start = 18000*window
            for n in range(12):
                ts = start + n*10
                self.db.execute("INSERT INTO samples VALUES('Codex','a','5 小时',?,?,?,'plus')",
                                (ts, 30+n, start+18000))
                if n >= 2:
                    self.db.execute("INSERT INTO events VALUES('Codex',?,'','','a',?,?,?,?,0,0,0)",
                                    (str(ts), model, ts, *counts))

        for i in range(3):
            add(i, 'gpt-6.2-sol', (100, 0))
            add(i+3, 'gpt-6.3-astra', (100, 0))
        add(6, 'gpt-6.2-sol', (60, 40))
        add(7, 'gpt-6.3-astra', (0, 100))
        refs = self.generate()['accounts'][0]['refs']['5 小时']
        self.assertTrue(all('historyError' not in r for r in refs['history'][:6]))
        first, second = refs['history'][6:]
        for row in (first, second):
            self.assertEqual(row['sampleConfidence'], 'high')
            self.assertEqual(row['historyWindows'], 3)
            self.assertEqual(row['observedPoints'], 10)
            self.assertAlmostEqual(row['total'], 10)
            self.assertAlmostEqual(row['consumed'], 1000/41)
        self.assertAlmostEqual(first['predictedPoints'], 6.2)
        self.assertAlmostEqual(first['historyError'], .38)
        self.assertEqual(first['confidence'], 'medium')
        self.assertAlmostEqual(second['predictedPoints'], .5)
        self.assertEqual(second['confidence'], 'low')
        self.assertAlmostEqual(refs['monthly']['1970-01']['total'], 80/7)


class WindowTests(unittest.TestCase):
    def test_two_purposes(self):
        self.assertEqual(sub.ratios(30,50,100),dict(status='estimate',total=30,consumed=60))
        self.assertIsNone(sub.ratios(0,0,100)['consumed'])
        self.assertIsNone(sub.ratios(10,20,0)['total'])
        self.assertEqual(sub.ratios(None,50,100)['status'],'unknown')
        conflict=sub.ratios(51,50,100)
        self.assertEqual((conflict['status'],conflict['raw']),('conflict',51))
        self.assertNotIn('total',conflict)

    def test_sparse_and_simultaneous(self):
        points=[(n*10,n,1000,'a') for n in range(6)]
        local=[(n*10,100) for n in range(1,6)]
        self.assertEqual(sub.summarize(points[:3],local,90)['current']['status'],'unknown')
        # A nonlocal jump must not be credited as local.
        r=sub.summarize(points+[(80,40,1000,'a')],local,90)['current']
        self.assertAlmostEqual(r['total'],5)
        self.assertAlmostEqual(r['consumed'],12.5)
        r=sub.summarize(points,local+[(41,100000)],90)['current']
        self.assertEqual(r['status'],'conflict')
        self.assertNotIn('confidence',r)

    def test_confidence_needs_enough_stable_representative_samples(self):
        def window(sizes, extra=0):
            points = [(n*10, 30+n, 1000, 'a') for n in range(len(sizes)+2)]
            local = [(n*10, size) for n, size in enumerate(sizes, 2)]
            if extra:
                local.append((10, extra))  # First rise is outside the fitted intervals.
            return sub.summarize(points, local, 500, '5 小时')['current']

        stable = window([100]*10, 250)
        self.assertEqual((stable['intervals'],stable['sampleGroups'],stable['samplePoints']), (10,3,10))
        self.assertEqual(stable['confidence'], 'high')
        self.assertEqual(stable['sampleCoverage'], .8)
        self.assertEqual(stable['rateSpread'], 0)
        self.assertAlmostEqual(stable['total'], 12.5)
        self.assertEqual(window([100]*5, 500)['confidence'], 'medium')
        self.assertEqual(window([100]*10, 1001)['confidence'], 'low')
        self.assertEqual(window([100]*3)['confidence'], 'low')
        self.assertNotIn('confidence', window([100, 0, 100]))
        # Alternating jitter cancels within groups, sustained changes do not.
        self.assertEqual(window([100,400]*5)['rateSpread'], 0)
        volatile = window([100]*4+[400]*4+[100]*2)
        self.assertAlmostEqual(volatile['rateSpread'], .75)
        self.assertEqual(volatile['confidence'], 'low')

    def test_group_weighting_and_continuity(self):
        self.assertEqual(list(sub._merge([(1,i,i+1) for i in range(5)])),[(3,0,3),(2,3,5)])
        points = [(n*10,10+n,2000,'a') for n in range(12)]
        # No tokens in the sixth interval. Neither neighboring run can bridge it.
        local = [(n*10,100 if n<7 else 200) for n in range(2,12) if n!=7]
        v = sub.summarize(points,local,500)['current']
        self.assertEqual((v['sampleGroups'],v['samplePoints']),(3,9))
        self.assertAlmostEqual(v['total'],6.5)
        self.assertAlmostEqual(v['rateSpread'],.5)
        # Five two-point samples meet the support threshold for a high grade.
        v = sub.summarize([(i*10,i*2,2000,'a') for i in range(7)],
                          [(i*10,100) for i in range(2,7)],500)['current']
        self.assertEqual((v['confidence'],v['samplePoints']),('high',10))

    def test_duration_gap_and_precision(self):
        def evaluate(period,gap,change=1):
            points=[(i*period,i*change,10000,'a') for i in range(5)]
            events=[(ts,100) for i in range(1,5)
                    for ts in range(i*period,(i-1)*period,-gap)]
            return sub.summarize(points,events,9000)['current']
        valid=evaluate(1800,180)
        self.assertEqual((valid['sampleGroups'],valid['intervals']), (3,3))
        self.assertEqual(evaluate(1801,180)['status'],'unknown')
        self.assertEqual(evaluate(1800,181)['status'],'unknown')
        self.assertEqual(evaluate(900,121,.5)['status'],'unknown')
        self.assertNotIn('samplePoints',evaluate(900,120,.5))

    def test_monthly_weighted_median(self):
        self.assertEqual(sub._monthly_grade({'high':95,'medium':4,'low':1}),'high')
        self.assertEqual(sub._monthly_grade({'high':50,'low':50}),'low')
        self.assertEqual(sub._monthly_grade({'low':49,'medium':2,'high':49}),'medium')

    def test_history_validation_and_mixed_groups(self):
        previous = [{'a':[5,1,3], 'b':[5,2,3]} for _ in range(3)]
        costs, training = sub._model_samples([(10,0,2)], [(10,20,'a',1),(11,40,'b',2)])
        self.assertEqual(training, {})
        self.assertEqual(sub._check_history(previous, costs, 10)['historyError'], 0)
        self.assertFalse(sub._check_history(previous, {'a':1,'new':1}, 10))
        self.assertFalse(sub._check_history(previous[:2], costs, 10))
        previous[0]['a'][1] = 10
        self.assertFalse(sub._check_history(previous, costs, 10))
        self.assertEqual(sub._model_samples([(1,0,2)], [(1,10,'a',1),(2,10,'b',None)]), ({},{}))

    def test_model_history_archive_resume_and_plan_change(self):
        points = [(i*1000+n*10, n*.5, (i+1)*1000, 'a') for i in range(4) for n in range(12)]
        events = [(ts,100,'model',2 if ts>=3000 else 1) for ts,n,*_ in points if n>=1]
        full = sub.summarize(points,events,5000)
        self.assertEqual(full['current']['confidence'],'low')
        self.assertEqual(full['current']['historyError'],1)
        self.assertEqual(full['current']['total'],5)
        saved = sub.summarize(points,events,5000,freeze_before=3000)
        def resume(tail):
            return sub.summarize(tail,events[-10:],5000,archived=saved,historical={'1970-01':3000})
        self.assertEqual(resume(points[-12:]),full)
        self.assertEqual(resume(points[-12:]),full)
        switched = resume([(ts,n,r,'b') for ts,n,r,_ in points[-12:]])['current']
        self.assertEqual(switched['confidence'],'high')
        self.assertNotIn('historyError',switched)
        saved.pop('calibration')
        self.assertEqual(resume(points[-12:])['current'],switched)

    def test_confidence_across_archive_boundary(self):
        points = [(n*10, n, 1000, 'a') for n in range(7)]
        local = [(n*10, 100) for n in range(1,7)]
        saved = sub.summarize(points, local, 2000, '5 小时', freeze_before=900)
        self.assertEqual(saved['history'][0]['confidence'], 'medium')
        tail = [(1000+n*10, n, 19000, 'a') for n in range(12)]
        events = [(ts, 100) for ts, n, *_ in tail if n]
        def resume():
            return sub.summarize(tail, events, 2000, '5 小时', archived=saved,
                                 historical={'1970-01':600})
        report = resume()
        self.assertEqual(report['current']['confidence'], 'high')
        monthly = report['monthly']['1970-01']
        self.assertEqual(monthly['confidence'], 'high')
        self.assertEqual(monthly['unratedShare'], 0)
        # Archives created before ratings were introduced retain their estimates.
        del saved['months']['1970-01']['weights'], saved['months']['1970-01']['rated']
        for key in ('confidence', 'sampleCoverage', 'rateSpread', 'samplePoints', 'sampleGroups'):
            del saved['history'][0][key]
        legacy = resume()['monthly']['1970-01']
        self.assertEqual(legacy['total'], monthly['total'])
        self.assertAlmostEqual(legacy['unratedShare'],600/1700)
        self.assertNotIn('confidence', legacy)

    def test_month_boundary_and_jitter(self):
        t=epoch('2026-12-01T00:00:00Z')
        points=[(t-50+n*10,n,t+100+(n%3),'a') for n in range(9)]
        local=[(t-50+n*10,100) for n in range(1,9)]
        r=sub.summarize(points,local,t+90)
        self.assertEqual(r['monthly']['2026-12']['resets'],0)
        self.assertNotIn('confidence',r['monthly']['2026-12'])
        self.assertEqual(r['current']['total'],8)
        points += [(t+100+n*10,n,t+2000,'a') for n in range(6)]
        local += [(t+100+n*10,100) for n in range(1,6)]
        r=sub.summarize(points,local,t+200)
        dec=r['monthly']['2026-12']
        self.assertEqual(dec['resets'],1)
        self.assertAlmostEqual(dec['total'],9)
        self.assertIsNone(dec['consumed'])
        self.assertEqual(dec['confidence'],'low')
        self.assertEqual(r['current']['total'],5)
        self.assertEqual(len(r['history']),2)
        self.assertEqual(r['history'][0]['observed'], t+30)
        self.assertEqual(r['history'][0]['tokens'],800)
        self.assertEqual(r['history'][1]['tokens'],500)
        self.assertEqual(r['history'][1]['intervals'],4)
        self.assertEqual(r['monthly']['2026-12']['tokens'],900)

    def test_inactive_gap_does_not_extend_five_hour_window(self):
        points=[(100,70,120,"a"),(100000,2,117990,"a"),(100020,3,117991,"a")]
        refs = sub.summarize(points, [(300,10000),(99995,20),(100010,30)], 110000, '5 小时')
        self.assertEqual(refs['current']['tokens'], 50)
        self.assertEqual(refs['current']['since'], 99991)
        self.assertEqual(refs['monthly']['1970-01']['resets'],1)
        self.assertEqual(refs['monthly']['1970-01']['tokens'],10050)
        self.assertEqual(refs['monthly']['1970-01']['status'],'unknown')

    def test_early_reset_stale_and_skipped_windows(self):
        points=[(10,75,500,'a'),(20,76,501,'a'),(30,0,900,'a'),(35,76,501,'a'),(5000,2,9000,'a')]
        r=sub.summarize(points,[],6000)
        self.assertEqual(r['monthly']['1970-01']['resets'],2)
        self.assertEqual(r['history'][0]['early'],30)
        self.assertEqual(r['current']['status'],'unknown')
